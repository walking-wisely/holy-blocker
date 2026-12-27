//! The Rust resize and tiling against the publisher's transform.
//!
//! The expected values are `timm.data.create_transform` with the checkpoint's `pretrained_cfg`
//! (timm and Pillow as locked in `machine-learning/bench`). `square.png` goes through the transform
//! as it is; `wide.png` is first resized to a 448 px shorter side with Pillow's bicubic filter and
//! cut into the half-overlapping windows. Both images are synthetic.

use image_sandbox::preprocess::{PreprocessConfig, preprocess_tiles};

struct Tile {
    mean: f32,
    std: f32,
    probes: Vec<(usize, f32)>,
}

fn expected(text: &str) -> Vec<Tile> {
    let mut tiles: Vec<Tile> = Vec::new();
    for line in text.lines() {
        match line.split_whitespace().collect::<Vec<_>>().as_slice() {
            ["tiles", _] => {}
            ["tile", _, "mean", mean, "std", std] => tiles.push(Tile {
                mean: mean.parse().unwrap(),
                std: std.parse().unwrap(),
                probes: Vec::new(),
            }),
            ["probe", tile, offset, value] => tiles[tile.parse::<usize>().unwrap()]
                .probes
                .push((offset.parse().unwrap(), value.parse().unwrap())),
            other => panic!("unrecognised fixture line: {other:?}"),
        }
    }
    tiles
}

fn assert_matches(png: &[u8], text: &str) {
    let image = image::load_from_memory(png).expect("fixture decodes");
    let tiles = preprocess_tiles(&image, &PreprocessConfig::default())
        .expect("admissible")
        .iter()
        .map(image_sandbox::Tile::to_tensor)
        .collect::<Vec<_>>();
    let expected = expected(text);
    assert_eq!(tiles.len(), expected.len());

    for (index, (tile, want)) in tiles.iter().zip(&expected).enumerate() {
        assert_eq!(tile.len(), 3 * 448 * 448);
        let mean = tile.iter().sum::<f32>() / tile.len() as f32;
        let std = (tile.iter().map(|v| (v - mean).powi(2)).sum::<f32>() / tile.len() as f32).sqrt();
        assert!((mean - want.mean).abs() < 2e-3, "tile {index} mean {mean}, want {}", want.mean);
        assert!((std - want.std).abs() < 2e-3, "tile {index} std {std}, want {}", want.std);
        for &(offset, value) in &want.probes {
            let got = tile[offset];
            assert!(
                (got - value).abs() < 0.05,
                "tile {index} offset {offset}: {got}, want {value}"
            );
        }
    }
}

#[test]
fn a_downscaled_square_matches_the_publisher_transform() {
    assert_matches(
        include_bytes!("fixtures/square.png"),
        include_str!("fixtures/square.expected.txt"),
    );
}

#[test]
fn a_wide_image_matches_the_publisher_transform_window_by_window() {
    assert_matches(
        include_bytes!("fixtures/wide.png"),
        include_str!("fixtures/wide.expected.txt"),
    );
}
