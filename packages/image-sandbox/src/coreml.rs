use std::path::Path;
use std::ptr::NonNull;
use std::sync::{Mutex, PoisonError};

use objc2::AllocAnyThread;
use objc2::rc::{Retained, autoreleasepool};
use objc2::runtime::{AnyObject, ProtocolObject};
use objc2_core_foundation::CFRetained;
use objc2_core_ml::{
    MLComputeUnits, MLDictionaryFeatureProvider, MLFeatureProvider, MLFeatureValue, MLModel,
    MLModelConfiguration, MLMultiArray,
};
use objc2_core_video::{
    CVPixelBuffer, CVPixelBufferCreate, CVPixelBufferGetBaseAddress, CVPixelBufferGetBytesPerRow,
    CVPixelBufferLockBaseAddress, CVPixelBufferLockFlags, CVPixelBufferUnlockBaseAddress,
    kCVPixelFormatType_32BGRA, kCVReturnSuccess,
};
use objc2_foundation::{NSDictionary, NSError, NSInteger, NSString, NSURL};

use super::{CLASS_COUNT, ClassifierError, ClassifyResult, ComputeUnit, class_scores};
use crate::tile::{TILE_BYTES_PER_PIXEL, Tile};

/// Feature names given to the model by `machine-learning/bench/nsfwbench/export.py`.
const INPUT: &str = "image";
const OUTPUT: &str = "logits";

struct Model(Retained<MLModel>);

// SAFETY: the model is only reached through the mutex, one thread at a time.
unsafe impl Send for Model {}

/// A loaded Core ML model.
pub struct ImageClassifier {
    model: Mutex<Model>,
    input_size: u32,
}

impl ImageClassifier {
    /// Loads a compiled `.mlmodelc` for the Neural Engine.
    pub fn load(model_path: &Path, input_size: u32) -> Result<Self, ClassifierError> {
        Self::load_on(model_path, input_size, ComputeUnit::NeuralEngine)
    }

    pub fn load_on(
        model_path: &Path,
        input_size: u32,
        unit: ComputeUnit,
    ) -> Result<Self, ClassifierError> {
        let classifier = autoreleasepool(|_| {
            let model = load_model(model_path, unit)?;
            require_image_input(&model, input_size)?;
            Ok::<_, ClassifierError>(Self {
                model: Mutex::new(Model(model)),
                input_size,
            })
        })?;
        // Inference errors fail open, so an unusable model has to be refused here.
        let blank = image::RgbImage::new(input_size, input_size);
        classifier.classify(&Tile::from_rgb(&blank))?;
        Ok(classifier)
    }

    pub fn classify(&self, tile: &Tile) -> Result<ClassifyResult, ClassifierError> {
        if tile.size() != self.input_size {
            return Err(ClassifierError::UnexpectedOutput(format!(
                "input is {} px, expected {}",
                tile.size(),
                self.input_size
            )));
        }
        let model = self.model.lock().unwrap_or_else(PoisonError::into_inner);
        autoreleasepool(|_| predict(&model.0, tile))
    }
}

fn describe(error: Retained<NSError>) -> ClassifierError {
    ClassifierError::CoreMl(error.localizedDescription().to_string())
}

fn load_model(path: &Path, unit: ComputeUnit) -> Result<Retained<MLModel>, ClassifierError> {
    let path = path
        .to_str()
        .ok_or_else(|| ClassifierError::CoreMl("model path is not UTF-8".into()))?;
    let url = NSURL::fileURLWithPath(&NSString::from_str(path));
    // SAFETY: plain Core ML object construction with valid arguments.
    unsafe {
        let configuration = MLModelConfiguration::new();
        configuration.setComputeUnits(match unit {
            ComputeUnit::NeuralEngine => MLComputeUnits::CPUAndNeuralEngine,
            ComputeUnit::Gpu => MLComputeUnits::CPUAndGPU,
            ComputeUnit::CpuOnly => MLComputeUnits::CPUOnly,
            ComputeUnit::All => MLComputeUnits::All,
        });
        MLModel::modelWithContentsOfURL_configuration_error(&url, &configuration)
    }
    .map_err(describe)
}

/// A model that takes a tensor expects its caller to have normalised the pixels.
fn require_image_input(model: &MLModel, size: u32) -> Result<(), ClassifierError> {
    // SAFETY: reading the description of a loaded model.
    let takes = unsafe {
        model
            .modelDescription()
            .inputDescriptionsByName()
            .objectForKey(&NSString::from_str(INPUT))
            .and_then(|input| input.imageConstraint())
            .map(|image| (image.pixelsWide(), image.pixelsHigh(), image.pixelFormatType()))
    };
    let side = size as NSInteger;
    if takes == Some((side, side, kCVPixelFormatType_32BGRA)) {
        Ok(())
    } else {
        Err(ClassifierError::CoreMl(format!(
            "input `{INPUT}` is not a {size}x{size} colour image; export the model again with \
             machine-learning/bench/export.py"
        )))
    }
}

/// Copy packed rows of `row` bytes into rows that start `stride` bytes apart.
fn copy_rows(source: &[u8], row: usize, destination: &mut [u8], stride: usize) {
    for (from, to) in source.chunks_exact(row).zip(destination.chunks_mut(stride)) {
        to[..row].copy_from_slice(from);
    }
}

/// Run `access` on the buffer's bytes and row stride, with the base address locked.
fn locked<T>(
    buffer: &CVPixelBuffer,
    height: usize,
    access: impl FnOnce(&mut [u8], usize) -> T,
) -> Result<T, ClassifierError> {
    let flags = CVPixelBufferLockFlags(0);
    // SAFETY: a live pixel buffer, unlocked below with the same flags.
    let status = unsafe { CVPixelBufferLockBaseAddress(buffer, flags) };
    if status != kCVReturnSuccess {
        return Err(ClassifierError::CoreMl(format!("pixel buffer lock: {status}")));
    }
    let base = CVPixelBufferGetBaseAddress(buffer).cast::<u8>();
    let stride = CVPixelBufferGetBytesPerRow(buffer);
    let result = (!base.is_null()).then(|| {
        // SAFETY: a locked, non-planar buffer holds `height` rows of `stride` bytes.
        let bytes = unsafe { std::slice::from_raw_parts_mut(base, stride * height) };
        access(bytes, stride)
    });
    // SAFETY: locked above.
    unsafe { CVPixelBufferUnlockBaseAddress(buffer, flags) };
    result.ok_or_else(|| ClassifierError::CoreMl("pixel buffer has no base address".into()))
}

fn pixel_buffer(tile: &Tile) -> Result<CFRetained<CVPixelBuffer>, ClassifierError> {
    let size = tile.size() as usize;
    let mut out = std::ptr::null_mut();
    // SAFETY: no attributes to be of the wrong type, and `out` outlives the call.
    let status = unsafe {
        CVPixelBufferCreate(None, size, size, kCVPixelFormatType_32BGRA, None, NonNull::from(&mut out))
    };
    let buffer = NonNull::new(out)
        .filter(|_| status == kCVReturnSuccess)
        // SAFETY: a successful create returns an owned reference.
        .map(|buffer| unsafe { CFRetained::from_raw(buffer) })
        .ok_or_else(|| ClassifierError::CoreMl(format!("pixel buffer create: {status}")))?;
    let row = size * TILE_BYTES_PER_PIXEL;
    locked(&buffer, size, |bytes, stride| copy_rows(tile.bgra(), row, bytes, stride))?;
    Ok(buffer)
}

fn run(
    model: &MLModel,
    value: &MLFeatureValue,
    output: &str,
) -> Result<Retained<MLMultiArray>, ClassifierError> {
    // SAFETY: the dictionary holds one feature value, as the provider expects.
    unsafe {
        let value: &AnyObject = value;
        let features = NSDictionary::from_slices(&[&*NSString::from_str(INPUT)], &[value]);
        let provider = MLDictionaryFeatureProvider::initWithDictionary_error(
            MLDictionaryFeatureProvider::alloc(),
            &features,
        )
        .map_err(describe)?;
        model
            .predictionFromFeatures_error(ProtocolObject::from_ref(&*provider))
            .map_err(describe)?
            .featureValueForName(&NSString::from_str(output))
            .and_then(|value| value.multiArrayValue())
            .ok_or_else(|| {
                ClassifierError::UnexpectedOutput(format!("no multi-array output `{output}`"))
            })
    }
}

fn floats(array: &MLMultiArray) -> Vec<f32> {
    // SAFETY: reading elements by linear index, within the array's count.
    unsafe {
        (0..array.count())
            .map(|i| array.objectAtIndexedSubscript(i).floatValue())
            .collect()
    }
}

fn logits(array: &MLMultiArray) -> Result<[f32; CLASS_COUNT], ClassifierError> {
    floats(array).try_into().map_err(|values: Vec<f32>| {
        ClassifierError::UnexpectedOutput(format!(
            "{} values, expected {CLASS_COUNT}",
            values.len()
        ))
    })
}

fn predict(model: &MLModel, tile: &Tile) -> Result<ClassifyResult, ClassifierError> {
    let buffer = pixel_buffer(tile)?;
    // SAFETY: wrapping a live pixel buffer.
    let value = unsafe { MLFeatureValue::featureValueWithPixelBuffer(&buffer) };
    let output = run(model, &value, OUTPUT)?;
    Ok(class_scores(&logits(&output)?))
}

#[cfg(test)]
mod tests {
    use std::ffi::c_void;
    use std::path::PathBuf;
    use std::process::Command;
    use std::sync::OnceLock;

    use block2::RcBlock;
    use image::{Rgb, RgbImage};
    use objc2_core_ml::MLMultiArrayDataType;
    use objc2_foundation::{NSArray, NSNumber};

    use super::*;
    use crate::raw::{Frame, PixelLayout, RawFrame};
    use crate::regions::Rect;

    const SIZE: u32 = 448;

    /// Under half of what one step of an 8-bit value is after normalisation, 1 / (255 * STD).
    const HALF_A_LEVEL: f32 = 0.007;

    fn package(variable: &str, default: Option<&str>) -> Option<PathBuf> {
        let package = std::env::var_os(variable)
            .map(PathBuf::from)
            .or_else(|| default.map(|path| Path::new(env!("CARGO_MANIFEST_DIR")).join(path)));
        if !package.as_ref().is_some_and(|path| path.is_dir()) {
            eprintln!("NOT RUN: {variable} names no Core ML package");
            return None;
        }
        package
    }

    fn pixel_package() -> Option<PathBuf> {
        let default = "../../data/models/freepik-nsfw/model.mlpackage";
        package("HOLY_BLOCKER_COREML_PACKAGE", Some(default))
    }

    fn compile(package: &Path) -> PathBuf {
        static LOCK: Mutex<()> = Mutex::new(());
        let _one_at_a_time = LOCK.lock().unwrap_or_else(PoisonError::into_inner);
        let stem = package.file_stem().unwrap().to_string_lossy().into_owned();
        let out = std::env::temp_dir().join(format!(
            "image-sandbox-coreml-unit-{}-{}",
            std::process::id(),
            package.as_os_str().len()
        ));
        let compiled = out.join(format!("{stem}.mlmodelc"));
        if !compiled.is_dir() {
            std::fs::create_dir_all(&out).unwrap();
            let status = Command::new("xcrun")
                .args(["coremlcompiler", "compile"])
                .arg(package)
                .arg(&out)
                .status()
                .expect("xcrun runs");
            assert!(status.success(), "coremlcompiler failed");
        }
        compiled
    }

    /// The exported model, which takes pixels.
    fn pixel_model() -> Option<&'static Path> {
        static MODEL: OnceLock<Option<PathBuf>> = OnceLock::new();
        MODEL
            .get_or_init(|| Some(compile(&pixel_package()?)))
            .as_deref()
    }

    /// The export from before the model took pixels: the same weights behind a tensor input.
    fn tensor_model() -> Option<&'static Path> {
        static MODEL: OnceLock<Option<PathBuf>> = OnceLock::new();
        MODEL
            .get_or_init(|| {
                Some(compile(&package("HOLY_BLOCKER_COREML_TENSOR_PACKAGE", None)?))
            })
            .as_deref()
    }

    /// The preamble of the exported model on its own, written beside it.
    fn probe_model() -> Option<PathBuf> {
        beside_pixel_package("input_probe.mlpackage")
    }

    fn beside_pixel_package(name: &str) -> Option<PathBuf> {
        let package = pixel_package()?.with_file_name(name);
        assert!(package.is_dir(), "no {}", package.display());
        Some(compile(&package))
    }

    fn tensor_value(tensor: &[f32]) -> Retained<MLFeatureValue> {
        let side = SIZE as usize;
        let shape = NSArray::from_retained_slice(&[1, 3, side, side].map(NSNumber::new_usize));
        // SAFETY: a four-dimensional shape of positive extents.
        let array = unsafe {
            MLMultiArray::initWithShape_dataType_error(
                MLMultiArray::alloc(),
                &shape,
                MLMultiArrayDataType::Float32,
            )
        }
        .unwrap();
        let handler = RcBlock::new(
            |pointer: NonNull<c_void>, length: NSInteger, strides: NonNull<NSArray<NSNumber>>| {
                // SAFETY: Core ML passes the array's own strides for the duration of the call.
                let strides = unsafe { strides.as_ref() };
                assert_eq!(strides.objectAtIndex(3).as_usize(), 1);
                assert_eq!(strides.objectAtIndex(2).as_usize(), side);
                assert_eq!(length as usize, size_of_val(tensor));
                // SAFETY: the buffer holds `length` bytes and does not overlap `tensor`.
                unsafe {
                    std::ptr::copy_nonoverlapping(
                        tensor.as_ptr(),
                        pointer.as_ptr().cast(),
                        tensor.len(),
                    );
                }
            },
        );
        // SAFETY: the handler runs before the call returns, while `tensor` is borrowed.
        unsafe { array.getMutableBytesWithHandler(&handler) };
        // SAFETY: wrapping a live array.
        unsafe { MLFeatureValue::featureValueWithMultiArray(&array) }
    }

    fn pixel_value(tile: &Tile) -> Retained<MLFeatureValue> {
        let buffer = pixel_buffer(tile).unwrap();
        // SAFETY: wrapping a live pixel buffer.
        unsafe { MLFeatureValue::featureValueWithPixelBuffer(&buffer) }
    }

    fn tile(colour: impl Fn(u32, u32) -> [u8; 3]) -> Tile {
        Tile::from_rgb(&RgbImage::from_fn(SIZE, SIZE, |x, y| Rgb(colour(x, y))))
    }

    /// The fourth byte of a framebuffer holds anything, so a lent tile keeps it.
    fn with_alpha(tile: &Tile, alpha: impl Fn(usize) -> u8) -> Tile {
        let mut bytes = tile.bgra().to_vec();
        for (i, pixel) in bytes.chunks_exact_mut(TILE_BYTES_PER_PIXEL).enumerate() {
            pixel[3] = alpha(i);
        }
        let (width, stride) = (tile.size(), tile.size() as usize * TILE_BYTES_PER_PIXEL);
        let frame = RawFrame::new(&bytes, width, width, stride, PixelLayout::Bgra).unwrap();
        Tile::from_rows(frame.pixel_rows(Rect::new(0, 0, width, width)), 0, 0, width)
    }

    #[test]
    fn the_fourth_byte_does_not_reach_the_model() {
        let Some(path) = probe_model() else { return };
        let probe = load_model(&path, ComputeUnit::NeuralEngine).unwrap();
        let seen = |tile: &Tile| floats(&run(&probe, &pixel_value(tile), "normalized").unwrap());
        let (_, opaque) = synthetic().into_iter().nth(3).unwrap();

        for alpha in [0, 97] {
            let other = with_alpha(&opaque, |i| (i as u8).wrapping_mul(alpha));
            assert_eq!(seen(&other), seen(&opaque), "{alpha}");
        }
    }

    /// Synthetic pictures only. Each channel differs from the others, so a swapped order shows.
    fn synthetic() -> [(&'static str, Tile); 6] {
        let ramp = |v: u32| (v * 255 / (SIZE - 1)) as u8;
        let hashed = |x: u32, y: u32, c: u32| {
            let mixed = (x + 1).wrapping_mul(2_654_435_761) ^ (y + 7).wrapping_mul(2_246_822_519);
            (mixed.wrapping_mul(c * 2 + 3) >> 23) as u8
        };
        [
            ("black", tile(|_, _| [0, 0, 0])),
            ("white", tile(|_, _| [255, 255, 255])),
            ("orange", tile(|_, _| [230, 120, 20])),
            ("ramps", tile(move |x, y| [ramp(x), ramp(y), ramp(SIZE - 1 - x) / 2])),
            ("noise", tile(move |x, y| [hashed(x, y, 0), hashed(x, y, 1), hashed(x, y, 2)])),
            (
                "blocks",
                tile(|x, y| {
                    let on = (x / 37 + y / 53) % 2 == 0;
                    if on { [220, 170, 140] } else { [30, 60, 110] }
                }),
            ),
        ]
    }

    #[test]
    fn padded_rows_are_left_alone() {
        let mut destination = [9u8; 10];

        copy_rows(&[1, 2, 3, 4], 2, &mut destination, 5);

        assert_eq!(destination, [1, 2, 9, 9, 9, 3, 4, 9, 9, 9]);
    }

    #[test]
    fn a_pixel_buffer_holds_the_tile_whatever_its_row_stride() {
        // An odd width, so CoreVideo pads each row.
        let side = 451;
        let tile = Tile::from_rgb(&RgbImage::from_fn(side, side, |x, y| {
            Rgb([x as u8, y as u8, (x + y) as u8])
        }));
        let row = side as usize * TILE_BYTES_PER_PIXEL;

        let buffer = pixel_buffer(&tile).unwrap();
        let (read, stride) = locked(&buffer, side as usize, |bytes, stride| {
            let rows = bytes.chunks_exact(stride).flat_map(|line| line[..row].to_vec());
            (rows.collect::<Vec<u8>>(), stride)
        })
        .unwrap();

        assert!(stride > row, "stride {stride}");
        assert_eq!(read, tile.bgra());
    }

    #[test]
    fn a_model_that_takes_a_tensor_is_refused_at_load() {
        let Some(path) = beside_pixel_package("tensor_probe.mlpackage") else { return };

        let error = ImageClassifier::load_on(&path, SIZE, ComputeUnit::CpuOnly)
            .err()
            .expect("must not load");

        assert!(error.to_string().contains("export the model again"), "{error}");
    }

    #[test]
    fn the_neural_engine_normalises_each_pixel_as_the_tensor_path_does() {
        let Some(path) = probe_model() else { return };
        let probe = load_model(&path, ComputeUnit::NeuralEngine).unwrap();

        for (name, tile) in synthetic() {
            let seen = floats(&run(&probe, &pixel_value(&tile), "normalized").unwrap());
            let expected = tile.to_tensor();

            assert_eq!(seen.len(), expected.len());
            let worst = seen.iter().zip(&expected).map(|(a, b)| (a - b).abs()).fold(0.0, f32::max);
            eprintln!("{name}: largest pixel difference {worst:.5}");
            assert!(worst < HALF_A_LEVEL, "{name}: {worst}");
        }
    }

    #[test]
    fn the_logits_match_the_tensor_model_on_the_neural_engine() {
        let (Some(new), Some(old)) = (pixel_model(), tensor_model()) else { return };
        let new = load_model(new, ComputeUnit::NeuralEngine).unwrap();
        let old = load_model(old, ComputeUnit::NeuralEngine).unwrap();

        for (name, tile) in synthetic() {
            let from_pixels = logits(&run(&new, &pixel_value(&tile), OUTPUT).unwrap()).unwrap();
            let tensor = tensor_value(&tile.to_tensor());
            let from_tensor = logits(&run(&old, &tensor, OUTPUT).unwrap()).unwrap();

            let worst = (0..CLASS_COUNT)
                .map(|i| (from_pixels[i] - from_tensor[i]).abs())
                .fold(0.0, f32::max);
            eprintln!("{name}: {from_pixels:?} vs {from_tensor:?}, largest {worst:.5}");
            assert!(worst < 0.05, "{name}: {worst}");
        }
    }
}
