//! Runs the region finder over generated screens and writes the boxes the classifier would be
//! given, for `holy-screens evaluate`.
//!
//! `cargo run --release --example screen_boxes -- <screens dir> <predictions.json> [input size]
//! [--fixed-tiles]`
//!
//! `--fixed-tiles` writes the windows the whole-frame pass sees instead, as the baseline.
//!
//! Model passes per screen go to `<predictions.json>.passes`.

use std::error::Error;
use std::fmt::Write as _;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use image::RgbImage;
use image_sandbox::gate::is_flat;
use image_sandbox::preprocess::tile_starts;
use image_sandbox::regions::{Rect, admissible_parts, find, share_crops};
use image_sandbox::{ClassifyResult, Gate, GateConfig, PreprocessConfig, preprocess_tiles};

fn main() -> Result<(), Box<dyn Error>> {
    let mut args = std::env::args_os().skip(1).map(PathBuf::from);
    let (Some(screens), Some(out)) = (args.next(), args.next()) else {
        return Err("usage: screen_boxes <screens dir> <predictions.json>".into());
    };

    let mut paths: Vec<PathBuf> = std::fs::read_dir(screens)?
        .map(|entry| entry.map(|e| e.path()))
        .collect::<Result<_, _>>()?;
    paths.retain(|p| p.extension().is_some_and(|e| e == "png"));
    paths.sort();

    let mut preprocess = PreprocessConfig::default();
    let fixed = std::env::args().any(|a| a == "--fixed-tiles");
    if let Some(size) = std::env::args().nth(3).filter(|a| !a.starts_with("--")) {
        preprocess.input_size = size.parse()?;
    }
    let mut per_screen = String::from("{");
    let range = GateConfig::default().flat_block_range;
    let mut predictions = String::from("{");
    let (mut today, mut gated, mut boxes_total) = (Vec::new(), Vec::new(), Vec::new());
    let mut millis = Vec::new();
    for path in &paths {
        let frame = image::open(path)?.into_rgb8();

        let started = Instant::now();
        let found = find(&frame).ok_or("a generated screen could not be analysed")?;
        millis.push(started.elapsed().as_secs_f64() * 1000.0);
        let (input, floor) = (preprocess.input_size, preprocess.min_dimension);
        let textured = found
            .into_iter()
            .filter(|&b| !is_flat(&frame, b, range))
            .collect();
        let boxes: Vec<_> = share_crops(textured, frame.dimensions(), input, floor)
            .into_iter()
            .flat_map(admissible_parts)
            .collect();

        let id = path
            .file_stem()
            .and_then(|s| s.to_str())
            .ok_or("bad name")?;
        let views = if fixed {
            fixed_tiles(&frame)
        } else {
            boxes.clone()
        };
        let list: Vec<String> = views
            .iter()
            .map(|b| format!("[{},{},{},{}]", b.x, b.y, b.width, b.height))
            .collect();
        let separator = if predictions.len() > 1 { "," } else { "" };
        write!(predictions, "{separator}\n\"{id}\":[{}]", list.join(","))?;

        let whole =
            preprocess_tiles(&image::DynamicImage::ImageRgb8(frame.clone()), &preprocess)?.len();
        let mut calls = 0;
        Gate::new(GateConfig {
            whole_frame_interval: Duration::from_secs(30),
            pass_budget: usize::MAX,
            ..GateConfig::default()
        })
        .scan(
            &frame,
            Instant::now(),
            &preprocess,
            &find,
            &|_| false,
            &|_| false,
            &mut |_| {
                calls += 1;
                Some(ClassifyResult {
                    safe_score: 1.0,
                    sexy_score: 0.0,
                    explicit_score: 0.0,
                    levels: [1.0, 0.0, 0.0, 0.0],
                })
            },
        );
        // The first scan counts a crop of the whole frame as the whole-frame pass, and later
        // changed frames pay for it as a region.
        let full = Rect::new(0, 0, frame.width(), frame.height());
        let regions = calls - if boxes.contains(&full) { 0 } else { whole };
        let separator = if per_screen.len() > 1 { "," } else { "" };
        write!(per_screen, "{separator}\n\"{id}\":[{regions},{whole}]")?;
        today.push(whole);
        gated.push(regions);
        boxes_total.push(boxes.len());
    }
    predictions.push_str("\n}\n");
    std::fs::write(&out, predictions)?;
    per_screen.push_str("\n}\n");
    let mut passes = out.into_os_string();
    passes.push(".passes");
    std::fs::write(passes, per_screen)?;

    println!("screens {}", paths.len());
    summary("passes per changed screen, fixed tiles", &today);
    summary("passes per changed screen, found regions", &gated);
    summary("boxes per screen", &boxes_total);
    millis.sort_by(f64::total_cmp);
    println!(
        "finder ms: median {:.1}, p95 {:.1}, max {:.1}",
        millis[millis.len() / 2],
        millis[millis.len() * 95 / 100],
        millis[millis.len() - 1]
    );
    Ok(())
}

fn fixed_tiles(frame: &RgbImage) -> Vec<Rect> {
    let (width, height) = frame.dimensions();
    let side = width.min(height);
    tile_starts(width.max(height), side, side / 2)
        .into_iter()
        .map(|start| {
            if width >= height {
                Rect::new(start, 0, side, side)
            } else {
                Rect::new(0, start, side, side)
            }
        })
        .collect()
}

fn summary(label: &str, values: &[usize]) {
    let mut sorted = values.to_vec();
    sorted.sort_unstable();
    let total: usize = sorted.iter().sum();
    println!(
        "{label}: total {total}, mean {:.2}, median {}, p95 {}, max {}",
        total as f64 / sorted.len() as f64,
        sorted[sorted.len() / 2],
        sorted[sorted.len() * 95 / 100],
        sorted[sorted.len() - 1]
    );
}
