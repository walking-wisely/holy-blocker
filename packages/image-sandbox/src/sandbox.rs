//! Decode -> preprocess -> classify -> verdict.
//!
//! The single entry point `mitm-proxy` calls at its Phase 4 hook.
//!
//! ## Fail open, everywhere
//!
//! Every failure path returns `Allow`: an undecodable buffer, an image below
//! the size floor, an extreme aspect ratio, a missing model, an inference
//! error. None of those are evidence that an image is explicit, and blocking on
//! them would turn a malformed GIF or a missing file into a broken page. The
//! cost is that a bug in this crate degrades to "no filtering" rather than
//! "filter everything", which is the right direction for something sitting in
//! the path of all browser traffic.

use std::sync::{Mutex, PoisonError};
use std::time::Instant;

use crate::classifier::{ClassifierError, ClassifyResult, ImageClassifier};
use crate::gate::{Gate, GateConfig, Scan};
use crate::preprocess::{PreprocessConfig, preprocess_tiles};
use crate::raw::{Frame, PixelLayout, RawFrame};
use crate::regions::{Rect, find};
use crate::tile::Tile;

/// What the proxy should do with an image response body.
///
/// `Warn` is content that reaches the `sexy` score without reaching `explicit` (`classifier.rs`).
#[derive(Debug, Clone, PartialEq)]
pub enum ImageVerdict {
    Allow,
    Warn { score: f32 },
    Block { score: f32 },
}

/// Collapse per-tile scores into one verdict score for a single class.
///
/// The maximum, not the mean: "any region explicit → block" is what a blocker
/// wants, and averaging dilutes a small explicit region into a large safe
/// background — the exact failure the tiled geometry was adopted to fix. This
/// reduction is applied independently per class (see `ImageSandbox::
/// check_image`): a tile that reads mostly `sexy` and a different tile that
/// reads mostly `explicit` are separate pieces of evidence and must not be
/// averaged into each other.
///
/// Empty input scores 0.0. `preprocess_tiles` always returns at least one
/// window, so that is unreachable today; it is defined rather than panicking
/// because this runs inside the proxy's request path.
pub fn reduce_tile_scores(scores: &[f32]) -> f32 {
    scores.iter().copied().fold(0.0f32, f32::max)
}

/// A verdict together with the score behind it.
///
/// The raw-frame path returns this rather than a bare [`ImageVerdict`] because
/// its caller is a long-running daemon that logs one line per state change, and
/// "allowed at 0.44 against the configured threshold" and "allowed at 0.01" are
/// different facts about how well the operating point fits what is on screen.
/// The network path has no such caller and keeps the plain verdict.
///
/// With two thresholds now in play, `score` is whichever class's score
/// produced the verdict: `explicit_score` for `Block`, `sexy_score` for
/// `Warn`, and the larger of the two for `Allow` — a model that ran and saw
/// nothing still reports how close it came, on either axis.
// Not `Copy`: `ImageVerdict` is not, and making it so would be a change to the
// network path's public type for this path's convenience.
#[derive(Debug, Clone, PartialEq)]
pub struct ScoredVerdict {
    pub verdict: ImageVerdict,
    /// `None` when no model ran at all — disabled sandbox, unreadable buffer,
    /// below the size floor, inference fault. Distinct from `Some(0.0)`, which
    /// is a real model output; reporting zero for "did not classify" would make
    /// a broken image path look like a confidently clean screen.
    pub score: Option<f32>,
}

impl ScoredVerdict {
    /// The fail-open result: allow, with no score, because nothing was scored.
    fn unscored_allow() -> Self {
        Self { verdict: ImageVerdict::Allow, score: None }
    }
}

/// There is no built-in default: a threshold belongs to a model **and** a
/// geometry, and reusing one across either change has already caused an error
/// in this project twice. The caller must supply both explicitly for its own
/// deployed checkpoint — see the deployment's own configuration, not a value
/// recorded here.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SandboxConfig {
    pub explicit_threshold: f32,
    /// Score at or above which the `sexy` class produces `Warn` rather than
    /// `Allow`. Same no-default rule as `explicit_threshold`, and the two are
    /// only meaningfully ordered relative to each other for a given model —
    /// nothing here enforces `sexy_threshold < explicit_threshold`, since a
    /// model's own calibration is what should decide that, not this crate.
    pub sexy_threshold: f32,
    pub preprocess: PreprocessConfig,
}

/// What the screen path has done, for a caller to log. Counts and the model's error, never
/// anything about what was on screen.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct ScreenStats {
    /// The crop behind the latest frame's block, in frame pixels.
    pub blocked_box: Option<Rect>,
    /// The neutral, low, medium and high probabilities of the crop behind the latest frame's
    /// warn or block.
    pub driving_levels: Option<[f32; 4]>,
    /// Frames gated since the sandbox was built, and the model passes made over them.
    pub scans: u64,
    pub passes: u64,
    /// The latest frame's passes, regions answered from the cache and regions still waiting.
    pub last_passes: u32,
    pub last_reused: u32,
    pub last_pending: u32,
    /// See `Scan::unfinished`.
    pub unfinished: bool,
    /// Model passes that returned an error, since the sandbox was built.
    pub failures: u64,
    pub last_failure: Option<String>,
}

pub struct ImageSandbox {
    classifier: Option<ImageClassifier>,
    config: SandboxConfig,
    /// Screen frames only: each network image is classified once already.
    gate: Mutex<Gate>,
    stats: Mutex<ScreenStats>,
}

impl ImageSandbox {
    /// A sandbox with no classifier. Allows everything.
    ///
    /// Not a placeholder to be removed: it is what runs when no model path is
    /// configured, and it keeps the proxy's behaviour identical to today's.
    /// Both thresholds are inert here — `check`/`check_raw` return `Allow`
    /// before either is ever read — so `0.0` is a placeholder, not a claim
    /// about a value.
    pub fn disabled() -> Self {
        Self {
            classifier: None,
            config: SandboxConfig {
                explicit_threshold: 0.0,
                sexy_threshold: 0.0,
                preprocess: PreprocessConfig::default(),
            },
            gate: Mutex::new(Gate::new(GateConfig::default())),
            stats: Mutex::default(),
        }
    }

    pub fn new(classifier: ImageClassifier, config: SandboxConfig) -> Self {
        Self {
            classifier: Some(classifier),
            config,
            gate: Mutex::new(Gate::new(GateConfig::default())),
            stats: Mutex::default(),
        }
    }

    pub fn with_gate_config(mut self, gate: GateConfig) -> Self {
        self.gate = Mutex::new(Gate::new(gate));
        self
    }

    /// Forget what was on screen, for a change of display.
    pub fn reset_screen(&self) {
        self.gate.lock().unwrap_or_else(PoisonError::into_inner).reset();
    }

    pub fn config(&self) -> &SandboxConfig {
        &self.config
    }

    /// Decode `bytes`, classify, and decide.
    pub fn check(&self, bytes: &[u8]) -> ImageVerdict {
        if self.classifier.is_none() {
            return ImageVerdict::Allow;
        }

        let image = match image::load_from_memory(bytes) {
            Ok(image) => image,
            Err(error) => {
                // Truncated, unsupported, or not an image at all. Common enough
                // on real traffic that this is debug, not warn.
                tracing::debug!("image decode failed, allowing: {error}");
                return ImageVerdict::Allow;
            }
        };

        self.check_image(&image).verdict
    }

    /// Classify a raw framebuffer the caller already holds — the screen path.
    ///
    /// Same geometry, same thresholds and the same fail-open contract as
    /// [`Self::check`]; only the decode step differs, because a captured frame
    /// was never encoded. Rows of `pixels` start `stride` bytes apart, which is read in place —
    /// see [`RawFrame`].
    ///
    /// **The configured thresholds' provenance does not extend here.** Whatever
    /// values the caller supplies are calibrated against a corpus of *images*
    /// under tile-max. A screen frame is a different distribution — a small
    /// content region inside application chrome, at a display aspect ratio —
    /// and re-deriving an operating point for it is an open question. Tile-max
    /// is still the right geometry for that shape, which is why this path
    /// reuses it rather than the centre crop.
    /// Returns the score alongside the verdict — see [`ScoredVerdict`].
    ///
    /// Regions answered for on an earlier frame are not classified again — see [`Gate`].
    pub fn check_raw(
        &self,
        pixels: &[u8],
        width: u32,
        height: u32,
        stride: usize,
        layout: PixelLayout,
    ) -> ScoredVerdict {
        let Some(classifier) = &self.classifier else {
            return ScoredVerdict::unscored_allow();
        };

        let frame = match RawFrame::new(pixels, width, height, stride, layout) {
            Ok(frame) => frame,
            Err(error) => {
                // A zero-dimension frame is the ordinary pre-first-frame state,
                // not a malfunction, so this stays at debug like a decode
                // failure rather than warning on every tick before capture
                // starts.
                tracing::debug!("raw frame not classified, allowing: {error}");
                return ScoredVerdict::unscored_allow();
            }
        };

        self.scan_screen(&frame, &mut |tile| classifier.classify(tile))
    }

    pub fn screen_stats(&self) -> ScreenStats {
        self.stats.lock().unwrap_or_else(PoisonError::into_inner).clone()
    }

    fn scan_screen<F: Frame>(
        &self,
        frame: &F,
        classify: &mut dyn FnMut(&Tile) -> Result<ClassifyResult, ClassifierError>,
    ) -> ScoredVerdict {
        let mut passes = 0;
        let scan = self.gate.lock().unwrap_or_else(PoisonError::into_inner).scan(
            frame,
            Instant::now(),
            &self.config.preprocess,
            &find,
            &|scores| {
                scores.explicit >= self.config.explicit_threshold
                    || scores.sexy >= self.config.sexy_threshold
            },
            &|scores| scores.explicit >= self.config.explicit_threshold,
            &mut |tile| {
                passes += 1;
                classify(tile)
                    .inspect_err(|error| {
                        tracing::warn!("image classification failed, allowing: {error}");
                        let mut stats = self.stats.lock().unwrap_or_else(PoisonError::into_inner);
                        stats.failures += 1;
                        stats.last_failure = Some(error.to_string());
                    })
                    .ok()
            },
        );
        {
            let mut stats = self.stats.lock().unwrap_or_else(PoisonError::into_inner);
            stats.scans += 1;
            stats.passes += u64::from(passes);
            stats.last_passes = passes;
            stats.last_reused = u32::try_from(scan.reused).unwrap_or(u32::MAX);
            stats.last_pending = u32::try_from(scan.pending).unwrap_or(u32::MAX);
            stats.unfinished = scan.unfinished;
        }
        tracing::debug!(
            scored = scan.scored,
            reused = scan.reused,
            flat = scan.flat,
            pending = scan.pending,
            "screen scan"
        );
        let scored = self.screen_verdict(scan);
        let driving_levels = scan.scores.and_then(|scores| match scored.verdict {
            ImageVerdict::Block { .. } => Some(scores.explicit_levels),
            ImageVerdict::Warn { .. } => Some(scores.sexy_levels),
            ImageVerdict::Allow => None,
        });
        let blocked_box = scan
            .explicit_rect
            .filter(|_| matches!(scored.verdict, ImageVerdict::Block { .. }));
        {
            let mut stats = self.stats.lock().unwrap_or_else(PoisonError::into_inner);
            stats.driving_levels = driving_levels;
            stats.blocked_box = blocked_box;
        }
        scored
    }

    /// A region that failed leaves a block or warn from another standing, but no clean score.
    fn screen_verdict(&self, scan: Scan) -> ScoredVerdict {
        let Some(scores) = scan.scores else {
            return ScoredVerdict::unscored_allow();
        };
        match self.decide(scores.sexy, scores.explicit) {
            ScoredVerdict { verdict: ImageVerdict::Allow, .. } if !scan.complete => {
                ScoredVerdict::unscored_allow()
            }
            scored => scored,
        }
    }

    /// The shared half: tile, score every tile, reduce per class, threshold.
    fn check_image(&self, image: &image::DynamicImage) -> ScoredVerdict {
        let Some(classifier) = &self.classifier else {
            return ScoredVerdict::unscored_allow();
        };

        let tiles = match preprocess_tiles(image, &self.config.preprocess) {
            Ok(tiles) => tiles,
            Err(reason) => {
                tracing::debug!("image not classified, allowing: {reason}");
                return ScoredVerdict::unscored_allow();
            }
        };

        let mut sexy_scores = Vec::with_capacity(tiles.len());
        let mut explicit_scores = Vec::with_capacity(tiles.len());
        for tile in &tiles {
            match classifier.classify(tile) {
                Ok(ClassifyResult { sexy_score, explicit_score, .. }) => {
                    sexy_scores.push(sexy_score);
                    explicit_scores.push(explicit_score);
                }
                Err(error) => {
                    // An inference failure is a fault in us, not evidence about
                    // the image. Warn, because unlike a decode failure it should
                    // not happen on healthy traffic.
                    //
                    // Abandon the whole image rather than reducing over the
                    // tiles that did succeed: a max over a subset is a score for
                    // a different image, and it would silently under-block
                    // exactly when something is already wrong.
                    tracing::warn!("image classification failed, allowing: {error}");
                    return ScoredVerdict::unscored_allow();
                }
            }
        }

        let explicit_score = reduce_tile_scores(&explicit_scores);
        let sexy_score = reduce_tile_scores(&sexy_scores);

        self.decide(sexy_score, explicit_score)
    }

    fn decide(&self, sexy_score: f32, explicit_score: f32) -> ScoredVerdict {
        // `explicit` is checked first: the highest-`sexy` tile need not be the
        // highest-`explicit` tile once each class is reduced independently, so
        // an image can clear both bars at once, and block must win whenever it
        // applies — warning on content that already clears the block bar would
        // under-react to it.
        if explicit_score >= self.config.explicit_threshold {
            ScoredVerdict {
                verdict: ImageVerdict::Block { score: explicit_score },
                score: Some(explicit_score),
            }
        } else if sexy_score >= self.config.sexy_threshold {
            ScoredVerdict {
                verdict: ImageVerdict::Warn { score: sexy_score },
                score: Some(sexy_score),
            }
        } else {
            ScoredVerdict {
                verdict: ImageVerdict::Allow,
                score: Some(explicit_score.max(sexy_score)),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::gate::Scores;

    fn config(sexy_threshold: f32, explicit_threshold: f32) -> SandboxConfig {
        SandboxConfig { explicit_threshold, sexy_threshold, preprocess: PreprocessConfig::default() }
    }

    #[test]
    fn a_sandbox_without_a_model_allows_everything() {
        let sandbox = ImageSandbox::disabled();

        assert_eq!(sandbox.check(&[0xFF, 0xD8, 0xFF]), ImageVerdict::Allow);
        assert_eq!(sandbox.check(&[]), ImageVerdict::Allow);
    }

    #[test]
    fn undecodable_bytes_are_allowed_not_blocked() {
        let sandbox = ImageSandbox::disabled();

        assert_eq!(sandbox.check(b"<html>not an image</html>"), ImageVerdict::Allow);
    }

    // --- the raw framebuffer path -----------------------------------------

    #[test]
    fn a_sandbox_without_a_model_allows_raw_frames_too() {
        // The screen path must inherit the same disabled-is-allow behaviour as
        // the network path, or a daemon built without a model would block
        // everything on screen instead of nothing.
        let sandbox = ImageSandbox::disabled();
        let one_pixel = [0u8; 4];

        let scored = sandbox.check_raw(&one_pixel, 1, 1, 4, PixelLayout::Bgra);

        assert_eq!(scored.verdict, ImageVerdict::Allow);
        // No score, not 0.0: nothing was classified, and a zero would read as a
        // confident "definitely clean" in the daemon's log line.
        assert_eq!(scored.score, None);
    }

    #[test]
    fn an_empty_raw_frame_is_allowed_rather_than_reaching_the_model() {
        // `CapturedFrame.empty()` on the macOS side. This is the state on every
        // tick before the first frame arrives, so it must be quiet and safe.
        let sandbox = ImageSandbox::disabled();

        assert_eq!(
            sandbox.check_raw(&[], 0, 0, 0, PixelLayout::Bgra),
            ScoredVerdict { verdict: ImageVerdict::Allow, score: None }
        );
    }

    #[test]
    fn a_raw_frame_whose_buffer_is_too_short_is_allowed() {
        // Geometry disagreeing with the buffer is a fault in us, not evidence
        // about what is on screen — fail open like every other path here.
        let sandbox = ImageSandbox::disabled();

        assert_eq!(
            sandbox.check_raw(&[0u8; 8], 640, 480, 2560, PixelLayout::Bgra),
            ScoredVerdict { verdict: ImageVerdict::Allow, score: None }
        );
    }

    #[test]
    fn a_disabled_sandbox_never_reads_its_placeholder_thresholds() {
        // `disabled()` carries inert 0.0s — every check path returns before the
        // classifier or either threshold is consulted, so this is a regression
        // guard on that ordering, not a claim about the values.
        let sandbox = ImageSandbox::disabled();
        assert_eq!(sandbox.check(&[]), ImageVerdict::Allow);
    }

    fn textured() -> image::RgbImage {
        image::RgbImage::from_fn(200, 200, |x, y| {
            image::Rgb([(x * 7 + y * 13) as u8, (x * 3) as u8, (y * 5) as u8])
        })
    }

    #[test]
    fn a_failed_inference_on_the_screen_is_counted_and_kept() {
        let sandbox = ImageSandbox { config: config(0.3, 0.5), ..ImageSandbox::disabled() };

        let scored = sandbox.scan_screen(&textured(), &mut |_| Err(ClassifierError::Unavailable));

        assert_eq!(scored, ScoredVerdict::unscored_allow());
        let stats = sandbox.screen_stats();
        assert!(stats.failures > 0);
        assert!(stats.unfinished);
        assert_eq!(stats.last_failure, Some(ClassifierError::Unavailable.to_string()));
    }

    #[test]
    fn a_screen_scan_counts_the_passes_it_made_and_what_it_reused() {
        let sandbox = ImageSandbox { config: config(0.3, 0.5), ..ImageSandbox::disabled() };
        let calls = std::cell::Cell::new(0);
        let mut clean = |_: &Tile| {
            calls.set(calls.get() + 1);
            Ok(ClassifyResult { safe_score: 1.0, sexy_score: 0.0, explicit_score: 0.0, levels: [0.0; 4] })
        };

        sandbox.scan_screen(&textured(), &mut clean);
        let first = sandbox.screen_stats();
        sandbox.scan_screen(&textured(), &mut clean);
        let second = sandbox.screen_stats();

        assert!(calls.get() > 0);
        assert_eq!((first.scans, first.passes, u64::from(first.last_passes)), (1, calls.get(), calls.get()));
        assert_eq!((second.scans, second.passes, second.last_passes), (2, calls.get(), 0));
        assert!(second.last_reused > 0);
        assert_eq!((second.last_pending, second.failures), (0, 0));
        assert!(!second.unfinished);
    }

    #[test]
    fn the_levels_behind_a_warn_or_a_block_are_kept() {
        let levels = [0.05, 0.05, 0.3, 0.6];
        let answer = |sexy_score, explicit_score| {
            move |_: &Tile| {
                Ok(ClassifyResult { safe_score: 0.0, sexy_score, explicit_score, levels })
            }
        };
        let kept = |sexy, explicit| {
            let sandbox = ImageSandbox { config: config(0.3, 0.5), ..ImageSandbox::disabled() };
            sandbox.scan_screen(&textured(), &mut answer(sexy, explicit));
            sandbox.screen_stats().driving_levels
        };

        let place = |explicit| {
            let sandbox = ImageSandbox { config: config(0.3, 0.5), ..ImageSandbox::disabled() };
            sandbox.scan_screen(&textured(), &mut answer(explicit, explicit));
            sandbox.screen_stats().blocked_box
        };
        assert_eq!(place(0.9), Some(Rect::new(0, 0, 200, 200)));
        assert_eq!(place(0.4), None);
        assert_eq!(kept(0.95, 0.9), Some(levels));
        assert_eq!(kept(0.4, 0.1), Some(levels));
        assert_eq!(kept(0.1, 0.1), None);
    }

    #[test]
    fn a_screen_scan_with_a_failed_region_reports_no_clean_score() {
        let sandbox = ImageSandbox {
            config: config(0.3, 0.5),
            ..ImageSandbox::disabled()
        };
        let scan = |explicit| Scan {
            scores: Some(Scores { explicit, ..Scores::default() }),
            complete: false,
            scored: 1,
            reused: 0,
            flat: 0,
            pending: 0,
            unfinished: false,
            explicit_rect: None,
        };

        assert_eq!(sandbox.screen_verdict(scan(0.1)), ScoredVerdict::unscored_allow());
        assert_eq!(sandbox.screen_verdict(scan(0.9)).verdict, ImageVerdict::Block { score: 0.9 });
    }

    #[test]
    fn both_thresholds_are_configurable_by_the_caller() {
        let cfg = config(0.3, 0.44);

        assert_eq!(cfg.explicit_threshold, 0.44);
        assert_eq!(cfg.sexy_threshold, 0.3);
    }

    // --- reducing tile scores ---------------------------------------------

    #[test]
    fn the_reduction_is_the_maximum_over_tiles() {
        // "Any region explicit -> block" is the semantics the geometry was
        // adopted under.
        assert_eq!(reduce_tile_scores(&[0.01, 0.92, 0.03]), 0.92);
    }

    #[test]
    fn a_mean_reduction_would_dilute_a_single_explicit_tile() {
        // The failure tiling exists to fix, stated as a test: one explicit tile
        // in a wide safe banner. The mean is 0.24 and would clear no sensible
        // threshold; the max is 0.95 and blocks. 0.5 stands in for "a sensible
        // threshold" here — the point is the mean/max gap, not a specific cut.
        let scores = [0.02, 0.01, 0.95, 0.03, 0.01];
        let mean = scores.iter().sum::<f32>() / scores.len() as f32;
        let plausible_threshold = 0.5;

        assert!(mean < plausible_threshold);
        assert!(reduce_tile_scores(&scores) >= plausible_threshold);
    }

    #[test]
    fn a_single_tile_reduces_to_itself() {
        // Near-square images take this path, and it must not perturb the score
        // — the measured plain-image AUC of 0.9806 assumes exactly this.
        assert_eq!(reduce_tile_scores(&[0.37]), 0.37);
    }

    #[test]
    fn no_tiles_scores_zero_rather_than_panicking() {
        // Unreachable via preprocess_tiles, which always yields at least one
        // window — but the reduction must not be the thing that panics inside
        // the proxy's request path if that ever stops being true.
        assert_eq!(reduce_tile_scores(&[]), 0.0);
    }
}
