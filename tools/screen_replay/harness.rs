// screen-replay <model.mlmodelc> <sexy> <explicit> <interval ms> <frame>...
//
// One line of JSON per frame handed to the guard, then one with the process's CPU time.

use std::error::Error;
use std::fs::File;
use std::io::Read;
use std::time::{Duration, Instant};

use image_sandbox_ffi::{FramePixelLayout, ImageGuard, ImageOutcome, ModelComputeUnit};

const WIDTH: u32 = 3024;
const HEIGHT: u32 = 1964;
const STRIDE: u32 = 12160;

#[repr(C)]
struct Timespec {
    seconds: i64,
    nanoseconds: i64,
}

// macOS <time.h>.
const CLOCK_PROCESS_CPUTIME_ID: u32 = 12;
// macOS <sys/qos.h>; the class of the daemon's classification queue.
const QOS_CLASS_USER_INITIATED: u32 = 0x19;

unsafe extern "C" {
    fn clock_gettime(clock: u32, time: *mut Timespec) -> i32;
    fn pthread_set_qos_class_self_np(class: u32, relative_priority: i32) -> i32;
}

fn cpu_us() -> u64 {
    let mut time = Timespec {
        seconds: 0,
        nanoseconds: 0,
    };
    // SAFETY: the pointer is to a live timespec.
    assert_eq!(
        unsafe { clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &mut time) },
        0
    );
    time.seconds as u64 * 1_000_000 + time.nanoseconds as u64 / 1_000
}

fn main() -> Result<(), Box<dyn Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [model, sexy, explicit, interval, frames @ ..] = args.as_slice() else {
        return Err(
            "usage: screen-replay <model> <sexy> <explicit> <interval ms> <frame>...".into(),
        );
    };
    let interval = Duration::from_millis(interval.parse()?);
    // SAFETY: a valid class and priority for the calling thread.
    assert_eq!(
        unsafe { pthread_set_qos_class_self_np(QOS_CLASS_USER_INITIATED, 0) },
        0
    );

    let guard = ImageGuard::with_model(
        model.clone(),
        sexy.parse()?,
        explicit.parse()?,
        ModelComputeUnit::NeuralEngine,
    )?;
    let mut pixels = vec![0u8; (STRIDE * HEIGHT) as usize];
    // Lets the load and warm-up settle before anything is counted.
    std::thread::sleep(Duration::from_secs(2));

    let start_cpu = cpu_us();
    let start = Instant::now();
    let mut read_cpu = 0;
    for (index, path) in frames.iter().enumerate() {
        let before_read = cpu_us();
        File::open(path)?.read_exact(&mut pixels)?;
        read_cpu += cpu_us() - before_read;

        // The gate times its whole-frame pass by the clock, so frames are paced as live.
        std::thread::sleep(
            (start + interval * index as u32).saturating_duration_since(Instant::now()),
        );

        let (cpu, wall) = (cpu_us(), Instant::now());
        let outcome = guard.classify_frame(&pixels, WIDTH, HEIGHT, STRIDE, FramePixelLayout::Bgra);
        let stats = guard.screen_stats();
        let (cpu, wall) = (cpu_us() - cpu, wall.elapsed().as_micros());

        let (action, score) = match outcome {
            ImageOutcome::Allow { score } => ("allow", score),
            ImageOutcome::Warn { score } => ("warn", Some(score)),
            ImageOutcome::Block { score } => ("block", Some(score)),
        };
        let score = score.map_or("null".to_string(), |s| s.to_string());
        println!(
            "{{\"cpu_us\":{cpu},\"wall_us\":{wall},\"passes\":{},\"reused\":{},\"pending\":{},\
             \"unfinished\":{},\"failures\":{},\"action\":\"{action}\",\"score\":{score}}}",
            stats.last_passes,
            stats.last_reused,
            stats.last_pending,
            stats.unfinished,
            stats.failures,
        );
    }
    std::thread::sleep(
        (start + interval * frames.len() as u32).saturating_duration_since(Instant::now()),
    );
    println!(
        "{{\"total_cpu_us\":{},\"read_cpu_us\":{read_cpu}}}",
        cpu_us() - start_cpu
    );
    Ok(())
}
