//! Keeps the classifier off screen regions it has already answered for.

use std::cmp::Reverse;
use std::collections::{HashMap, HashSet, VecDeque};
use std::hash::{BuildHasher, Hasher, RandomState};
use std::time::{Duration, Instant};

use crate::classifier::ClassifyResult;
use crate::preprocess::{PreprocessConfig, admissible, preprocess_rows, tile_count};
use crate::raw::Frame;
use crate::regions::{Rect, admissible_parts, share_crops};
use crate::tile::Tile;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct GateConfig {
    /// How often the whole frame is classified whatever else is skipped.
    pub whole_frame_interval: Duration,
    /// A region is flat when no block of it has a channel spanning more than this.
    pub flat_block_range: u8,
    /// Model passes a scan stops at. Regions left over are taken by later scans.
    pub pass_budget: usize,
}

/// A scan every 500 ms at about 74 ms a pass on the Neural Engine of an M5.
pub const PASS_BUDGET: usize = 6;

/// Block edge in frame pixels. Judging blocks rather than the region keeps a small picture on a
/// plain background from being averaged away.
const FLAT_BLOCK: u32 = 16;

impl Default for GateConfig {
    fn default() -> Self {
        Self {
            whole_frame_interval: Duration::from_secs(30),
            flat_block_range: 8,
            pass_budget: PASS_BUDGET,
        }
    }
}

/// Per-class maxima over every region that has a score.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Scores {
    pub sexy: f32,
    pub explicit: f32,
    /// The four level probabilities of the input with the highest `sexy`, and of the one with
    /// the highest `explicit`.
    pub sexy_levels: [f32; 4],
    pub explicit_levels: [f32; 4],
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Scan {
    /// `None` when no region has a score.
    pub scores: Option<Scores>,
    /// False when a region could not be classified.
    pub complete: bool,
    pub scored: usize,
    pub reused: usize,
    /// Regions skipped for having nothing in them.
    pub flat: usize,
    /// Regions on this frame that still wait for a pass.
    pub pending: usize,
    /// Scanning the same pixels again could change the answer.
    pub unfinished: bool,
    /// The crop the highest `explicit` score came from.
    pub explicit_rect: Option<Rect>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
struct Key {
    width: u32,
    height: u32,
    pixels: u64,
}

/// Positive scores kept after their pixels leave the screen.
const REMEMBERED_POSITIVES: usize = 1024;

/// How long a positive place whose pixels changed keeps counting when it cannot be rescored.
const HOLD_LIMIT: Duration = Duration::from_secs(10);

/// A place scored positive. It counts until the pixels now there are scored.
#[derive(Debug, Clone, Copy)]
struct Held {
    rect: Rect,
    key: Key,
    scores: Scores,
    changed_since: Option<Instant>,
    /// Since when every scan has asked the model about the changed pixels and had no answer.
    failing_since: Option<Instant>,
}

/// Holds scores in memory only, keyed by a hash of every source pixel of a region.
pub struct Gate {
    config: GateConfig,
    hasher: RandomState,
    geometry: Option<(u32, u32)>,
    cache: HashMap<Key, Scores>,
    /// Scores that would act, oldest first. Only the whole-frame pass may have seen one, so
    /// forgetting it would lift a block when the same pixels return.
    positives: VecDeque<(Key, Scores)>,
    /// Regions waiting for a pass. Nothing joins until it is empty, so whatever was in it when
    /// it was filled is reached, however much changes meanwhile.
    sweep: VecDeque<Rect>,
    /// Places scored positive, whether or not the finder still boxes them the same way.
    held: Vec<Held>,
    /// Frame hash, the crops found in it and how many of its boxes were flat.
    found: Option<(Key, Vec<Rect>, usize)>,
    last_whole: Option<Instant>,
    whole_positive: bool,
}

impl Gate {
    pub fn new(config: GateConfig) -> Self {
        Self {
            config,
            hasher: RandomState::new(),
            geometry: None,
            cache: HashMap::new(),
            positives: VecDeque::new(),
            sweep: VecDeque::new(),
            held: Vec::new(),
            found: None,
            last_whole: None,
            whole_positive: false,
        }
    }

    pub fn reset(&mut self) {
        self.geometry = None;
        self.cache.clear();
        self.positives.clear();
        self.sweep.clear();
        self.held.clear();
        self.found = None;
        self.last_whole = None;
        self.whole_positive = false;
    }

    /// `find` returning `None` classifies the whole frame. `positive` says whether a score
    /// would act, which keeps the whole-frame pass running until it comes back clean, and
    /// `blocks` whether it is enough to answer at once.
    ///
    /// A positive place keeps counting until what is there now scores clean or has nothing in
    /// it. Changed places are rescored before anything else.
    ///
    /// A scan stops at the pass budget. When the regions waiting need more than that, the whole
    /// frame is scored first and the rest are carried over, largest first.
    #[allow(clippy::too_many_arguments)]
    pub fn scan<F: Frame>(
        &mut self,
        frame: &F,
        now: Instant,
        preprocess: &PreprocessConfig,
        find: &dyn Fn(&F) -> Option<Vec<Rect>>,
        positive: &dyn Fn(Scores) -> bool,
        blocks: &dyn Fn(Scores) -> bool,
        classify: &mut dyn FnMut(&Tile) -> Option<ClassifyResult>,
    ) -> Scan {
        let (width, height) = frame.dimensions();
        if self.geometry != Some((width, height)) {
            self.reset();
            self.geometry = Some((width, height));
        }
        let mut pass = Scan {
            scores: None,
            complete: true,
            scored: 0,
            reused: 0,
            flat: 0,
            pending: 0,
            unfinished: false,
            explicit_rect: None,
        };
        if admissible(width, height, preprocess).is_err() {
            return pass;
        }

        let whole = Rect::new(0, 0, width, height);
        let frame_key = self.key(frame, whole);
        let (regions, flat) = match &self.found {
            Some((key, regions, flat)) if *key == frame_key => (regions.clone(), *flat),
            _ => {
                let mut boxes = find(frame).unwrap_or_else(|| vec![whole]);
                let found = boxes.len();
                boxes.retain(|&b| !is_flat(frame, b, self.config.flat_block_range));
                let flat = found - boxes.len();
                let (input, floor) = (preprocess.input_size, preprocess.min_dimension);
                let regions: Vec<Rect> = share_crops(boxes, (width, height), input, floor)
                    .into_iter()
                    .flat_map(admissible_parts)
                    .collect();
                self.found = Some((frame_key, regions.clone(), flat));
                (regions, flat)
            }
        };
        pass.flat = flat;

        let due = self
            .last_whole
            .is_none_or(|last| now.duration_since(last) >= self.config.whole_frame_interval);
        let mut used = HashSet::from([frame_key]);
        let mut waiting = Vec::new();
        for &region in regions.iter().filter(|&&region| region != whole) {
            let key = self.key(frame, region);
            used.insert(key);
            match self.known(key) {
                Some(scores) => {
                    pass.reused += 1;
                    self.cache.insert(key, scores);
                    pass.include(scores, region);
                    if positive(scores) {
                        self.hold(region, key, scores);
                    }
                }
                None => waiting.push((region, key)),
            }
        }

        let cost = |rect: Rect| tile_count(rect.width, rect.height, preprocess);
        let mut spent = 0;
        let mut changed = Vec::new();
        for mut held in std::mem::take(&mut self.held) {
            let key = self.key(frame, held.rect);
            if key == held.key {
                held.changed_since = None;
                held.failing_since = None;
            } else if is_flat(frame, held.rect, self.config.flat_block_range) {
                continue;
            } else if let Some(scores) = self.known(key) {
                if !positive(scores) {
                    continue;
                }
                held = Held {
                    key,
                    scores,
                    changed_since: None,
                    failing_since: None,
                    ..held
                };
            } else {
                held.changed_since.get_or_insert(now);
                changed.push((held, key));
            }
            if held.changed_since.is_none() {
                used.insert(held.key);
                pass.include(held.scores, held.rect);
            }
            self.held.push(held);
        }

        changed.sort_by_key(|(held, _)| (!blocks(held.scores), held.changed_since));
        let mut stopped = false;
        for (held, key) in changed {
            stopped |= pass.scores.is_some_and(blocks)
                || (spent > 0 && spent + cost(held.rect) > self.config.pass_budget);
            if stopped {
                if let Some(h) = self.held.iter_mut().find(|h| h.rect == held.rect) {
                    h.failing_since = None;
                }
                continue;
            }
            spent += cost(held.rect);
            if let Some(scores) = self.score(frame, held.rect, key, preprocess, classify, &mut pass)
            {
                used.insert(key);
                self.held.retain(|h| h.rect != held.rect);
                if positive(scores) {
                    self.hold(held.rect, key, scores);
                }
            } else if let Some(i) = self.held.iter().position(|h| h.rect == held.rect) {
                let since = *self.held[i].failing_since.get_or_insert(now);
                if now.duration_since(since) > HOLD_LIMIT {
                    self.held.remove(i);
                }
            }
        }
        for held in &self.held {
            pass.include(held.scores, held.rect);
        }

        let whole_cost = if due || self.known(frame_key).is_none() {
            cost(whole)
        } else {
            0
        };
        let wanted = due || self.whole_positive || whole_cost == 0 || regions.contains(&whole);
        let unscored = waiting.iter().filter(|(_, key)| self.known(*key).is_none());
        let overflow = spent
            + unscored.map(|&(rect, _)| cost(rect)).sum::<usize>()
            + if wanted { whole_cost } else { 0 }
            > self.config.pass_budget;

        // Nothing is spent once the answer is already a block.
        let mut blocked = pass.scores.is_some_and(blocks);
        if (wanted || overflow) && (!blocked || whole_cost == 0) {
            spent += whole_cost;
            // A due pass that fails leaves the earlier answer for these pixels standing.
            let fresh = due
                .then(|| classify_crop(frame, whole, preprocess, classify))
                .flatten();
            let scores = match fresh {
                Some(scores) => {
                    pass.scored += 1;
                    self.positives.retain(|(key, _)| *key != frame_key);
                    self.cache.insert(frame_key, scores);
                    pass.include(scores, whole);
                    self.last_whole = Some(now);
                    Some(scores)
                }
                None if due => {
                    pass.complete = false;
                    let earlier = self.known(frame_key);
                    if let Some(scores) = earlier {
                        self.cache.insert(frame_key, scores);
                        pass.include(scores, whole);
                    }
                    earlier
                }
                None => self.score(frame, whole, frame_key, preprocess, classify, &mut pass),
            };
            if let Some(scores) = scores {
                self.whole_positive = positive(scores);
                if self.whole_positive {
                    self.hold(whole, frame_key, scores);
                } else {
                    self.held.retain(|h| h.rect != whole);
                }
                blocked |= blocks(scores);
            }
        }

        let mut taken = false;
        let mut refilled = false;
        while !blocked {
            let Some(&rect) = self.sweep.front() else {
                if refilled {
                    break;
                }
                refilled = true;
                let mut next: Vec<Rect> = waiting
                    .iter()
                    .filter(|(_, key)| self.known(*key).is_none())
                    .map(|&(rect, _)| rect)
                    .collect();
                next.sort_by_key(|r| Reverse(u64::from(r.width) * u64::from(r.height)));
                self.sweep.extend(next);
                continue;
            };
            let key = self.key(frame, rect);
            if self.known(key).is_some() || is_flat(frame, rect, self.config.flat_block_range) {
                self.sweep.pop_front();
                continue;
            }
            // One region goes through whatever it costs, so that the sweep always advances.
            if taken && spent + cost(rect) > self.config.pass_budget {
                break;
            }
            self.sweep.pop_front();
            taken = true;
            spent += cost(rect);
            if let Some(scores) = self.score(frame, rect, key, preprocess, classify, &mut pass) {
                used.insert(key);
                if positive(scores) {
                    self.hold(rect, key, scores);
                }
                blocked = blocks(scores);
            }
        }

        pass.pending = waiting
            .iter()
            .filter(|(_, key)| self.known(*key).is_none())
            .count();
        pass.complete &= pass.pending == 0;
        pass.unfinished = !pass.complete
            || !self.sweep.is_empty()
            || self.held.iter().any(|h| h.changed_since.is_some());

        for (key, scores) in std::mem::take(&mut self.cache) {
            if used.contains(&key) {
                self.cache.insert(key, scores);
            } else if positive(scores) && !self.positives.iter().any(|(k, _)| *k == key) {
                if self.positives.len() == REMEMBERED_POSITIVES {
                    self.positives.pop_front();
                }
                self.positives.push_back((key, scores));
            }
        }
        pass
    }

    fn hold(&mut self, rect: Rect, key: Key, scores: Scores) {
        self.held.retain(|h| h.rect != rect);
        if self.held.len() < REMEMBERED_POSITIVES {
            self.held.push(Held {
                rect,
                key,
                scores,
                changed_since: None,
                failing_since: None,
            });
        }
    }

    fn known(&self, key: Key) -> Option<Scores> {
        self.cache.get(&key).copied().or_else(|| {
            let remembered = self.positives.iter().find(|(k, _)| *k == key);
            remembered.map(|&(_, scores)| scores)
        })
    }

    fn key<F: Frame>(&self, frame: &F, rect: Rect) -> Key {
        let mut hasher = self.hasher.build_hasher();
        let mut scratch = Vec::new();
        for y in rect.y..rect.y + rect.height {
            hasher.write(frame.rgb_row(rect.x, y, rect.width, &mut scratch));
        }
        Key {
            width: rect.width,
            height: rect.height,
            pixels: hasher.finish(),
        }
    }

    fn score<F: Frame>(
        &mut self,
        frame: &F,
        rect: Rect,
        key: Key,
        preprocess: &PreprocessConfig,
        classify: &mut dyn FnMut(&Tile) -> Option<ClassifyResult>,
        pass: &mut Scan,
    ) -> Option<Scores> {
        let scores = match self.known(key) {
            Some(scores) => {
                pass.reused += 1;
                self.cache.insert(key, scores);
                scores
            }
            None => {
                let Some(scores) = classify_crop(frame, rect, preprocess, classify) else {
                    pass.complete = false;
                    return None;
                };
                pass.scored += 1;
                self.cache.insert(key, scores);
                scores
            }
        };
        pass.include(scores, rect);
        Some(scores)
    }
}

impl Scan {
    fn include(&mut self, scores: Scores, rect: Rect) {
        if self.scores.is_none_or(|max| scores.explicit > max.explicit) {
            self.explicit_rect = Some(rect);
        }
        self.scores = Some(self.scores.map_or(scores, |max| max.max(scores)));
    }
}

impl Scores {
    fn max(mut self, other: Self) -> Self {
        if other.sexy > self.sexy {
            (self.sexy, self.sexy_levels) = (other.sexy, other.sexy_levels);
        }
        if other.explicit > self.explicit {
            (self.explicit, self.explicit_levels) = (other.explicit, other.explicit_levels);
        }
        self
    }
}

/// Whether no block of the region spans more than `range` in any channel.
pub fn is_flat<F: Frame>(frame: &F, rect: Rect, range: u8) -> bool {
    let mut scratch = Vec::new();
    let (right, bottom) = (rect.x + rect.width, rect.y + rect.height);
    (rect.y..bottom).step_by(FLAT_BLOCK as usize).all(|top| {
        (rect.x..right).step_by(FLAT_BLOCK as usize).all(|left| {
            let width = right.min(left + FLAT_BLOCK) - left;
            let (mut low, mut high) = ([u8::MAX; 3], [u8::MIN; 3]);
            for y in top..bottom.min(top + FLAT_BLOCK) {
                for pixel in frame.rgb_row(left, y, width, &mut scratch).chunks_exact(3) {
                    for channel in 0..3 {
                        low[channel] = low[channel].min(pixel[channel]);
                        high[channel] = high[channel].max(pixel[channel]);
                    }
                }
            }
            (0..3).all(|c| high[c] - low[c] <= range)
        })
    })
}

/// Maximum over the crop's tiles. A crop under the size floor is enlarged.
fn classify_crop<F: Frame>(
    frame: &F,
    rect: Rect,
    preprocess: &PreprocessConfig,
    classify: &mut dyn FnMut(&Tile) -> Option<ClassifyResult>,
) -> Option<Scores> {
    let enlarging = PreprocessConfig {
        min_dimension: 1,
        ..*preprocess
    };
    let tiles = preprocess_rows(frame.pixel_rows(rect), &enlarging).ok()?;
    let mut max = Scores::default();
    for tile in &tiles {
        let result = classify(tile)?;
        max = max.max(Scores {
            sexy: result.sexy_score,
            explicit: result.explicit_score,
            sexy_levels: result.levels,
            explicit_levels: result.levels,
        });
    }
    Some(max)
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use image::{Rgb, RgbImage, imageops};

    use super::*;
    use crate::raw::{PixelLayout, RawFrame};

    const WIDTH: u32 = 640;
    const HEIGHT: u32 = 320;

    fn noise(width: u32, height: u32) -> RgbImage {
        RgbImage::from_fn(width, height, |x, y| {
            let v = (x.wrapping_mul(31) ^ y.wrapping_mul(17)).wrapping_mul(2654435761) >> 13;
            Rgb([v as u8, (v >> 8) as u8, (v >> 16) as u8])
        })
    }

    /// Too far apart to share a crop.
    fn halves(_: &RgbImage) -> Option<Vec<Rect>> {
        Some(vec![Rect::new(0, 0, 100, 100), Rect::new(500, 60, 100, 100)])
    }

    struct Fake {
        gate: Gate,
        start: Instant,
        calls: Cell<usize>,
        explicit: f32,
        blocks_at: f32,
        broken: bool,
    }

    impl Fake {
        fn new() -> Self {
            Self {
                gate: Gate::new(GateConfig::default()),
                start: Instant::now(),
                calls: Cell::new(0),
                explicit: 0.1,
                blocks_at: 0.5,
                broken: false,
            }
        }

        fn scan(&mut self, frame: &RgbImage, secs: u64) -> (Scan, usize) {
            self.scan_with(frame, secs, &halves)
        }

        fn scan_with(
            &mut self,
            frame: &RgbImage,
            secs: u64,
            find: &dyn Fn(&RgbImage) -> Option<Vec<Rect>>,
        ) -> (Scan, usize) {
            let before = self.calls.get();
            let (explicit, broken) = (self.explicit, self.broken);
            let blocks_at = self.blocks_at;
            let calls = &self.calls;
            let scan = self.gate.scan(
                frame,
                self.start + Duration::from_secs(secs),
                &PreprocessConfig::default(),
                find,
                &|s| s.explicit >= 0.5,
                &|s| s.explicit >= blocks_at,
                &mut |_| {
                    calls.set(calls.get() + 1);
                    (!broken).then_some(ClassifyResult {
                        safe_score: 1.0 - explicit,
                        sexy_score: 0.0,
                        explicit_score: explicit,
                        levels: [1.0 - explicit, 0.0, 0.0, explicit],
                    })
                },
            );
            (scan, self.calls.get() - before)
        }

        /// The first scan includes the whole-frame pass.
        fn primed(frame: &RgbImage) -> Self {
            let mut fake = Self::new();
            fake.scan(frame, 0);
            fake
        }
    }

    #[test]
    fn the_first_scan_classifies_the_whole_frame_and_each_region() {
        let mut fake = Fake::new();

        let (scan, calls) = fake.scan(&noise(WIDTH, HEIGHT), 0);

        assert_eq!(scan.scored, 3);
        assert_eq!(
            calls,
            2 + 3,
            "two square regions and a 2:1 frame of three tiles"
        );
        assert_eq!(scan.scores.unwrap().explicit, 0.1);
    }

    #[test]
    fn an_unchanged_frame_costs_no_model_pass_and_keeps_its_scores() {
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::primed(&frame);

        let (scan, calls) = fake.scan(&frame, 1);

        assert_eq!((calls, scan.scored, scan.reused), (0, 0, 3));
        assert_eq!(scan.scores.unwrap().explicit, 0.1);
    }

    #[test]
    fn a_single_changed_pixel_reclassifies_only_its_region() {
        let mut frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::primed(&frame);
        frame.get_pixel_mut(500, 100).0[2] ^= 1;

        let (scan, calls) = fake.scan(&frame, 1);

        assert_eq!((calls, scan.scored, scan.reused), (1, 1, 1));
    }

    #[test]
    fn the_verdict_is_the_maximum_over_cached_and_new_regions() {
        let mut frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::new();
        fake.explicit = 0.4;
        fake.scan(&frame, 0);
        fake.explicit = 0.2;
        frame.get_pixel_mut(500, 100).0[2] ^= 1;

        let (scan, _) = fake.scan(&frame, 1);

        assert_eq!(scan.scores.unwrap().explicit, 0.4);
    }

    #[test]
    fn the_whole_frame_is_classified_again_after_the_interval() {
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::primed(&frame);

        assert_eq!(fake.scan(&frame, 29).1, 0);
        assert_eq!(fake.scan(&frame, 30).1, 3);
        assert_eq!(fake.scan(&frame, 31).1, 0);
    }

    #[test]
    fn a_positive_whole_frame_is_followed_until_it_comes_back_clean() {
        let mut frame = noise(WIDTH, HEIGHT);
        let nothing = |_: &RgbImage| Some(Vec::new());
        let mut fake = Fake::new();
        fake.explicit = 0.9;
        fake.scan_with(&frame, 0, &nothing);

        let (still, calls) = fake.scan_with(&frame, 1, &nothing);
        assert_eq!((calls, still.scores.unwrap().explicit), (0, 0.9));

        fake.explicit = 0.1;
        frame.get_pixel_mut(0, 0).0[0] ^= 1;
        let (changed, calls) = fake.scan_with(&frame, 2, &nothing);
        assert_eq!((calls, changed.scores.unwrap().explicit), (3, 0.1));

        frame.get_pixel_mut(0, 0).0[0] ^= 1;
        assert_eq!(fake.scan_with(&frame, 3, &nothing).1, 0);
    }

    #[test]
    fn a_whole_frame_rescore_that_fails_leaves_the_earlier_positive() {
        let nothing = |_: &RgbImage| Some(Vec::new());
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::new();
        fake.explicit = 0.9;
        fake.blocks_at = 0.95;
        fake.scan_with(&frame, 0, &nothing);
        fake.broken = true;

        let (failed, _) = fake.scan_with(&frame, 30, &nothing);
        fake.broken = false;
        fake.explicit = 0.1;
        let (_, calls) = fake.scan_with(&frame, 31, &nothing);
        let (after, _) = fake.scan_with(&frame, 32, &nothing);

        assert_eq!(failed.scores.map(|s| s.explicit), Some(0.9));
        assert!(!failed.complete);
        assert_eq!((calls, after.scores.unwrap().explicit), (3, 0.1));
    }

    #[test]
    fn a_region_that_could_not_be_classified_is_not_remembered() {
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::new();
        fake.broken = true;
        let (failed, _) = fake.scan(&frame, 0);
        assert_eq!((failed.scores, failed.complete), (None, false));

        fake.broken = false;
        let (scan, calls) = fake.scan(&frame, 1);

        assert_eq!(calls, 5, "the whole-frame pass is still due too");
        assert!(scan.complete);
    }

    #[test]
    fn a_change_of_frame_geometry_drops_what_was_remembered() {
        let mut fake = Fake::primed(&noise(WIDTH, HEIGHT));

        let (scan, _) = fake.scan(&noise(WIDTH, HEIGHT + 2), 1);

        assert_eq!((scan.reused, scan.scored), (0, 3));
    }

    #[test]
    fn reset_drops_what_was_remembered() {
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::primed(&frame);
        fake.gate.reset();

        assert_eq!(fake.scan(&frame, 1).1, 5);
    }

    #[test]
    fn a_finder_that_fails_leaves_the_whole_frame_to_be_classified() {
        let mut frame = noise(WIDTH, HEIGHT);
        let failed = |_: &RgbImage| None;
        let mut fake = Fake::new();
        fake.scan_with(&frame, 0, &failed);
        frame.get_pixel_mut(0, 0).0[0] ^= 1;

        let (scan, calls) = fake.scan_with(&frame, 1, &failed);

        assert_eq!((calls, scan.scored), (3, 1));
    }

    #[test]
    fn a_region_under_the_size_floor_is_enlarged_rather_than_dropped() {
        let small = |_: &RgbImage| Some(vec![Rect::new(10, 10, 40, 40)]);
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::new();
        fake.scan_with(&frame, 0, &|_| Some(Vec::new()));
        fake.gate.found = None;

        let (scan, calls) = fake.scan_with(&frame, 1, &small);

        assert_eq!((scan.scored, calls), (1, 1));
    }

    #[test]
    fn a_frame_below_the_size_floor_has_no_score() {
        let mut fake = Fake::new();

        let (scan, calls) = fake.scan_with(&noise(64, 64), 0, &|_| None);

        assert_eq!((scan.scores, calls), (None, 0));
    }

    fn plain() -> RgbImage {
        RgbImage::from_pixel(WIDTH, HEIGHT, Rgb([240, 240, 240]))
    }

    #[test]
    fn a_flat_region_is_not_classified() {
        let mut frame = plain();
        let mut fake = Fake::primed(&frame);
        frame.put_pixel(0, 0, Rgb([236, 240, 240]));

        let (scan, calls) = fake.scan(&frame, 1);

        assert_eq!(
            (calls, scan.scored, scan.flat, scan.scores),
            (0, 0, 2, None)
        );
    }

    #[test]
    fn the_whole_frame_pass_classifies_a_flat_frame() {
        let (scan, calls) = Fake::new().scan(&plain(), 0);

        assert_eq!((calls, scan.scored, scan.flat), (3, 1, 2));
    }

    #[test]
    fn a_small_picture_on_a_plain_background_is_classified() {
        let mut frame = plain();
        let mut fake = Fake::primed(&frame);
        imageops::replace(&mut frame, &noise(20, 20), 500, 100);

        let (scan, calls) = fake.scan(&frame, 1);

        assert_eq!((calls, scan.scored, scan.flat), (1, 1, 1));
    }

    #[test]
    fn neighbouring_boxes_cost_one_pass_between_them() {
        let pair =
            |_: &RgbImage| Some(vec![Rect::new(0, 0, 100, 100), Rect::new(110, 0, 100, 100)]);
        let frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::new();

        let (scan, calls) = fake.scan_with(&frame, 0, &pair);

        assert_eq!((scan.scored, calls), (2, 3 + 1));
    }

    #[test]
    fn a_positive_frame_is_still_positive_when_it_comes_back() {
        let nothing = |_: &RgbImage| Some(Vec::new());
        let first = noise(WIDTH, HEIGHT);
        let mut other = first.clone();
        other.get_pixel_mut(0, 0).0[0] ^= 1;
        let mut fake = Fake::new();
        fake.explicit = 0.9;
        fake.scan_with(&first, 0, &nothing);
        fake.explicit = 0.1;
        fake.scan_with(&other, 1, &nothing);

        let (back, calls) = fake.scan_with(&first, 2, &nothing);

        assert_eq!((calls, back.scores.unwrap().explicit), (0, 0.9));
    }

    #[test]
    fn a_positive_region_is_not_scored_again_when_it_comes_back() {
        let frame = noise(WIDTH, HEIGHT);
        let mut other = frame.clone();
        other.get_pixel_mut(100, 100).0[0] ^= 1;
        let mut fake = Fake::new();
        fake.explicit = 0.9;
        fake.scan(&frame, 0);
        fake.scan(&other, 1);

        let (_, calls) = fake.scan(&frame, 2);

        assert_eq!(calls, 0);
    }

    // --- the pass budget ---------------------------------------------------

    /// A small model geometry, so that a screen of regions stays cheap to build.
    fn small() -> PreprocessConfig {
        PreprocessConfig {
            input_size: 64,
            min_dimension: 32,
            ..PreprocessConfig::default()
        }
    }

    /// Eight 40 px boxes, too far apart to share a crop.
    fn spots() -> Vec<Rect> {
        (0..8)
            .map(|i| Rect::new(60 + (i % 4) * 240, 60 + (i / 4) * 240, 40, 40))
            .collect()
    }

    fn page(boxes: &[Rect]) -> RgbImage {
        let mut frame = RgbImage::from_pixel(1000, 500, Rgb([30, 30, 30]));
        for (i, &b) in boxes.iter().enumerate() {
            paint(&mut frame, b, i as u32);
        }
        frame
    }

    fn paint(frame: &mut RgbImage, rect: Rect, seed: u32) {
        let picture = RgbImage::from_fn(rect.width, rect.height, |x, y| {
            let v = if (x / 4 + y / 4 + seed).is_multiple_of(2) { 40 } else { 90 + seed as u8 % 100 };
            Rgb([v, v, v])
        });
        imageops::replace(frame, &picture, rect.x.into(), rect.y.into());
    }

    /// What the fake classifier calls explicit: mostly red.
    fn paint_explicit(frame: &mut RgbImage, rect: Rect) {
        let picture = RgbImage::from_fn(rect.width, rect.height, |x, y| {
            Rgb([if (x / 4 + y / 4).is_multiple_of(2) { 255 } else { 200 }, 0, 0])
        });
        imageops::replace(frame, &picture, rect.x.into(), rect.y.into());
    }

    struct Budgeted {
        gate: Gate,
        now: Instant,
        broken: bool,
    }

    impl Budgeted {
        fn new() -> Self {
            Self {
                gate: Gate::new(GateConfig {
                    pass_budget: 6,
                    ..GateConfig::default()
                }),
                now: Instant::now(),
                broken: false,
            }
        }

        /// The scan and the model passes it cost.
        fn scan(&mut self, frame: &RgbImage, boxes: &[Rect]) -> (Scan, usize) {
            let mut calls = 0;
            let red = |tensor: &[f32]| {
                let size = tensor.len() / 3;
                let mean = |c: usize| tensor[c * size..(c + 1) * size].iter().sum::<f32>() / size as f32;
                mean(0) > 1.0 && mean(1) < -1.0
            };
            let green = |tensor: &[f32]| {
                let size = tensor.len() / 3;
                let mean =
                    |c: usize| tensor[c * size..(c + 1) * size].iter().sum::<f32>() / size as f32;
                mean(1) > 1.0 && mean(0) < -1.0
            };
            let broken = self.broken;
            self.now += Duration::from_millis(500);
            let scan = self.gate.scan(
                frame,
                self.now,
                &small(),
                &|_| Some(boxes.to_vec()),
                &|s| s.explicit >= 0.5 || s.sexy >= 0.5,
                &|s| s.explicit >= 0.5,
                &mut |tile| {
                    calls += 1;
                    let tensor = &tile.to_tensor()[..];
                    let explicit = if red(tensor) { 0.9 } else { 0.1 };
                    let sexy = if green(tensor) { 0.9 } else { explicit };
                    (!broken).then_some(ClassifyResult {
                        safe_score: 1.0 - sexy,
                        sexy_score: sexy,
                        explicit_score: explicit,
                        levels: [1.0 - explicit, 0.0, 0.0, explicit],
                    })
                },
            );
            (scan, calls)
        }
    }

    fn explicit(scan: Scan) -> f32 {
        scan.scores.map_or(0.0, |s| s.explicit)
    }

    #[test]
    fn a_scan_over_the_budget_takes_the_whole_frame_first_and_leaves_the_rest_pending() {
        let boxes = spots();
        let mut gate = Budgeted::new();

        let (scan, calls) = gate.scan(&page(&boxes), &boxes);

        assert_eq!(calls, 6, "three whole-frame tiles and three regions");
        assert_eq!((scan.scored, scan.pending, scan.complete), (4, 5, false));
    }

    #[test]
    fn carried_over_regions_are_each_scored_once_in_following_scans() {
        let boxes = spots();
        let frame = page(&boxes);
        let mut gate = Budgeted::new();

        let passes: Vec<usize> = (0..4).map(|_| gate.scan(&frame, &boxes).1).collect();
        let (scan, _) = gate.scan(&frame, &boxes);

        assert_eq!(passes, [6, 5, 0, 0]);
        assert_eq!((scan.pending, scan.complete, scan.reused), (0, true, 9));
    }

    #[test]
    fn a_block_is_returned_as_soon_as_one_region_crosses() {
        let boxes = spots();
        let mut frame = page(&boxes);
        paint_explicit(&mut frame, boxes[0]);
        let mut gate = Budgeted::new();

        let (scan, calls) = gate.scan(&frame, &boxes);

        assert_eq!((explicit(scan), calls), (0.9, 4));
        assert_eq!(scan.pending, 7);
    }

    #[test]
    fn a_block_already_on_screen_costs_no_further_pass() {
        let boxes = spots();
        let mut frame = page(&boxes);
        paint_explicit(&mut frame, boxes[0]);
        let mut gate = Budgeted::new();
        gate.scan(&frame, &boxes);

        let (scan, calls) = gate.scan(&frame, &boxes);

        assert_eq!((explicit(scan), calls, scan.pending), (0.9, 0, 7));
    }

    #[test]
    fn a_scan_says_where_its_highest_explicit_score_was() {
        let boxes = spots();
        let mut frame = page(&boxes);
        paint_explicit(&mut frame, boxes[5]);
        let mut gate = Budgeted::new();

        let first = (0..4)
            .map(|_| gate.scan(&frame, &boxes).0)
            .find(|&scan| explicit(scan) >= 0.5)
            .expect("reached");
        let again = gate.scan(&frame, &boxes).0;

        for scan in [first, again] {
            let rect = scan.explicit_rect.expect("a place");
            assert!(rect.x <= boxes[5].x && rect.x + rect.width >= boxes[5].x + boxes[5].width);
            assert!(rect.width < frame.width(), "{rect:?}");
        }
    }

    #[test]
    fn larger_regions_are_scored_first() {
        let mut boxes = spots();
        boxes[7] = Rect::new(770, 290, 60, 60);
        let mut frame = page(&boxes);
        paint_explicit(&mut frame, boxes[7]);
        let mut gate = Budgeted::new();

        let (scan, calls) = gate.scan(&frame, &boxes);

        assert_eq!((explicit(scan), calls), (0.9, 4));
    }

    #[test]
    fn changing_decoys_do_not_starve_a_still_region() {
        let boxes = spots();
        let mut frame = page(&boxes);
        paint_explicit(&mut frame, boxes[7]);
        let mut gate = Budgeted::new();

        let found = (0..6).position(|round| {
            for (i, &decoy) in boxes[..7].iter().enumerate() {
                paint(&mut frame, decoy, round * 8 + i as u32 + 1);
            }
            explicit(gate.scan(&frame, &boxes).0) >= 0.5
        });

        assert!(found.is_some(), "never reached");
    }

    #[test]
    fn a_region_whose_box_keeps_moving_is_still_reached_and_stays_blocked() {
        let boxes = spots();
        let mut frame = page(&boxes);
        paint_explicit(&mut frame, boxes[7]);
        let mut gate = Budgeted::new();
        let mut verdicts = Vec::new();

        for round in 0..10 {
            let shifted: Vec<Rect> = boxes
                .iter()
                .map(|b| Rect::new(b.x - round % 3, b.y, b.width + round % 3, b.height))
                .collect();
            paint(&mut frame, boxes[0], round);
            verdicts.push(explicit(gate.scan(&frame, &shifted).0) >= 0.5);
        }

        let first = verdicts.iter().position(|&blocked| blocked).expect("reached");
        assert!(verdicts[first..].iter().all(|&blocked| blocked), "{verdicts:?}");
    }

    /// Every box changes on every scan; `red` stays red through its changes.
    fn churn(boxes: &[Rect], red: Option<usize>, tick: u32) -> RgbImage {
        let mut frame = page(boxes);
        for (i, &b) in boxes.iter().enumerate() {
            paint(&mut frame, b, tick * 8 + i as u32);
        }
        if let Some(i) = red {
            let mut b = boxes[i];
            paint_explicit(&mut frame, b);
            b.width = 1;
            paint(&mut frame, b, tick);
        }
        frame
    }

    fn blocked(scan: Scan) -> bool {
        explicit(scan) >= 0.5
    }

    #[test]
    fn a_block_holds_while_the_positive_keeps_changing_among_others_that_do() {
        let boxes = spots();
        let mut gate = Budgeted::new();

        let verdicts: Vec<bool> = (0..20)
            .map(|tick| blocked(gate.scan(&churn(&boxes, Some(5), tick), &boxes).0))
            .collect();

        let first = verdicts.iter().position(|&b| b).expect("reached");
        assert!(verdicts[first..].iter().all(|&b| b), "{verdicts:?}");
    }

    #[test]
    fn a_held_block_lifts_as_soon_as_its_place_is_rescored_clean() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        for tick in 0..6 {
            gate.scan(&churn(&boxes, Some(5), tick), &boxes);
        }

        let (scan, calls) = gate.scan(&churn(&boxes, None, 6), &boxes);

        assert!(!blocked(scan));
        assert!(calls > 0);
    }

    #[test]
    fn a_held_block_lifts_when_its_place_goes_flat() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        for tick in 0..6 {
            gate.scan(&churn(&boxes, Some(5), tick), &boxes);
        }
        let mut frame = churn(&boxes, None, 6);
        let flat = RgbImage::from_pixel(boxes[5].width, boxes[5].height, Rgb([30, 30, 30]));
        imageops::replace(&mut frame, &flat, boxes[5].x.into(), boxes[5].y.into());

        assert!(!blocked(gate.scan(&frame, &[]).0));
    }

    #[test]
    fn a_held_block_stands_while_the_model_fails_and_does_not_stand_for_good() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        for tick in 0..6 {
            gate.scan(&churn(&boxes, Some(5), tick), &boxes);
        }
        gate.broken = true;

        // Half a second a scan.
        let verdicts: Vec<bool> = (6..30)
            .map(|tick| blocked(gate.scan(&churn(&boxes, Some(5), tick), &boxes).0))
            .collect();

        assert!(verdicts[..19].iter().all(|&b| b), "{verdicts:?}");
        assert!(!verdicts[23], "{verdicts:?}");
    }

    fn paint_warm(frame: &mut RgbImage, mut rect: Rect, tick: u32) {
        let picture = RgbImage::from_fn(rect.width, rect.height, |x, y| {
            Rgb([0, if (x / 4 + y / 4).is_multiple_of(2) { 255 } else { 200 }, 0])
        });
        imageops::replace(frame, &picture, rect.x.into(), rect.y.into());
        rect.width = 1;
        paint(frame, rect, tick);
    }

    #[test]
    fn held_places_that_only_warn_do_not_stop_the_sweep() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        let mut found = false;

        for tick in 0..12 {
            let mut frame = churn(&boxes, None, tick);
            for &b in &boxes[..6] {
                paint_warm(&mut frame, b, tick);
            }
            paint_explicit(&mut frame, boxes[7]);
            found |= blocked(gate.scan(&frame, &boxes).0);
        }

        assert!(found);
    }

    /// `boxes[0]` blocks and `boxes[5]`, held since it warned, has turned explicit and keeps
    /// changing.
    fn behind_another_block(gate: &mut Budgeted, boxes: &[Rect]) -> impl Fn(u32) -> RgbImage + use<> {
        let mut frame = page(boxes);
        paint_warm(&mut frame, boxes[5], 0);
        for _ in 0..4 {
            gate.scan(&frame, boxes);
        }
        paint_explicit(&mut frame, boxes[0]);
        assert!(blocked(gate.scan(&frame, boxes).0));
        let b = boxes[5];
        move |tick| {
            let mut frame = frame.clone();
            paint_explicit(&mut frame, b);
            paint(&mut frame, Rect { width: 1, ..b }, tick);
            frame
        }
    }

    fn flatten(frame: &mut RgbImage, rect: Rect) {
        let flat = RgbImage::from_pixel(rect.width, rect.height, Rgb([30, 30, 30]));
        imageops::replace(frame, &flat, rect.x.into(), rect.y.into());
    }

    #[test]
    fn a_held_place_is_not_let_go_while_another_block_keeps_it_from_being_asked() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        let changing = behind_another_block(&mut gate, &boxes);
        for tick in 1..30 {
            gate.scan(&changing(tick), &boxes);
        }

        let mut frame = changing(30);
        flatten(&mut frame, boxes[0]);

        assert!(blocked(gate.scan(&frame, &[]).0));
    }

    #[test]
    fn the_time_a_held_place_is_not_asked_does_not_count_against_it() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        let changing = behind_another_block(&mut gate, &boxes);
        let alone = |tick| {
            let mut frame = changing(tick);
            flatten(&mut frame, boxes[0]);
            frame
        };
        gate.broken = true;
        gate.scan(&alone(1), &[]);
        for tick in 2..30 {
            gate.scan(&changing(tick), &boxes);
        }

        let scores = gate.scan(&alone(30), &[]).0.scores;
        assert!(scores.is_some_and(|s| s.sexy >= 0.5), "{scores:?}");
    }

    #[test]
    fn a_reset_drops_what_was_carried_over() {
        let boxes = spots();
        let frame = page(&boxes);
        let mut gate = Budgeted::new();
        gate.scan(&frame, &boxes);

        gate.gate.reset();
        let (scan, calls) = gate.scan(&frame, &boxes);

        assert_eq!((calls, scan.pending), (6, 5));
    }

    #[test]
    fn a_held_place_the_budget_left_over_asks_for_another_scan() {
        let boxes = [spots()[0], spots()[5]];
        let mut frame = page(&boxes);
        for &b in &boxes {
            paint_warm(&mut frame, b, 0);
        }
        let mut gate = Budgeted::new();
        for _ in 0..4 {
            gate.scan(&frame, &boxes);
        }
        gate.gate.config.pass_budget = 1;
        let clean = page(&boxes);

        let (left_over, _) = gate.scan(&clean, &[]);
        let (cleared, calls) = gate.scan(&clean, &[]);

        assert_eq!((left_over.pending, left_over.unfinished), (0, true));
        assert_eq!((calls, cleared.unfinished), (1, false));
    }

    #[test]
    fn regions_waiting_for_a_pass_ask_for_another_scan() {
        let boxes = spots();
        let frame = page(&boxes);
        let mut gate = Budgeted::new();

        let first = gate.scan(&frame, &boxes).0;
        let second = gate.scan(&frame, &boxes).0;

        assert_eq!((first.unfinished, second.unfinished), (true, false));
    }

    #[test]
    fn a_failed_pass_that_leaves_nothing_pending_asks_for_another_scan() {
        let whole_only = |_: &RgbImage| None;
        let mut frame = noise(WIDTH, HEIGHT);
        let mut fake = Fake::new();
        fake.scan_with(&frame, 0, &whole_only);
        frame.get_pixel_mut(0, 0).0[0] ^= 1;
        fake.broken = true;

        let (scan, _) = fake.scan_with(&frame, 1, &whole_only);

        assert_eq!((scan.pending, scan.unfinished), (0, true));
    }

    #[test]
    fn regions_still_queued_ask_for_another_scan_when_none_is_pending() {
        let boxes = spots();
        let mut gate = Budgeted::new();
        gate.scan(&page(&boxes), &boxes);
        gate.gate.config.pass_budget = 1;
        let mut next = page(&boxes);
        for &b in &boxes {
            paint(&mut next, b, 50);
        }
        paint_explicit(&mut next, boxes[7]);

        let mut scan = gate.scan(&next, &[]).0;
        for _ in 0..10 {
            if scan.unfinished {
                scan = gate.scan(&next, &[]).0;
            }
        }

        assert!(blocked(scan), "{scan:?}");
    }

    // --- a borrowed framebuffer --------------------------------------------

    /// The same picture as BGRA with padded rows, the alpha and the padding filled with noise.
    fn lent(frame: &RgbImage, seed: u32) -> (Vec<u8>, usize) {
        let (width, height) = frame.dimensions();
        let stride = width as usize * 4 + 64;
        let mut noise = seed;
        let mut next = move || {
            noise = noise.wrapping_mul(1664525).wrapping_add(1013904223);
            (noise >> 24) as u8
        };
        let mut bytes: Vec<u8> = (0..stride * height as usize).map(|_| next()).collect();
        for (x, y, pixel) in frame.enumerate_pixels() {
            let at = y as usize * stride + x as usize * 4;
            let [r, g, b] = pixel.0;
            bytes[at..at + 3].copy_from_slice(&[b, g, r]);
        }
        // The last row of a lent buffer may end at its last pixel.
        bytes.truncate(stride * (height as usize - 1) + width as usize * 4);
        (bytes, stride)
    }

    fn borrowed<'a>(frame: &RgbImage, (bytes, stride): &'a (Vec<u8>, usize)) -> RawFrame<'a> {
        let (width, height) = frame.dimensions();
        RawFrame::new(bytes, width, height, *stride, PixelLayout::Bgra).expect("valid")
    }

    /// Pictures on a plain page, one over the whole frame's edge and two side by side.
    fn scene() -> RgbImage {
        let mut frame = RgbImage::from_pixel(1002, 601, Rgb([244, 245, 247]));
        for (x, y, w, h) in [(0, 0, 90, 70), (101, 163, 203, 149), (320, 163, 130, 149), (940, 560, 62, 41)] {
            imageops::replace(&mut frame, &noise(w, h), x, y);
        }
        frame
    }

    /// The scan and every tensor the classifier was given.
    fn seen<F: Frame>(gate: &mut Gate, frame: &F, at: Instant) -> (Scan, Vec<Vec<f32>>) {
        let mut tensors = Vec::new();
        let scan = gate.scan(
            frame,
            at,
            &PreprocessConfig::default(),
            &crate::regions::find,
            &|s| s.explicit >= 0.5,
            &|s| s.explicit >= 0.5,
            &mut |tile| {
                tensors.push(tile.to_tensor());
                Some(ClassifyResult {
                    safe_score: 0.9,
                    sexy_score: 0.0,
                    explicit_score: 0.1,
                    levels: [0.9, 0.0, 0.0, 0.1],
                })
            },
        );
        (scan, tensors)
    }

    #[test]
    fn a_borrowed_frame_is_read_as_the_converted_one_is() {
        let frame = scene();
        let bytes = lent(&frame, 7);
        let raw = borrowed(&frame, &bytes);
        let boxes = crate::regions::find(&frame).expect("analysable");
        let gate = Gate::new(GateConfig::default());

        assert!(boxes.len() >= 3, "{boxes:?}");
        assert_eq!(crate::regions::find(&raw), Some(boxes.clone()));
        for rect in boxes.into_iter().chain([Rect::new(0, 0, 1002, 601), Rect::new(500, 0, 400, 100)]) {
            assert_eq!(gate.key(&raw, rect), gate.key(&frame, rect), "{rect:?}");
            assert_eq!(is_flat(&raw, rect, 8), is_flat(&frame, rect, 8), "{rect:?}");
            assert_eq!(raw.crop(rect), frame.crop(rect), "{rect:?}");
        }
    }

    #[test]
    fn a_borrowed_frame_gives_the_model_the_same_input() {
        let frame = scene();
        let bytes = lent(&frame, 7);
        let at = Instant::now();

        let converted = seen(&mut Gate::new(GateConfig::default()), &frame, at);
        let lent = seen(&mut Gate::new(GateConfig::default()), &borrowed(&frame, &bytes), at);

        assert!(converted.1.len() > 1);
        assert_eq!(lent, converted);
    }

    #[test]
    fn alpha_and_padding_that_change_do_not_change_the_frame() {
        let frame = scene();
        let (first, second) = (lent(&frame, 7), lent(&frame, 8));
        let at = Instant::now();
        let mut gate = Gate::new(GateConfig::default());
        seen(&mut gate, &borrowed(&frame, &first), at);
        while seen(&mut gate, &borrowed(&frame, &first), at).0.unfinished {}

        let (scan, tensors) = seen(&mut gate, &borrowed(&frame, &second), at);

        assert_ne!(first.0, second.0);
        assert_eq!((tensors.len(), scan.scored), (0, 0));
    }
}
