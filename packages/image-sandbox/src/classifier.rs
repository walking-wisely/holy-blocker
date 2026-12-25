//! Inference over the exported classifier.
//!
//! Core ML behind the `coreml` feature on macOS, otherwise ONNX Runtime behind `onnx`. With
//! neither the crate still compiles and the sandbox allows everything.
//!
//! ## The score contract
//!
//! - the graph output `logits` has shape `[batch, 4]`;
//! - the outputs are the levels `neutral`, `low`, `medium`, `high`, in that order (`label_names`
//!   in the `config.json` of Freepik/nsfw_image_detector);
//! - a score is the softmax probability of a level plus every level above it, the publisher's
//!   definition: `sexy` is `low` and up, `explicit` is `medium` and up.

/// Cumulative scores for one image. `explicit_score <= sexy_score`, and
/// `safe_score + sexy_score == 1`.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ClassifyResult {
    pub safe_score: f32,
    pub sexy_score: f32,
    pub explicit_score: f32,
    /// The neutral, low, medium and high probabilities the scores are summed from.
    pub levels: [f32; CLASS_COUNT],
}

/// Number of levels the model emits.
pub const CLASS_COUNT: usize = 4;

/// Where Core ML may run the model. The ONNX backend ignores it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ComputeUnit {
    NeuralEngine,
    Gpu,
    CpuOnly,
    All,
}

pub fn class_scores(logits: &[f32]) -> ClassifyResult {
    debug_assert_eq!(logits.len(), CLASS_COUNT);
    let max = logits.iter().copied().fold(f32::NEG_INFINITY, f32::max);
    let weights: Vec<f32> = logits.iter().map(|v| (v - max).exp()).collect();
    let total: f32 = weights.iter().sum();
    let [neutral, low, medium, high] = [weights[0], weights[1], weights[2], weights[3]];
    ClassifyResult {
        safe_score: neutral / total,
        sexy_score: (low + (medium + high)) / total,
        explicit_score: (medium + high) / total,
        levels: [neutral / total, low / total, medium / total, high / total],
    }
}

#[derive(Debug)]
pub enum ClassifierError {
    #[cfg(all(feature = "onnx", not(all(feature = "coreml", target_os = "macos"))))]
    Session(ort::Error),
    #[cfg(all(feature = "coreml", target_os = "macos"))]
    CoreMl(String),
    /// The graph did not produce the `[batch, 4]` output the contract requires.
    UnexpectedOutput(String),
    /// Built without an inference backend.
    Unavailable,
}

impl std::fmt::Display for ClassifierError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            #[cfg(all(feature = "onnx", not(all(feature = "coreml", target_os = "macos"))))]
            Self::Session(e) => write!(f, "onnx runtime: {e}"),
            #[cfg(all(feature = "coreml", target_os = "macos"))]
            Self::CoreMl(e) => write!(f, "core ml: {e}"),
            Self::UnexpectedOutput(what) => write!(f, "unexpected model output: {what}"),
            Self::Unavailable => {
                write!(f, "built without an inference backend, so no model can be loaded")
            }
        }
    }
}

impl std::error::Error for ClassifierError {}

#[cfg(all(feature = "onnx", not(all(feature = "coreml", target_os = "macos"))))]
mod backend {
    use super::*;
    use std::path::Path;
    use std::sync::Mutex;

    /// A loaded ONNX session.
    ///
    /// `ort::Session::run` takes `&mut self`, so the session sits behind a
    /// mutex. That serialises inference across connections, which is the right
    /// default for a single small model: ONNX Runtime already parallelises
    /// within a call, and letting every connection build its own session would
    /// multiply the memory by the connection count.
    pub struct ImageClassifier {
        session: Mutex<ort::session::Session>,
        input_size: u32,
    }

    impl ImageClassifier {
        pub fn load_on(
            model_path: &Path,
            input_size: u32,
            _unit: ComputeUnit,
        ) -> Result<Self, ClassifierError> {
            Self::load(model_path, input_size)
        }

        pub fn load(model_path: &Path, input_size: u32) -> Result<Self, ClassifierError> {
            let session = ort::session::Session::builder()
                .map_err(ClassifierError::Session)?
                .commit_from_file(model_path)
                .map_err(ClassifierError::Session)?;
            let classifier = Self { session: Mutex::new(session), input_size };
            // Inference errors fail open, so an unusable graph has to be refused here.
            classifier.classify(&vec![0.0; 3 * (input_size * input_size) as usize])?;
            Ok(classifier)
        }

        /// Run one NCHW tensor of `3 * input_size * input_size` floats.
        pub fn classify(&self, tensor: &[f32]) -> Result<ClassifyResult, ClassifierError> {
            let expected = 3 * (self.input_size * self.input_size) as usize;
            if tensor.len() != expected {
                return Err(ClassifierError::UnexpectedOutput(format!(
                    "input has {} floats, expected {expected}",
                    tensor.len()
                )));
            }

            let shape = [1i64, 3, self.input_size as i64, self.input_size as i64];
            let value = ort::value::Tensor::from_array((shape, tensor.to_vec()))
                .map_err(ClassifierError::Session)?;

            let mut session = self.session.lock().expect("classifier mutex poisoned");
            let outputs = session
                .run(ort::inputs!["image" => value])
                .map_err(ClassifierError::Session)?;

            let (_, logits) = outputs[0]
                .try_extract_tensor::<f32>()
                .map_err(ClassifierError::Session)?;
            if logits.len() != CLASS_COUNT {
                return Err(ClassifierError::UnexpectedOutput(format!(
                    "{} values, expected {CLASS_COUNT}",
                    logits.len()
                )));
            }
            Ok(class_scores(logits))
        }
    }
}

#[cfg(not(any(feature = "onnx", all(feature = "coreml", target_os = "macos"))))]
mod backend {
    use super::*;
    use std::path::Path;

    /// Stub for builds without an inference backend.
    pub struct ImageClassifier;

    impl ImageClassifier {
        pub fn load(_model_path: &Path, _input_size: u32) -> Result<Self, ClassifierError> {
            Err(ClassifierError::Unavailable)
        }

        pub fn load_on(
            _model_path: &Path,
            _input_size: u32,
            _unit: ComputeUnit,
        ) -> Result<Self, ClassifierError> {
            Err(ClassifierError::Unavailable)
        }

        pub fn classify(&self, _tensor: &[f32]) -> Result<ClassifyResult, ClassifierError> {
            Err(ClassifierError::Unavailable)
        }
    }
}

#[cfg(all(feature = "coreml", target_os = "macos"))]
#[path = "coreml.rs"]
mod backend;

pub use backend::ImageClassifier;

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: f32, b: f32) -> bool {
        (a - b).abs() < 1e-6
    }

    #[test]
    fn scores_are_the_level_and_every_level_above_it() {
        let result = class_scores(&[0.0; 4]);

        assert!(close(result.safe_score, 0.25));
        assert!(close(result.sexy_score, 0.75));
        assert!(close(result.explicit_score, 0.5));
    }

    #[test]
    fn low_alone_is_sexy_and_not_explicit() {
        let result = class_scores(&[0.0, 20.0, 0.0, 0.0]);

        assert!(result.sexy_score > 0.999);
        assert!(result.explicit_score < 0.001);
    }

    #[test]
    fn medium_and_high_are_each_explicit() {
        for logits in [[0.0, 0.0, 20.0, 0.0], [0.0, 0.0, 0.0, 20.0]] {
            let result = class_scores(&logits);

            assert!(result.explicit_score > 0.999, "{logits:?}");
            assert!(result.sexy_score > 0.999, "{logits:?}");
        }
    }

    #[test]
    fn neutral_scores_neither() {
        let result = class_scores(&[20.0, 0.0, 0.0, 0.0]);

        assert!(result.safe_score > 0.999);
        assert!(result.sexy_score < 0.001);
        assert!(result.explicit_score < 0.001);
    }

    #[test]
    fn explicit_never_exceeds_sexy() {
        for logits in [[0.0, -40.0, 2.0, 3.0], [-9.0, 0.1, 8.0, 8.0], [5.0, 1.0, 0.0, -1.0]] {
            let result = class_scores(&logits);

            assert!(result.explicit_score <= result.sexy_score, "{logits:?}");
            assert!((0.0..=1.0).contains(&result.sexy_score), "{logits:?}");
        }
    }

    #[test]
    fn large_logits_do_not_overflow_to_nan() {
        let result = class_scores(&[1000.0, 1000.5, 1001.0, 1001.5]);

        assert!(result.safe_score.is_finite());
        assert!(result.sexy_score.is_finite());
        assert!(result.explicit_score > result.safe_score);
    }

    #[cfg(not(any(feature = "onnx", all(feature = "coreml", target_os = "macos"))))]
    #[test]
    fn loading_without_the_feature_reports_unavailable_rather_than_pretending() {
        let result = ImageClassifier::load(std::path::Path::new("/nonexistent.onnx"), 448);

        assert!(matches!(result, Err(ClassifierError::Unavailable)));
    }
}
