//! Runs the region finder over labelled screens and writes the boxes the classifier would be
//! given, for `holy-screens evaluate` and `holy-screens datasets run`.
//!
//! `cargo run --release --example screen_boxes -- <screens dir> <predictions.json> [input size]
//! [--fixed-tiles] [--shard I/N]`
//!
//! `--fixed-tiles` writes the windows the whole-frame pass sees instead, as the baseline.
//! `--shard I/N` takes every Nth screen from the Ith, so that several processes share one set.
//!
//! Model passes per screen go to `<predictions.json>.passes`. `<predictions.json>.gate` holds, per
//! screen, the finder's CPU time, its boxes, and the crops the gate judges in its first scan and
//! in all its scans.

use std::cell::RefCell;
use std::collections::HashSet;
use std::error::Error;
use std::fmt::Write as _;
use std::path::{Path, PathBuf};
use std::time::Instant;

use image::RgbImage;
use image_sandbox::gate::is_flat;
use image_sandbox::preprocess::{admissible, tile_count, tile_starts};
use image_sandbox::raw::PixelRows;
use image_sandbox::regions::{Rect, admissible_parts, find, share_crops};
use image_sandbox::{ClassifyResult, Frame, Gate, GateConfig, PASS_BUDGET, PreprocessConfig};

/// Notes which rectangles the gate cuts out to classify. The pixels handed back are a single one,
/// because only the order and the size of what was asked for are wanted.
struct Recording<'a> {
    image: &'a RgbImage,
    stand_in: RgbImage,
    crops: RefCell<Vec<Rect>>,
}

impl Frame for Recording<'_> {
    fn dimensions(&self) -> (u32, u32) {
        self.image.dimensions()
    }

    fn rgb(&self, x: u32, y: u32) -> [u8; 3] {
        Frame::rgb(self.image, x, y)
    }

    fn rgb_row<'a>(&'a self, x: u32, y: u32, width: u32, scratch: &'a mut Vec<u8>) -> &'a [u8] {
        self.image.rgb_row(x, y, width, scratch)
    }

    fn pixel_rows(&self, rect: Rect) -> PixelRows<'_> {
        self.crops.borrow_mut().push(rect);
        self.stand_in.pixel_rows(Rect::new(0, 0, 1, 1))
    }
}

/// The crops the gate scores on its first scan of `image`, in order.
fn scanned(image: &RgbImage, preprocess: &PreprocessConfig, pass_budget: usize) -> Vec<Rect> {
    let frame = Recording {
        image,
        stand_in: RgbImage::new(1, 1),
        crops: RefCell::new(Vec::new()),
    };
    Gate::new(GateConfig {
        pass_budget,
        ..GateConfig::default()
    })
    .scan(
        &frame,
        Instant::now(),
        preprocess,
        &find,
        &|_| false,
        &|_| false,
        &mut |_| {
            Some(ClassifyResult {
                safe_score: 1.0,
                sexy_score: 0.0,
                explicit_score: 0.0,
                levels: [1.0, 0.0, 0.0, 0.0],
            })
        },
    );
    frame.crops.into_inner()
}

/// The regions that have a score once `scored` have one: the gate reuses the score of a region
/// for another with the same pixels without cutting it out.
fn judged(image: &RgbImage, regions: &[Rect], scored: &[Rect]) -> Vec<Rect> {
    let pixels = |r: Rect| (r.width, r.height, Frame::crop(image, r).into_raw());
    let seen: HashSet<_> = scored.iter().map(|&r| pixels(r)).collect();
    let mut out = scored.to_vec();
    out.extend(
        regions
            .iter()
            .filter(|&&r| !scored.contains(&r) && seen.contains(&pixels(r))),
    );
    out
}

fn thread_cpu_ms() -> f64 {
    let mut time = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: `time` is a valid timespec and the clock id is a constant of this platform.
    unsafe { libc::clock_gettime(libc::CLOCK_THREAD_CPUTIME_ID, &mut time) };
    time.tv_sec as f64 * 1000.0 + time.tv_nsec as f64 / 1e6
}

fn is_screen(path: &Path) -> bool {
    path.extension()
        .is_some_and(|e| ["png", "jpg", "webp"].iter().any(|known| e == *known))
}

fn json_rects(rects: &[Rect]) -> String {
    let list: Vec<String> = rects
        .iter()
        .map(|b| format!("[{},{},{},{}]", b.x, b.y, b.width, b.height))
        .collect();
    format!("[{}]", list.join(","))
}

fn main() -> Result<(), Box<dyn Error>> {
    let mut args = std::env::args_os().skip(1).map(PathBuf::from);
    let (Some(screens), Some(out)) = (args.next(), args.next()) else {
        return Err("usage: screen_boxes <screens dir> <predictions.json>".into());
    };

    let mut paths: Vec<PathBuf> = std::fs::read_dir(screens)?
        .map(|entry| entry.map(|e| e.path()))
        .collect::<Result<_, _>>()?;
    paths.retain(|p| is_screen(p));
    paths.sort();
    let flags: Vec<String> = std::env::args().collect();
    if let Some(at) = flags.iter().position(|a| a == "--shard") {
        let (index, count) = flags
            .get(at + 1)
            .and_then(|v| v.split_once('/'))
            .ok_or("--shard takes I/N")?;
        let (index, count): (usize, usize) = (index.parse()?, count.parse()?);
        if index >= count {
            return Err("--shard I/N needs I below N".into());
        }
        paths = paths.into_iter().skip(index).step_by(count).collect();
    }

    let mut preprocess = PreprocessConfig::default();
    let fixed = flags.iter().any(|a| a == "--fixed-tiles");
    if let Some(size) = flags.get(3).filter(|a| !a.starts_with("--")) {
        preprocess.input_size = size.parse()?;
    }
    let range = GateConfig::default().flat_block_range;
    let (mut predictions, mut per_screen, mut gate) =
        (String::from("{"), String::from("{"), String::from("{"));
    let (mut today, mut gated, mut boxes_total) = (Vec::new(), Vec::new(), Vec::new());
    let mut millis = Vec::new();
    for path in &paths {
        let frame = image::open(path)?.into_rgb8();
        let (width, height) = frame.dimensions();
        let full = Rect::new(0, 0, width, height);

        let started = thread_cpu_ms();
        let found = find(&frame);
        let find_ms = thread_cpu_ms() - started;
        millis.push(find_ms);
        let (input, floor) = (preprocess.input_size, preprocess.min_dimension);
        let textured: Vec<Rect> = found
            .unwrap_or_else(|| vec![full])
            .into_iter()
            .filter(|&b| !is_flat(&frame, b, range))
            .collect();
        let admitted = admissible(width, height, &preprocess).is_ok();
        let boxes: Vec<Rect> = if admitted {
            share_crops(textured.clone(), (width, height), input, floor)
                .into_iter()
                .flat_map(admissible_parts)
                .collect()
        } else {
            Vec::new()
        };

        let id = path
            .file_stem()
            .and_then(|s| s.to_str())
            .ok_or("bad name")?;
        let views = if fixed {
            fixed_tiles(&frame)
        } else {
            boxes.clone()
        };
        let separator = if predictions.len() > 1 { "," } else { "" };
        write!(predictions, "{separator}\n\"{id}\":{}", json_rects(&views))?;

        let first = scanned(&frame, &preprocess, PASS_BUDGET);
        let all = scanned(&frame, &preprocess, usize::MAX);
        let cost = |r: &Rect| tile_count(r.width, r.height, &preprocess);
        let calls: usize = all.iter().map(cost).sum();
        let whole = if admitted { cost(&full) } else { 0 };
        let mut regions_and_whole = boxes.clone();
        regions_and_whole.push(full);
        write!(
            gate,
            "{separator}\n\"{id}\":{{\"find_ms\":{find_ms:.3},\"passes\":{calls},\"boxes\":{},\"first\":{},\"all\":{}}}",
            json_rects(&textured),
            json_rects(&judged(&frame, &regions_and_whole, &first)),
            json_rects(&judged(&frame, &regions_and_whole, &all)),
        )?;

        // The first scan counts a crop of the whole frame as the whole-frame pass, and later
        // changed frames pay for it as a region.
        let regions = calls - if boxes.contains(&full) { 0 } else { whole };
        write!(per_screen, "{separator}\n\"{id}\":[{regions},{whole}]")?;
        today.push(whole);
        gated.push(regions);
        boxes_total.push(boxes.len());
    }
    for (suffix, mut body) in [("", predictions), (".passes", per_screen), (".gate", gate)] {
        body.push_str("\n}\n");
        let mut name = out.clone().into_os_string();
        name.push(suffix);
        std::fs::write(name, body)?;
    }

    println!("screens {}", paths.len());
    if paths.is_empty() {
        return Ok(());
    }
    summary("passes per changed screen, fixed tiles", &today);
    summary("passes per changed screen, found regions", &gated);
    summary("boxes per screen", &boxes_total);
    millis.sort_by(f64::total_cmp);
    println!(
        "finder CPU ms: median {:.1}, p95 {:.1}, max {:.1}",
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
