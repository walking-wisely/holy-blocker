//! Where on a frame the classifier should look.

use std::collections::BTreeMap;

use image::RgbImage;

use crate::preprocess::{MAX_ASPECT_RATIO, tile_starts};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Rect {
    pub x: u32,
    pub y: u32,
    pub width: u32,
    pub height: u32,
}

impl Rect {
    pub fn new(x: u32, y: u32, width: u32, height: u32) -> Self {
        Self {
            x,
            y,
            width,
            height,
        }
    }

    fn overlaps(self, other: Self) -> bool {
        self.x < other.x + other.width
            && other.x < self.x + self.width
            && self.y < other.y + other.height
            && other.y < self.y + self.height
    }

    fn contains(self, other: Self) -> bool {
        self.union(other) == self
    }

    fn union(self, other: Self) -> Self {
        let (x, y) = (self.x.min(other.x), self.y.min(other.y));
        let right = (self.x + self.width).max(other.x + other.width);
        let bottom = (self.y + self.height).max(other.y + other.height);
        Self::new(x, y, right - x, bottom - y)
    }
}

/// Edge of the square cells the frame is judged in.
const CELL: u32 = 8;

/// A cell is textured when its commonest exact colour covers less of it than this. Text and
/// chrome sit on one background colour; photographs, faded ones included, rarely repeat one.
const MAX_COMMONEST_SHARE: f32 = 0.3;

/// Largest change in the step between neighbouring pixels that still reads as a smooth ramp.
const MAX_RAMP_BEND: i32 = 1;

/// Shortest side of a box worth classifying, in frame pixels.
const MIN_BOX_SIDE: u32 = 20;

/// Picture-like rectangles of the frame, or `None` if it cannot be analysed.
///
/// Textured cells are joined into components, each component's bounding box is fitted to the
/// pixel against the single-colour lines around it, and boxes are cut again along gutters.
pub fn find(frame: &RgbImage) -> Option<Vec<Rect>> {
    if frame.width() < CELL || frame.height() < CELL {
        return None;
    }
    let pixels = Pixels::new(frame);
    let grid = Grid::of(&pixels);
    let mut boxes: Vec<Rect> = grid
        .components()
        .into_iter()
        .map(|cells| pixels.fit(cells))
        .filter(|r| r.width.min(r.height) >= MIN_BOX_SIDE)
        .collect();
    merge_overlapping(&mut boxes, &pixels);
    let mut cut = Vec::new();
    let mut uncut = Vec::new();
    for rect in boxes {
        let before = cut.len();
        pixels.cut_at_gutters(rect, &grid, &mut cut);
        // Lines drawn across a picture look like gutters, and leave it no piece worth a box.
        if cut[before..] != [rect] {
            uncut.push(rect);
        }
    }
    let mut pieces = Vec::new();
    for &rect in &cut {
        pixels.cut_at_seams(rect, SEAM_DEPTH, &mut pieces);
    }
    cut.append(&mut pieces);
    cut.append(&mut uncut);
    cut.retain(|r| r.width.min(r.height) >= MIN_BOX_SIDE);
    Some(cut)
}

/// Summed channel difference that counts as a step between two neighbouring pixels.
const SEAM_STEP: u32 = 30;
/// Share of a line's pixels that must step for it to divide two pictures.
const MIN_SEAM_SHARE: f32 = 0.7;
/// Narrowest picture a seam may cut off.
const MIN_SEAM_PIECE: u32 = 48;
/// How many cuts deep a mosaic is followed.
const SEAM_DEPTH: u32 = 3;

struct Pixels<'a> {
    data: &'a [u8],
    width: u32,
    height: u32,
}

#[derive(Clone, Copy)]
enum Axis {
    Row,
    Column,
}

impl<'a> Pixels<'a> {
    fn new(frame: &'a RgbImage) -> Self {
        Self {
            data: frame.as_raw(),
            width: frame.width(),
            height: frame.height(),
        }
    }

    fn colour(&self, x: u32, y: u32) -> u32 {
        let i = (y as usize * self.width as usize + x as usize) * 3;
        u32::from_be_bytes([0, self.data[i], self.data[i + 1], self.data[i + 2]])
    }

    /// The colour of the row or column of `rect` at `at`, if it has only one.
    fn line_colour(&self, rect: Rect, axis: Axis, at: u32) -> Option<u32> {
        match axis {
            Axis::Row => {
                let first = self.colour(rect.x, at);
                (rect.x..rect.x + rect.width)
                    .all(|x| self.colour(x, at) == first)
                    .then_some(first)
            }
            Axis::Column => {
                let first = self.colour(at, rect.y);
                (rect.y..rect.y + rect.height)
                    .all(|y| self.colour(at, y) == first)
                    .then_some(first)
            }
        }
    }

    /// Widens a box of cells by one cell, then pulls each side in past single-colour lines.
    fn fit(&self, cells: Rect) -> Rect {
        let x = (cells.x * CELL).saturating_sub(CELL);
        let y = (cells.y * CELL).saturating_sub(CELL);
        let right = ((cells.x + cells.width + 1) * CELL).min(self.width);
        let bottom = ((cells.y + cells.height + 1) * CELL).min(self.height);
        self.trim(Rect::new(x, y, right - x, bottom - y))
    }

    fn trim(&self, mut rect: Rect) -> Rect {
        loop {
            let before = rect;
            while rect.height > 0 && self.line_colour(rect, Axis::Row, rect.y).is_some() {
                rect.y += 1;
                rect.height -= 1;
            }
            while rect.height > 0
                && self
                    .line_colour(rect, Axis::Row, rect.y + rect.height - 1)
                    .is_some()
            {
                rect.height -= 1;
            }
            while rect.width > 0
                && rect.height > 0
                && self.line_colour(rect, Axis::Column, rect.x).is_some()
            {
                rect.x += 1;
                rect.width -= 1;
            }
            while rect.width > 0
                && rect.height > 0
                && self
                    .line_colour(rect, Axis::Column, rect.x + rect.width - 1)
                    .is_some()
            {
                rect.width -= 1;
            }
            if rect == before || rect.width == 0 || rect.height == 0 {
                return rect;
            }
        }
    }

    /// Splits `rect` wherever a line across it has the colour found just outside it.
    fn cut_at_gutters(&self, rect: Rect, grid: &Grid, out: &mut Vec<Rect>) {
        if rect.width == 0 || rect.height == 0 {
            return;
        }
        let outside = self.surroundings(rect);
        for axis in [Axis::Row, Axis::Column] {
            let (start, length) = match axis {
                Axis::Row => (rect.y, rect.height),
                Axis::Column => (rect.x, rect.width),
            };
            let gutter = |at| {
                self.line_colour(rect, axis, at)
                    .is_some_and(|c| outside.contains(&c))
            };
            let Some(at) = (start + 1..(start + length).saturating_sub(1)).find(|&at| gutter(at))
            else {
                continue;
            };
            let (before, after) = match axis {
                Axis::Row => (
                    Rect::new(rect.x, rect.y, rect.width, at - start),
                    Rect::new(rect.x, at + 1, rect.width, start + length - at - 1),
                ),
                Axis::Column => (
                    Rect::new(rect.x, rect.y, at - start, rect.height),
                    Rect::new(at + 1, rect.y, start + length - at - 1, rect.height),
                ),
            };
            for half in [before, after] {
                let half = self.trim(half);
                if grid.has_texture(half) {
                    self.cut_at_gutters(half, grid, out);
                }
            }
            return;
        }
        out.push(rect);
    }

    /// Whether one colour surrounds most of the box.
    fn free_standing(&self, rect: Rect) -> bool {
        let around = self.surroundings(rect);
        around
            .iter()
            .any(|c| around.iter().filter(|&d| d == c).count() * 4 >= around.len() * 3)
    }

    /// Pictures laid edge to edge leave no gutter, only a straight step in colour. The pieces
    /// are added beside the whole box, because a straight edge inside one picture looks alike.
    fn cut_at_seams(&self, rect: Rect, depth: u32, out: &mut Vec<Rect>) {
        if depth == 0 {
            return;
        }
        for axis in [Axis::Row, Axis::Column] {
            let (start, length) = match axis {
                Axis::Row => (rect.y, rect.height),
                Axis::Column => (rect.x, rect.width),
            };
            if length < 2 * MIN_SEAM_PIECE {
                continue;
            }
            let mut cuts = vec![start];
            for at in start + MIN_SEAM_PIECE..=start + length - MIN_SEAM_PIECE {
                if at >= cuts[cuts.len() - 1] + MIN_SEAM_PIECE && self.is_seam(rect, axis, at) {
                    cuts.push(at);
                }
            }
            if cuts.len() == 1 {
                continue;
            }
            cuts.push(start + length);
            for ends in cuts.windows(2) {
                let (at, size) = (ends[0], ends[1] - ends[0]);
                let piece = match axis {
                    Axis::Row => Rect::new(rect.x, at, rect.width, size),
                    Axis::Column => Rect::new(at, rect.y, size, rect.height),
                };
                let before = out.len();
                self.cut_at_seams(piece, depth - 1, out);
                if out.len() == before {
                    out.push(piece);
                }
            }
            return;
        }
    }

    /// A step counts only where it is much sharper than the steps on either side of it, which
    /// rules out grain and texture.
    fn is_seam(&self, rect: Rect, axis: Axis, at: u32) -> bool {
        let (start, length) = match axis {
            Axis::Row => (rect.x, rect.width),
            Axis::Column => (rect.y, rect.height),
        };
        let step = |along: u32, across: u32| {
            let (a, b) = match axis {
                Axis::Row => (self.colour(along, across - 1), self.colour(along, across)),
                Axis::Column => (self.colour(across - 1, along), self.colour(across, along)),
            };
            let (a, b) = (a.to_be_bytes(), b.to_be_bytes());
            (1..4).map(|c| u32::from(a[c].abs_diff(b[c]))).sum::<u32>()
        };
        let needed = (MIN_SEAM_SHARE * length as f32).ceil() as u32;
        let (mut steps, mut left) = (0, length);
        for along in start..start + length {
            let here = step(along, at);
            if here > SEAM_STEP && here > 2 * step(along, at - 1).max(step(along, at + 1)) {
                steps += 1;
            }
            left -= 1;
            if steps + left < needed {
                return false;
            }
        }
        true
    }

    /// Colours of the pixels beside each corner and edge midpoint, one pixel out.
    fn surroundings(&self, rect: Rect) -> Vec<u32> {
        let xs = [
            rect.x.checked_sub(1),
            Some(rect.x + rect.width / 2),
            Some(rect.x + rect.width),
        ];
        let ys = [
            rect.y.checked_sub(1),
            Some(rect.y + rect.height / 2),
            Some(rect.y + rect.height),
        ];
        let mut colours = Vec::new();
        for (i, x) in xs.iter().enumerate() {
            for (j, y) in ys.iter().enumerate() {
                if let (Some(x), Some(y)) = (*x, *y)
                    && (i, j) != (1, 1)
                    && x < self.width
                    && y < self.height
                {
                    colours.push(self.colour(x, y));
                }
            }
        }
        colours
    }
}

/// Which cells of the frame are textured.
struct Grid {
    faint: Vec<bool>,
    textured: Vec<bool>,
    columns: u32,
    rows: u32,
}

impl Grid {
    fn of(pixels: &Pixels) -> Self {
        let (columns, rows) = (pixels.width / CELL, pixels.height / CELL);
        let limit = (MAX_COMMONEST_SHARE * (CELL * CELL) as f32) as usize;
        let mut colours = [0u32; (CELL * CELL) as usize];
        let mut textured = Vec::with_capacity((columns * rows) as usize);
        let mut faint = Vec::with_capacity((columns * rows) as usize);
        for row in 0..rows {
            for column in 0..columns {
                for (i, colour) in colours.iter_mut().enumerate() {
                    let i = i as u32;
                    *colour = pixels.colour(column * CELL + i % CELL, row * CELL + i / CELL);
                }
                let colours_in_order = colours;
                faint.push(is_faint(&colours_in_order));
                colours.sort_unstable();
                let commonest = colours.chunk_by(|a, b| a == b).map(<[u32]>::len).max();
                textured.push(
                    commonest.is_some_and(|count| count < limit) && !is_ramp(&colours_in_order),
                );
            }
        }
        Self {
            faint,
            textured,
            columns,
            rows,
        }
    }

    fn has_texture(&self, rect: Rect) -> bool {
        let right = (rect.x + rect.width).div_ceil(CELL).min(self.columns);
        let bottom = (rect.y + rect.height).div_ceil(CELL).min(self.rows);
        (rect.y / CELL..bottom).any(|row| {
            (rect.x / CELL..right)
                .any(|column| self.textured[(row * self.columns + column) as usize])
        })
    }

    /// Bounding boxes, in cells, of the textured cells that touch.
    fn components(&self) -> Vec<Rect> {
        let mut boxes = Vec::new();
        for (cells, count) in self.connected(&self.textured) {
            if (count as f32) >= MIN_FILL * (cells.width * cells.height) as f32 {
                boxes.push(cells);
                continue;
            }
            let strong: Vec<bool> = (0..self.textured.len())
                .map(|i| {
                    let (x, y) = (i as u32 % self.columns, i as u32 / self.columns);
                    self.textured[i]
                        && !self.faint[i]
                        && (cells.x..cells.x + cells.width).contains(&x)
                        && (cells.y..cells.y + cells.height).contains(&y)
                })
                .collect();
            boxes.extend(self.connected(&strong).into_iter().map(|(cells, _)| cells));
        }
        boxes
    }

    fn connected(&self, textured: &[bool]) -> Vec<(Rect, u32)> {
        let mut seen = vec![false; self.textured.len()];
        let mut boxes = Vec::new();
        let mut stack = Vec::new();
        for first in 0..textured.len() {
            if !textured[first] || seen[first] {
                continue;
            }
            seen[first] = true;
            stack.push(first as u32);
            let (mut left, mut top, mut right, mut bottom) = (u32::MAX, u32::MAX, 0, 0);
            let mut count = 0;
            while let Some(cell) = stack.pop() {
                count += 1;
                let (x, y) = (cell % self.columns, cell / self.columns);
                (left, top) = (left.min(x), top.min(y));
                (right, bottom) = (right.max(x + 1), bottom.max(y + 1));
                for ny in y.saturating_sub(1)..(y + 2).min(self.rows) {
                    for nx in x.saturating_sub(1)..(x + 2).min(self.columns) {
                        let next = (ny * self.columns + nx) as usize;
                        if textured[next] && !seen[next] {
                            seen[next] = true;
                            stack.push(next as u32);
                        }
                    }
                }
            }
            boxes.push((Rect::new(left, top, right - left, bottom - top), count));
        }
        boxes
    }
}

/// No channel of a faint cell spans more than this.
const MAX_FAINT_RANGE: u8 = 8;
/// A component filling less of its bounding box than this is a ring or a scatter, not a picture.
const MIN_FILL: f32 = 0.5;

fn is_faint(cell: &[u32]) -> bool {
    (1..4).all(|channel| {
        let values = cell.iter().map(|colour| colour.to_be_bytes()[channel]);
        let (low, high) = values.fold((u8::MAX, 0), |(low, high), v| (low.min(v), high.max(v)));
        high - low <= MAX_FAINT_RANGE
    })
}

/// Whether a cell's colours change at an even rate along both axes, as a drawn gradient does.
fn is_ramp(cell: &[u32]) -> bool {
    let side = CELL as usize;
    let even = |a: u32, b: u32, c: u32| {
        let (a, b, c) = (a.to_be_bytes(), b.to_be_bytes(), c.to_be_bytes());
        (1..4).all(|i| {
            (i32::from(a[i]) - 2 * i32::from(b[i]) + i32::from(c[i])).abs() <= MAX_RAMP_BEND
        })
    };
    (0..side).all(|line| {
        (0..side - 2).all(|at| {
            let (row, column) = (line * side + at, at * side + line);
            even(cell[row], cell[row + 1], cell[row + 2])
                && even(cell[column], cell[column + side], cell[column + 2 * side])
        })
    })
}

/// Joins boxes that overlap. One lying inside another is a fragment of its texture and is
/// dropped, unless it stands on a single colour and so is a picture of its own.
fn merge_overlapping(boxes: &mut Vec<Rect>, pixels: &Pixels) {
    let mut joined = true;
    while joined {
        joined = false;
        let mut i = 0;
        while i < boxes.len() {
            let mut j = i + 1;
            while j < boxes.len() {
                let (a, b) = (boxes[i], boxes[j]);
                if a.overlaps(b)
                    && !(a.contains(b) && pixels.free_standing(b))
                    && !(b.contains(a) && pixels.free_standing(a))
                {
                    boxes[i] = a.union(b);
                    boxes.swap_remove(j);
                    joined = true;
                } else {
                    j += 1;
                }
            }
            i += 1;
        }
    }
}

/// Fitted boxes run a few pixels past their picture, which would put it just under the floor.
const CROP_MARGIN: f32 = 0.95;

/// Puts neighbouring boxes into shared square crops, each costing one model pass.
///
/// `ratio` is the model input over the smallest size it reads: a crop's side is at most that
/// many times the short side of every box in it. A box too long for that is cut into windows.
pub fn share_crops(mut boxes: Vec<Rect>, frame: (u32, u32), input: u32, floor: u32) -> Vec<Rect> {
    let ratio = input as f32 / floor as f32;
    let longest = |r: Rect| r.width.max(r.height);
    let limit = |r: Rect| (r.width.min(r.height) as f32 * ratio * CROP_MARGIN) as u32;
    boxes = boxes
        .into_iter()
        .flat_map(|rect| windows(rect, limit(rect)))
        .collect();
    boxes.sort_by_key(|b| (b.y, b.x, b.width, b.height));

    // The bounds of each group's boxes, and the largest side its crop may have.
    let mut groups: Vec<(Rect, u32)> = Vec::new();
    for rect in boxes {
        let nearest = groups
            .iter_mut()
            .map(|group| (longest(group.0.union(rect)), group))
            .filter(|(side, group)| *side <= group.1.min(limit(rect)))
            .min_by_key(|(side, _)| *side);
        match nearest {
            Some((_, group)) => *group = (group.0.union(rect), group.1.min(limit(rect))),
            None => groups.push((rect, limit(rect))),
        }
    }
    score_crowded_cells_once(
        groups.into_iter().map(|(bounds, _)| bounds).collect(),
        input,
    )
    .into_iter()
    .map(|bounds| squared(bounds, frame))
    .collect()
}

/// Where several small groups are centred in one cell of the model's input size, one crop takes
/// them all, below the floor if it must. This is what bounds the passes a busy screen costs.
fn score_crowded_cells_once(groups: Vec<Rect>, cell: u32) -> Vec<Rect> {
    let (small, mut out): (Vec<Rect>, Vec<Rect>) = groups
        .into_iter()
        .partition(|g| g.width.max(g.height) <= cell);
    let mut cells = BTreeMap::new();
    for group in small {
        let centre = (group.x + group.width / 2, group.y + group.height / 2);
        cells
            .entry((centre.1 / cell, centre.0 / cell))
            .and_modify(|bounds: &mut Rect| *bounds = bounds.union(group))
            .or_insert(group);
    }
    out.extend(cells.into_values());
    out
}

/// `rect`, or if it is longer than `length` the half-overlapping windows of that length along it.
fn windows(rect: Rect, length: u32) -> Vec<Rect> {
    let long = rect.width.max(rect.height);
    if long <= length {
        return vec![rect];
    }
    tile_starts(long, length, (length / 2).max(1))
        .into_iter()
        .map(|start| {
            if rect.width > rect.height {
                Rect::new(rect.x + start, rect.y, length, rect.height)
            } else {
                Rect::new(rect.x, rect.y + start, rect.width, length)
            }
        })
        .collect()
}

/// The square on the longer side of `rect`, moved and shrunk to fit the frame.
fn squared(rect: Rect, (frame_width, frame_height): (u32, u32)) -> Rect {
    let side = rect.width.max(rect.height);
    let place = |start: u32, length: u32, crop: u32, extent: u32| {
        start.saturating_sub((crop - length) / 2).min(extent - crop)
    };
    let (width, height) = (side.min(frame_width), side.min(frame_height));
    Rect::new(
        place(rect.x, rect.width, width, frame_width),
        place(rect.y, rect.height, height, frame_height),
        width,
        height,
    )
}

/// Cuts a strip too long for [`MAX_ASPECT_RATIO`] into overlapping pieces within it.
pub fn admissible_parts(rect: Rect) -> Vec<Rect> {
    let (long, short) = (rect.width.max(rect.height), rect.width.min(rect.height));
    let limit = short * MAX_ASPECT_RATIO as u32;
    if short == 0 || long <= limit {
        return vec![rect];
    }
    tile_starts(long, limit, limit / 2)
        .into_iter()
        .map(|start| {
            if rect.width > rect.height {
                Rect::new(rect.x + start, rect.y, limit, short)
            } else {
                Rect::new(rect.x, rect.y + start, short, limit)
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use image::Rgb;

    use super::*;

    #[test]
    fn a_long_strip_is_cut_into_pieces_within_the_aspect_limit() {
        let parts = admissible_parts(Rect::new(5, 7, 1000, 50));

        assert!(
            parts
                .iter()
                .all(|p| p.width <= 400 && p.height == 50 && p.y == 7)
        );
        assert_eq!(parts.first().unwrap().x, 5);
        assert_eq!(parts.last().map(|p| p.x + p.width), Some(1005));
    }

    #[test]
    fn an_ordinary_rectangle_is_left_whole() {
        let rect = Rect::new(1, 2, 300, 100);

        assert_eq!(admissible_parts(rect), vec![rect]);
    }

    const PAGE: Rgb<u8> = Rgb([244, 245, 247]);

    fn page() -> RgbImage {
        RgbImage::from_pixel(640, 480, PAGE)
    }

    fn photo(frame: &mut RgbImage, rect: Rect, low: u8, span: u32) {
        for y in rect.y..rect.y + rect.height {
            for x in rect.x..rect.x + rect.width {
                let v = (x.wrapping_mul(31) ^ y.wrapping_mul(17)).wrapping_mul(2654435761) >> 13;
                let channel = |shift: u32| low + ((v >> shift) % span) as u8;
                frame.put_pixel(x, y, Rgb([channel(0), channel(6), channel(12)]));
            }
        }
    }

    /// Antialiased strokes on the page colour, in lines like a paragraph.
    fn text(frame: &mut RgbImage, rect: Rect) {
        for y in rect.y..rect.y + rect.height {
            for x in rect.x..rect.x + rect.width {
                if (y - rect.y) % 24 < 14 && x % 7 < 2 {
                    frame.put_pixel(x, y, Rgb([30, 30, 30]));
                } else if (y - rect.y) % 24 < 14 && x % 7 == 2 {
                    frame.put_pixel(x, y, Rgb([140, 140, 141]));
                }
            }
        }
    }

    fn found(frame: &RgbImage) -> Vec<Rect> {
        let mut boxes = find(frame).unwrap();
        boxes.sort_by_key(|b| (b.y, b.x, b.width));
        boxes
    }

    /// Specks too weak to see that leave no colour repeating, as a dithered shadow does.
    fn speckled(frame: &mut RgbImage, rect: Rect) {
        photo(frame, rect, 200, 5);
    }

    #[test]
    fn a_soft_shadow_around_a_window_does_not_box_the_window() {
        let mut frame = page();
        for edge in [
            Rect::new(96, 64, 448, 32),
            Rect::new(96, 384, 448, 32),
            Rect::new(96, 96, 32, 288),
            Rect::new(512, 96, 32, 288),
        ] {
            speckled(&mut frame, edge);
        }
        let picture = Rect::new(256, 192, 128, 96);
        photo(&mut frame, picture, 40, 160);

        let boxes = found(&frame);

        assert!(boxes.iter().any(|b| b.contains(picture)), "{boxes:?}");
        assert!(boxes.iter().all(|b| b.width < 200), "{boxes:?}");
    }

    #[test]
    fn a_picture_of_weak_contrast_is_still_boxed() {
        let mut frame = page();
        let picture = Rect::new(160, 120, 200, 160);
        speckled(&mut frame, picture);

        let boxes = found(&frame);

        assert!(boxes.iter().any(|b| b.contains(picture)), "{boxes:?}");
    }

    #[test]
    fn a_picture_is_boxed_to_the_pixel() {
        let mut frame = page();
        let picture = Rect::new(101, 63, 203, 149);
        photo(&mut frame, picture, 20, 200);

        assert_eq!(found(&frame), vec![picture]);
    }

    #[test]
    fn a_page_of_text_and_flat_boxes_holds_no_picture() {
        let mut frame = page();
        text(&mut frame, Rect::new(40, 40, 500, 200));
        for y in 300..420 {
            for x in 50..350 {
                frame.put_pixel(x, y, Rgb([50, 204, 58]));
            }
        }

        assert_eq!(found(&frame), vec![]);
    }

    #[test]
    fn pictures_either_side_of_a_narrow_gutter_are_boxed_apart() {
        let mut frame = page();
        let (left, right) = (Rect::new(64, 64, 125, 100), Rect::new(193, 64, 130, 100));
        photo(&mut frame, left, 20, 200);
        photo(&mut frame, right, 20, 200);

        let both = Rect::new(64, 64, 259, 100);
        assert_eq!(found(&frame), vec![left, both, right]);
    }

    #[test]
    fn a_background_picture_behind_a_card_is_one_box() {
        let mut frame = page();
        let background = Rect::new(0, 48, 640, 432);
        photo(&mut frame, background, 20, 200);
        for y in 150..300 {
            for x in 200..440 {
                frame.put_pixel(x, y, Rgb([255, 255, 255]));
            }
        }

        assert_eq!(found(&frame), vec![background]);
    }

    #[test]
    fn a_faded_picture_is_boxed() {
        let mut frame = page();
        let picture = Rect::new(100, 100, 160, 120);
        photo(&mut frame, picture, 225, 12);

        assert_eq!(found(&frame), vec![picture]);
    }

    #[test]
    fn a_thumbnail_the_size_of_an_avatar_is_boxed() {
        let mut frame = page();
        let avatar = Rect::new(13, 21, 32, 32);
        photo(&mut frame, avatar, 20, 200);

        assert_eq!(found(&frame), vec![avatar]);
    }

    #[test]
    fn a_frame_too_small_to_analyse_reports_failure() {
        assert_eq!(find(&RgbImage::new(4, 400)), None);
    }

    fn fill(frame: &mut RgbImage, rect: Rect, colour: Rgb<u8>) {
        for y in rect.y..rect.y + rect.height {
            for x in rect.x..rect.x + rect.width {
                frame.put_pixel(x, y, colour);
            }
        }
    }

    #[test]
    fn a_picture_in_a_window_over_a_wallpaper_is_boxed_too() {
        let mut frame = page();
        let wallpaper = Rect::new(0, 0, 640, 480);
        let thumbnail = Rect::new(240, 180, 96, 64);
        photo(&mut frame, wallpaper, 20, 200);
        fill(
            &mut frame,
            Rect::new(200, 140, 240, 200),
            Rgb([255, 255, 255]),
        );
        photo(&mut frame, thumbnail, 40, 180);

        assert_eq!(found(&frame), vec![wallpaper, thumbnail]);
    }

    #[test]
    fn pictures_touching_without_a_gutter_are_also_boxed_apart() {
        let mut frame = page();
        let (left, right) = (Rect::new(60, 60, 120, 90), Rect::new(180, 60, 120, 90));
        photo(&mut frame, left, 40, 10);
        photo(&mut frame, right, 200, 10);

        assert_eq!(found(&frame), vec![left, Rect::new(60, 60, 240, 90), right]);
    }

    #[test]
    fn a_gradient_is_not_a_picture() {
        let mut frame = page();
        for y in 40..440 {
            for x in 40..600 {
                let (across, down) = (((x - 40) / 4) as u8, ((y - 40) / 3) as u8);
                frame.put_pixel(x, y, Rgb([40 + across, 60 + down, 180]));
            }
        }

        assert_eq!(found(&frame), vec![]);
    }

    #[test]
    fn every_picture_in_a_touching_row_is_boxed_apart() {
        let mut frame = page();
        for i in 0..8 {
            let low = if i % 2 == 0 { 40 } else { 200 };
            photo(&mut frame, Rect::new(8 + i * 70, 60, 70, 90), low, 10);
        }

        let boxes = found(&frame);

        for i in 0..8 {
            assert!(
                boxes.contains(&Rect::new(8 + i * 70, 60, 70, 90)),
                "{i}: {boxes:?}"
            );
        }
    }

    const FRAME: (u32, u32) = (1000, 800);

    #[test]
    fn neighbouring_pictures_share_one_square_crop() {
        let boxes = vec![Rect::new(100, 100, 100, 100), Rect::new(210, 100, 100, 100)];

        let crops = share_crops(boxes, FRAME, 224, 96);

        assert_eq!(crops, vec![Rect::new(100, 45, 210, 210)]);
    }

    #[test]
    fn a_picture_is_never_shrunk_below_the_floor_to_share() {
        let boxes = vec![Rect::new(0, 0, 100, 100), Rect::new(300, 0, 100, 100)];

        assert_eq!(share_crops(boxes.clone(), FRAME, 224, 96), boxes);
        assert_eq!(share_crops(boxes, FRAME, 448, 96).len(), 1);
    }

    #[test]
    fn the_smallest_member_limits_the_crop() {
        let boxes = vec![Rect::new(0, 0, 300, 300), Rect::new(320, 0, 40, 40)];

        assert_eq!(share_crops(boxes.clone(), FRAME, 224, 96), boxes);
    }

    #[test]
    fn a_lone_picture_is_squared_to_cost_one_pass() {
        let crops = share_crops(vec![Rect::new(400, 300, 200, 150)], FRAME, 224, 96);

        assert_eq!(crops, vec![Rect::new(400, 275, 200, 200)]);
    }

    #[test]
    fn a_squared_crop_stays_inside_the_frame() {
        let crops = share_crops(vec![Rect::new(940, 0, 60, 40)], FRAME, 224, 96);

        assert_eq!(crops, vec![Rect::new(940, 0, 60, 60)]);
        let crops = share_crops(vec![Rect::new(0, 100, 1000, 500)], FRAME, 224, 96);
        assert_eq!(crops, vec![Rect::new(0, 0, 1000, 800)]);
    }

    #[test]
    fn a_thin_strip_costs_no_more_than_the_cells_it_crosses() {
        let crops = share_crops(vec![Rect::new(0, 300, 600, 40)], FRAME, 224, 96);

        assert!(crops.len() <= 3, "{crops:?}");
        let covered = |x| crops.iter().any(|c| c.x <= x && x < c.x + c.width);
        assert!((0..600).all(covered), "{crops:?}");
    }

    #[test]
    fn every_box_of_a_grid_ends_up_inside_some_crop() {
        let boxes: Vec<Rect> = (0..30)
            .map(|i| Rect::new(10 + (i % 6) * 140, 10 + (i / 6) * 150, 128, 128))
            .collect();

        let crops = share_crops(boxes.clone(), FRAME, 448, 96);

        assert!(crops.len() <= 6, "{crops:?}");
        for b in boxes {
            assert!(crops.iter().any(|c| c.contains(b)), "{b:?} in {crops:?}");
        }
    }

    #[test]
    fn a_picture_ruled_with_thin_lines_is_still_boxed_whole() {
        for spacing in [12, 16, 20, 24, 40] {
            let mut frame = page();
            let picture = Rect::new(20, 40, 600, 400);
            photo(&mut frame, picture, 20, 200);
            for y in (picture.y + spacing..picture.y + picture.height).step_by(spacing as usize) {
                fill(&mut frame, Rect::new(picture.x, y, picture.width, 1), PAGE);
            }

            let boxes = found(&frame);

            assert!(boxes.contains(&picture), "every {spacing}px: {boxes:?}");
        }
    }

    /// Model passes the crops cost, at `input`.
    fn passes(crops: &[Rect], input: u32) -> usize {
        crops
            .iter()
            .flat_map(|&c| admissible_parts(c))
            .map(|c| {
                let long = f64::from(c.width.max(c.height)) / f64::from(c.width.min(c.height));
                let long = (long * f64::from(input)).round() as u32;
                tile_starts(long, input, input / 2).len()
            })
            .sum()
    }

    const SCREEN: (u32, u32) = (2880, 1800);

    /// Every input-sized cell of the screen, and as many again for what straddles them.
    fn most_passes(input: u32) -> usize {
        2 * (SCREEN.0.div_ceil(input) * SCREEN.1.div_ceil(input)) as usize
    }

    /// A screen tiled with boxes of one size, `gap` apart.
    fn tiled(width: u32, height: u32, gap: u32) -> Vec<Rect> {
        (0..(SCREEN.1 - height) / (height + gap))
            .flat_map(|row| {
                (0..(SCREEN.0 - width) / (width + gap)).map(move |column| {
                    Rect::new(column * (width + gap), row * (height + gap), width, height)
                })
            })
            .collect()
    }

    #[test]
    fn no_screen_of_small_boxes_costs_more_passes_than_it_has_cells() {
        let sides = [
            20, 24, 28, 32, 40, 48, 64, 80, 96, 112, 128, 160, 200, 224, 320,
        ];
        for input in [224, 448] {
            for width in sides {
                for height in sides {
                    for gap in [2, 40] {
                        let boxes = tiled(width, height, gap);
                        let count = boxes.len();

                        let cost = passes(&share_crops(boxes, SCREEN, input, 96), input);

                        assert!(
                            cost <= most_passes(input),
                            "{width}x{height} gap {gap}, {count} boxes at {input}: {cost}"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn a_page_of_textured_squares_is_bounded() {
        for side in [24, 64] {
            let mut frame = RgbImage::from_pixel(SCREEN.0, SCREEN.1, PAGE);
            for square in tiled(side, side, 8) {
                photo(&mut frame, square, 20, 200);
            }
            let boxes = find(&frame).unwrap();

            let cost = passes(&share_crops(boxes, SCREEN, 448, 96), 448);

            assert!(cost <= most_passes(448), "{side}px: {cost}");
        }
    }

    #[test]
    fn small_boxes_that_need_two_passes_in_one_cell_are_scored_once() {
        let boxes = vec![Rect::new(0, 0, 40, 40), Rect::new(150, 150, 40, 40)];

        let crops = share_crops(boxes, FRAME, 224, 96);

        assert_eq!(crops, vec![Rect::new(0, 0, 190, 190)]);
    }

    #[test]
    fn every_box_stays_inside_a_crop_when_a_cell_is_scored_once() {
        let boxes = tiled(32, 32, 8);

        let crops = share_crops(boxes.clone(), SCREEN, 448, 96);

        for b in boxes {
            assert!(crops.iter().any(|c| c.contains(b)), "{b:?}");
        }
    }
}
