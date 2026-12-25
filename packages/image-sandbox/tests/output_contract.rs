//! A model that does not emit the four-level contract must be refused at load.
//!
//! The graphs are built here, so these tests need no model artifact.

#![cfg(all(feature = "onnx", not(all(feature = "coreml", target_os = "macos"))))]

use image_sandbox::ImageClassifier;

// Protobuf encoding: https://protobuf.dev/programming-guides/encoding/
fn varint(mut value: u64, out: &mut Vec<u8>) {
    while value >= 0x80 {
        out.push(value as u8 | 0x80);
        value >>= 7;
    }
    out.push(value as u8);
}

fn int(field: u64, value: u64) -> Vec<u8> {
    let mut out = Vec::new();
    varint(field << 3, &mut out);
    varint(value, &mut out);
    out
}

fn bytes(field: u64, value: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    varint(field << 3 | 2, &mut out);
    varint(value.len() as u64, &mut out);
    out.extend_from_slice(value);
    out
}

// Field numbers below: https://github.com/onnx/onnx/blob/main/onnx/onnx.proto
const FLOAT: u64 = 1;

fn value_info(name: &str, dims: &[u64]) -> Vec<u8> {
    let shape: Vec<u8> = dims.iter().flat_map(|&d| bytes(1, &int(1, d))).collect();
    let tensor = [int(1, FLOAT), bytes(2, &shape)].concat();
    [bytes(1, name.as_bytes()), bytes(2, &bytes(1, &tensor))].concat()
}

fn node(op: &str, inputs: &[&str], output: &str) -> Vec<u8> {
    let mut out: Vec<u8> = inputs.iter().flat_map(|i| bytes(1, i.as_bytes())).collect();
    out.extend(bytes(2, output.as_bytes()));
    out.extend(bytes(4, op.as_bytes()));
    out
}

/// `image` [1,3,448,448] -> channel means -> `logits` [1,classes].
fn model_with_outputs(classes: u64) -> Vec<u8> {
    let weights = [
        int(1, 3),
        int(1, classes),
        int(2, FLOAT),
        bytes(8, b"weights"),
        bytes(9, &vec![0; 3 * classes as usize * 4]),
    ]
    .concat();
    let graph = [
        bytes(1, &node("GlobalAveragePool", &["image"], "pooled")),
        bytes(1, &node("Flatten", &["pooled"], "flat")),
        bytes(1, &node("MatMul", &["flat", "weights"], "logits")),
        bytes(2, b"contract"),
        bytes(5, &weights),
        bytes(11, &value_info("image", &[1, 3, 448, 448])),
        bytes(12, &value_info("logits", &[1, classes])),
    ]
    .concat();
    [int(1, 8), bytes(7, &graph), bytes(8, &int(2, 13))].concat()
}

fn load(classes: u64) -> Result<(), String> {
    let path = std::env::temp_dir().join(format!(
        "image-sandbox-contract-{}-{classes}.onnx",
        std::process::id()
    ));
    std::fs::write(&path, model_with_outputs(classes)).unwrap();
    let loaded = ImageClassifier::load(&path, 448);
    std::fs::remove_file(&path).ok();
    loaded.map(drop).map_err(|error| error.to_string())
}

#[test]
fn a_four_level_model_loads() {
    assert_eq!(load(4), Ok(()));
}

#[test]
fn a_model_with_fewer_outputs_is_refused_at_load() {
    let error = load(3).expect_err("a three-class model cannot produce a verdict");
    assert!(error.contains("3 values, expected 4"), "{error}");
}

#[test]
fn a_model_with_extra_outputs_is_refused_rather_than_truncated() {
    let error = load(5).expect_err("the level order of a five-output head is unknown");
    assert!(error.contains("5 values, expected 4"), "{error}");
}
