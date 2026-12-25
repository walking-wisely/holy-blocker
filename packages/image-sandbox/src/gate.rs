//! Keeps the classifier off screen regions it has already answered for.

use std::collections::{HashMap, HashSet, VecDeque};
use std::hash::{BuildHasher, Hasher, RandomState};
use std::time::{Duration, Instant};

use image::{DynamicImage, RgbImage, imageops};

use crate::classifier::ClassifyResult;
use crate::preprocess::{PreprocessConfig, admissible, preprocess_tiles};
use crate::regions::{Rect, admissible_parts, share_crops};

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct GateConfig {
    /// How often the whole frame is classified whatever else is skipped.
    pub whole_frame_interval: Duration,
    /// A region is flat when no block of it has a channel spanning more than this.
    pub flat_block_range: u8,
}

/// Block edge in frame pixels. Judging blocks rather than the region keeps a small picture on a
/// plain background from being averaged away.
const FLAT_BLOCK: u32 = 16;

impl Default for GateConfig {
    fn default() -> Self {
        Self {
            whole_frame_interval: Duration::from_secs(30),
            flat_block_range: 8,
        }
    }
}

/// Per-class maxima over every region that has a score.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Scores {
    pub sexy: f32,
    pub explicit: f32,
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
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
struct Key {
    width: u32,
    height: u32,
    pixels: u64,
}

/// Positive scores kept after their pixels leave the screen.
const REMEMBERED_POSITIVES: usize = 1024;

/// Holds scores in memory only, keyed by a hash of every source pixel of a region.
pub struct Gate {
    config: GateConfig,
    hasher: RandomState,
    geometry: Option<(u32, u32)>,
    cache: HashMap<Key, Scores>,
    /// Scores that would act, oldest first. Only the whole-frame pass may have seen one, so
    /// forgetting it would lift a block when the same pixels return.
    positives: VecDeque<(Key, Scores)>,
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
            found: None,
            last_whole: None,
            whole_positive: false,
        }
    }

    pub fn reset(&mut self) {
        self.geometry = None;
        self.cache.clear();
        self.positives.clear();
        self.found = None;
        self.last_whole = None;
        self.whole_positive = false;
    }

    /// `find` returning `None` classifies the whole frame. `positive` says whether a score
    /// would act, which keeps the whole-frame pass running until it comes back clean.
    pub fn scan(
        &mut self,
        frame: &RgbImage,
        now: Instant,
        preprocess: &PreprocessConfig,
        find: &dyn Fn(&RgbImage) -> Option<Vec<Rect>>,
        positive: &dyn Fn(Scores) -> bool,
        classify: &mut dyn FnMut(&[f32]) -> Option<ClassifyResult>,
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
        if due {
            self.cache.remove(&frame_key);
            self.positives.retain(|(key, _)| *key != frame_key);
        }
        let ran_whole = due || self.whole_positive || self.known(frame_key).is_some();
        if ran_whole
            && let Some(scores) =
                self.score(frame, whole, frame_key, preprocess, classify, &mut pass)
        {
            self.whole_positive = positive(scores);
            if due {
                self.last_whole = Some(now);
            }
        }

        let mut used = HashSet::from([frame_key]);
        for region in regions {
            if ran_whole && region == whole {
                continue;
            }
            let key = self.key(frame, region);
            used.insert(key);
            self.score(frame, region, key, preprocess, classify, &mut pass);
        }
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

    fn known(&self, key: Key) -> Option<Scores> {
        self.cache.get(&key).copied().or_else(|| {
            let remembered = self.positives.iter().find(|(k, _)| *k == key);
            remembered.map(|&(_, scores)| scores)
        })
    }

    fn key(&self, frame: &RgbImage, rect: Rect) -> Key {
        let mut hasher = self.hasher.build_hasher();
        let row = rect.width as usize * 3;
        let stride = frame.width() as usize * 3;
        for y in rect.y..rect.y + rect.height {
            let start = y as usize * stride + rect.x as usize * 3;
            hasher.write(&frame.as_raw()[start..start + row]);
        }
        Key {
            width: rect.width,
            height: rect.height,
            pixels: hasher.finish(),
        }
    }

    fn score(
        &mut self,
        frame: &RgbImage,
        rect: Rect,
        key: Key,
        preprocess: &PreprocessConfig,
        classify: &mut dyn FnMut(&[f32]) -> Option<ClassifyResult>,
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
        pass.scores = Some(pass.scores.map_or(scores, |max| max.max(scores)));
        Some(scores)
    }
}

impl Scores {
    fn max(self, other: Self) -> Self {
        Self {
            sexy: self.sexy.max(other.sexy),
            explicit: self.explicit.max(other.explicit),
        }
    }
}

/// Whether no block of the region spans more than `range` in any channel.
pub fn is_flat(frame: &RgbImage, rect: Rect, range: u8) -> bool {
    let stride = frame.width() as usize * 3;
    let pixels = frame.as_raw();
    let (right, bottom) = (rect.x + rect.width, rect.y + rect.height);
    (rect.y..bottom).step_by(FLAT_BLOCK as usize).all(|top| {
        (rect.x..right).step_by(FLAT_BLOCK as usize).all(|left| {
            let columns = left as usize * 3..right.min(left + FLAT_BLOCK) as usize * 3;
            let (mut low, mut high) = ([u8::MAX; 3], [u8::MIN; 3]);
            for y in top..bottom.min(top + FLAT_BLOCK) {
                let row = y as usize * stride;
                for pixel in pixels[row + columns.start..row + columns.end].chunks_exact(3) {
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
fn classify_crop(
    frame: &RgbImage,
    rect: Rect,
    preprocess: &PreprocessConfig,
    classify: &mut dyn FnMut(&[f32]) -> Option<ClassifyResult>,
) -> Option<Scores> {
    let crop = imageops::crop_imm(frame, rect.x, rect.y, rect.width, rect.height).to_image();
    let enlarging = PreprocessConfig {
        min_dimension: 1,
        ..*preprocess
    };
    let tiles = preprocess_tiles(&DynamicImage::ImageRgb8(crop), &enlarging).ok()?;
    let mut max = Scores {
        sexy: 0.0,
        explicit: 0.0,
    };
    for tile in &tiles {
        let result = classify(tile)?;
        max = max.max(Scores {
            sexy: result.sexy_score,
            explicit: result.explicit_score,
        });
    }
    Some(max)
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use image::Rgb;

    use super::*;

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
        broken: bool,
    }

    impl Fake {
        fn new() -> Self {
            Self {
                gate: Gate::new(GateConfig::default()),
                start: Instant::now(),
                calls: Cell::new(0),
                explicit: 0.1,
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
            let calls = &self.calls;
            let scan = self.gate.scan(
                frame,
                self.start + Duration::from_secs(secs),
                &PreprocessConfig::default(),
                find,
                &|s| s.explicit >= 0.5,
                &mut |_| {
                    calls.set(calls.get() + 1);
                    (!broken).then_some(ClassifyResult {
                        safe_score: 1.0 - explicit,
                        sexy_score: 0.0,
                        explicit_score: explicit,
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
}
