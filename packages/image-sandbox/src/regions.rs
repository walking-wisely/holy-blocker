//! Where on a frame the classifier should look.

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

/// Square windows the height or width of the frame, at half a window's stride.
pub fn fixed_tiles(frame: &RgbImage) -> Option<Vec<Rect>> {
    let (width, height) = frame.dimensions();
    let size = width.min(height);
    if size == 0 {
        return None;
    }
    let starts = tile_starts(width.max(height), size, (size / 2).max(1));
    Some(
        starts
            .into_iter()
            .map(|start| {
                if width >= height {
                    Rect::new(start, 0, size, size)
                } else {
                    Rect::new(0, start, size, size)
                }
            })
            .collect(),
    )
}

#[cfg(test)]
mod tests {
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

    #[test]
    fn fixed_tiles_reach_both_edges_of_a_wide_frame() {
        let tiles = fixed_tiles(&RgbImage::new(1000, 400)).unwrap();

        assert_eq!(tiles.first(), Some(&Rect::new(0, 0, 400, 400)));
        assert_eq!(tiles.last(), Some(&Rect::new(600, 0, 400, 400)));
    }
}
