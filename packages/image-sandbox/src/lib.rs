//! On-device image classification.
//!
//! Turns an image response or a screen frame into an allow, warn or block verdict.
//!
//! An image is **tiled**, not centre-cropped: the shorter side goes to the model input and
//! overlapping windows slide along the longer one, each scored independently, and the **maximum**
//! is the verdict score. See `docs/components/machine-learning/experiments/input-handling.md`.
//!
//! Perceptual hashing and the SQLite blocklist are not built: no hash database exists or can be
//! populated in-repo.

pub mod classifier;
pub mod gate;
pub mod preprocess;
pub mod raw;
pub mod regions;
pub mod sandbox;
pub mod tile;

pub use classifier::{
    ClassifierError, ClassifyResult, ComputeUnit, ImageClassifier, class_scores,
};
pub use gate::{Gate, GateConfig, PASS_BUDGET, Scan, Scores};
pub use preprocess::{
    PreprocessConfig, PreprocessError, preprocess_tiles, tile_starts,
};
pub use raw::{Frame, PixelLayout, RawFrame, RawFrameError};
pub use regions::Rect;
pub use sandbox::{ImageSandbox, ImageVerdict, SandboxConfig, ScoredVerdict, ScreenStats, reduce_tile_scores};
pub use tile::Tile;
