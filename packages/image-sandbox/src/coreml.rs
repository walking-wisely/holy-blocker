use std::path::Path;
use std::ptr::NonNull;
use std::sync::{Mutex, PoisonError};

use block2::RcBlock;
use half::f16;
use half::slice::HalfFloatSliceExt;
use objc2::AllocAnyThread;
use objc2::rc::{Retained, autoreleasepool};
use objc2::runtime::{AnyObject, ProtocolObject};
use objc2_core_ml::{
    MLComputeUnits, MLDictionaryFeatureProvider, MLFeatureProvider, MLFeatureValue, MLModel,
    MLModelConfiguration, MLMultiArray, MLMultiArrayDataType,
};
use objc2_foundation::{NSArray, NSDictionary, NSError, NSInteger, NSNumber, NSString, NSURL};

use super::{CLASS_COUNT, ClassifierError, ClassifyResult, ComputeUnit, class_scores};

/// Feature names given to the model by `machine-learning/bench/nsfwbench/convert.py`.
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
            let path = model_path
                .to_str()
                .ok_or_else(|| ClassifierError::CoreMl("model path is not UTF-8".into()))?;
            let url = NSURL::fileURLWithPath(&NSString::from_str(path));
            // SAFETY: plain Core ML object construction with valid arguments.
            let model = unsafe {
                let configuration = MLModelConfiguration::new();
                configuration.setComputeUnits(match unit {
                    ComputeUnit::NeuralEngine => MLComputeUnits::CPUAndNeuralEngine,
                    ComputeUnit::Gpu => MLComputeUnits::CPUAndGPU,
                    ComputeUnit::CpuOnly => MLComputeUnits::CPUOnly,
                    ComputeUnit::All => MLComputeUnits::All,
                });
                MLModel::modelWithContentsOfURL_configuration_error(&url, &configuration)
            }
            .map_err(describe)?;
            Ok::<_, ClassifierError>(Self {
                model: Mutex::new(Model(model)),
                input_size,
            })
        })?;
        // Inference errors fail open, so an unusable model has to be refused here.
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
        let model = self.model.lock().unwrap_or_else(PoisonError::into_inner);
        autoreleasepool(|_| predict(&model.0, tensor, self.input_size as usize))
    }
}

fn describe(error: Retained<NSError>) -> ClassifierError {
    ClassifierError::CoreMl(error.localizedDescription().to_string())
}

/// Rounds as Core ML rounds a Float32 array for the model's Float16 input.
fn write_halves(tensor: &[f32], out: &mut [f16]) {
    out.convert_from_f32_slice(tensor);
}

fn input_array(tensor: &[f32], size: usize) -> Result<Retained<MLMultiArray>, ClassifierError> {
    let shape = NSArray::from_retained_slice(&[1, 3, size, size].map(NSNumber::new_usize));
    // SAFETY: a four-dimensional shape of positive extents.
    let array = unsafe {
        MLMultiArray::initWithShape_dataType_error(
            MLMultiArray::alloc(),
            &shape,
            MLMultiArrayDataType::Float16,
        )
    }
    .map_err(describe)?;

    let bytes = tensor.len() * size_of::<f16>();
    let contiguous = [3 * size * size, size * size, size, 1];
    let written = std::cell::Cell::new(false);
    let handler = RcBlock::new(
        |pointer: NonNull<std::ffi::c_void>,
         length: NSInteger,
         strides: NonNull<NSArray<NSNumber>>| {
            // SAFETY: Core ML passes the array's own strides for the duration of the call.
            let strides = unsafe { strides.as_ref() };
            let packed = strides.count() == contiguous.len()
                && (0..contiguous.len())
                    .all(|i| strides.objectAtIndex(i).as_usize() == contiguous[i]);
            if packed && length as usize >= bytes {
                // SAFETY: the buffer is a Float16 array of at least `bytes` bytes that does not
                // overlap `tensor`.
                let halves = unsafe {
                    std::slice::from_raw_parts_mut(pointer.as_ptr().cast::<f16>(), tensor.len())
                };
                write_halves(tensor, halves);
                written.set(true);
            }
        },
    );
    // SAFETY: the handler runs before the call returns, while `tensor` is borrowed.
    unsafe { array.getMutableBytesWithHandler(&handler) };
    if written.get() {
        Ok(array)
    } else {
        Err(ClassifierError::CoreMl("input buffer is not packed".into()))
    }
}

fn predict(model: &MLModel, tensor: &[f32], size: usize) -> Result<ClassifyResult, ClassifierError> {
    let array = input_array(tensor, size)?;
    // SAFETY: the dictionary holds one feature value, as the provider expects.
    let output = unsafe {
        let value = MLFeatureValue::featureValueWithMultiArray(&array);
        let value: &AnyObject = &value;
        let features = NSDictionary::from_slices(&[&*NSString::from_str(INPUT)], &[value]);
        let provider = MLDictionaryFeatureProvider::initWithDictionary_error(
            MLDictionaryFeatureProvider::alloc(),
            &features,
        )
        .map_err(describe)?;
        model
            .predictionFromFeatures_error(ProtocolObject::from_ref(&*provider))
            .map_err(describe)?
    };
    // SAFETY: reading a named output and its elements by linear index, within its count.
    let logits = unsafe {
        let logits = output
            .featureValueForName(&NSString::from_str(OUTPUT))
            .and_then(|value| value.multiArrayValue())
            .ok_or_else(|| {
                ClassifierError::UnexpectedOutput(format!("no multi-array output `{OUTPUT}`"))
            })?;
        let count = logits.count() as usize;
        if count != CLASS_COUNT {
            return Err(ClassifierError::UnexpectedOutput(format!(
                "{count} values, expected {CLASS_COUNT}"
            )));
        }
        std::array::from_fn::<f32, CLASS_COUNT, _>(|i| {
            logits.objectAtIndexedSubscript(i as NSInteger).floatValue()
        })
    };
    Ok(class_scores(&logits))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_input_is_rounded_to_half_precision_ties_to_even() {
        let step = 2.0f32.powi(-10);
        let tensor = [1.0 + step / 2.0, 1.0 + step * 1.5, -1.0 - step * 1.5, 0.1];
        let mut halves = [f16::ZERO; 4];

        write_halves(&tensor, &mut halves);

        assert_eq!(
            halves.map(f16::to_f32),
            [1.0, 1.0 + step * 2.0, -1.0 - step * 2.0, 0.099_975_586]
        );
    }
}
