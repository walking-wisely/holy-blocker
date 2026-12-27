//! The Core ML backend against the converted model.
//!
//! `data/models/` is gitignored, so without the artifact these report that they did not run.
//! Build it with `machine-learning/bench/export.py`, or point `HOLY_BLOCKER_COREML_PACKAGE` at
//! an `.mlpackage`. The comparisons with the tensor input are unit tests in `src/coreml.rs`.

#![cfg(all(feature = "coreml", target_os = "macos"))]

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::OnceLock;

use image_sandbox::preprocess::MEAN;
use image_sandbox::{
    ComputeUnit, ImageClassifier, ImageSandbox, ImageVerdict, PixelLayout, PreprocessConfig,
    SandboxConfig, Tile, preprocess_tiles,
};

fn compiled_model() -> Option<&'static Path> {
    static MODEL: OnceLock<Option<PathBuf>> = OnceLock::new();
    MODEL
        .get_or_init(|| {
            let package = std::env::var_os("HOLY_BLOCKER_COREML_PACKAGE").map_or_else(
                || {
                    Path::new(env!("CARGO_MANIFEST_DIR"))
                        .join("../../data/models/freepik-nsfw/model.mlpackage")
                },
                PathBuf::from,
            );
            if !package.is_dir() {
                eprintln!("NOT RUN: no Core ML package at {}", package.display());
                return None;
            }
            let out = std::env::temp_dir().join(format!("image-sandbox-coreml-{}", std::process::id()));
            std::fs::create_dir_all(&out).unwrap();
            let status = Command::new("xcrun")
                .args(["coremlcompiler", "compile"])
                .arg(&package)
                .arg(&out)
                .status()
                .expect("xcrun runs");
            assert!(status.success(), "coremlcompiler failed");
            let stem = package.file_stem().unwrap().to_string_lossy();
            Some(out.join(format!("{stem}.mlmodelc")))
        })
        .as_deref()
}

fn load(unit: ComputeUnit) -> Option<ImageClassifier> {
    let path = compiled_model()?;
    Some(ImageClassifier::load_on(path, 448, unit).expect("model loads"))
}

fn sandbox(threshold: f32) -> Option<ImageSandbox> {
    let config = SandboxConfig {
        explicit_threshold: threshold,
        sexy_threshold: threshold,
        preprocess: PreprocessConfig::default(),
    };
    Some(ImageSandbox::new(load(ComputeUnit::NeuralEngine)?, config))
}

/// Synthetic BGRA: a ramp in blue only, so reading it as RGBA gives a different picture.
fn frame(width: u32, height: u32) -> Vec<u8> {
    (0..height)
        .flat_map(|_| (0..width).flat_map(move |x| [(x * 255 / width) as u8, 40, 200, 255]))
        .collect()
}

#[test]
fn a_missing_model_is_an_error() {
    let missing = Path::new("/nonexistent/model.mlmodelc");

    let error = ImageClassifier::load_on(missing, 448, ComputeUnit::NeuralEngine)
        .err()
        .expect("must not load");

    assert!(error.to_string().contains("core ml"), "{error}");
}

#[test]
fn an_input_size_the_model_does_not_take_is_refused_at_load() {
    let Some(path) = compiled_model() else { return };

    assert!(ImageClassifier::load_on(path, 224, ComputeUnit::CpuOnly).is_err());
}

#[test]
fn the_neural_engine_and_the_cpu_agree() {
    let (Some(neural), Some(cpu)) = (load(ComputeUnit::NeuralEngine), load(ComputeUnit::CpuOnly))
    else {
        return;
    };
    let image = image::load_from_memory(include_bytes!("fixtures/square.png")).unwrap();
    let tile = preprocess_tiles(&image, &PreprocessConfig::default()).unwrap().remove(0);

    let a = neural.classify(&tile).unwrap();
    let b = cpu.classify(&tile).unwrap();

    assert!((a.sexy_score - b.sexy_score).abs() < 0.02, "{a:?} vs {b:?}");
    assert!((a.explicit_score - b.explicit_score).abs() < 0.02, "{a:?} vs {b:?}");
    assert!(a.explicit_score <= a.sexy_score);
}

/// The probabilities for the mean colour, a zero tensor after normalisation, read from the same
/// weights through Core ML from Swift. It catches a swapped output order or an input that never
/// reached the model.
#[test]
fn a_mean_colour_tile_scores_as_it_does_outside_this_crate() {
    let Some(classifier) = load(ComputeUnit::NeuralEngine) else { return };
    let mean = image::Rgb(MEAN.map(|value| (value * 255.0).round() as u8));

    let result = classifier
        .classify(&Tile::from_rgb(&image::RgbImage::from_pixel(448, 448, mean)))
        .unwrap();

    assert!((result.safe_score - 0.9858).abs() < 0.01, "{result:?}");
}

#[test]
fn channel_order_reaches_the_model() {
    let Some(sandbox) = sandbox(2.0) else { return };
    let pixels = frame(448, 448);

    let bgra = sandbox.check_raw(&pixels, 448, 448, 448 * 4, PixelLayout::Bgra);
    sandbox.reset_screen();
    let rgba = sandbox.check_raw(&pixels, 448, 448, 448 * 4, PixelLayout::Rgba);

    assert!(bgra.score.is_some());
    assert_ne!(bgra.score, rgba.score);
}

#[test]
fn a_threshold_of_zero_blocks() {
    let Some(sandbox) = sandbox(0.0) else { return };

    let scored = sandbox.check_raw(&frame(448, 448), 448, 448, 448 * 4, PixelLayout::Bgra);

    assert!(matches!(scored.verdict, ImageVerdict::Block { .. }), "{scored:?}");
}
