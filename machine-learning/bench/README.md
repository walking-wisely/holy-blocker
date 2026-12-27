# Core ML bench for Freepik/nsfw_image_detector

Converts [Freepik/nsfw_image_detector](https://huggingface.co/Freepik/nsfw_image_detector) (EVA-02
base, 448 px, MIT) to Core ML and records what fails to convert, where Core ML plans to run each
operation on this Mac, how long a prediction takes, how much memory traffic it causes, and what it
costs in power.

Needs an Apple Silicon Mac, Xcode, [uv](https://docs.astral.sh/uv/) and about 2 GB of free disk.
The environment is separate from `machine-learning/pyproject.toml` and locked in `uv.lock`.

## Reproduce

From this directory:

```sh
uv sync --locked
uv run --locked pytest                  # no model or network needed
uv run --locked python bench.py all     # fetch, convert, ops, latency; not battery or power
```

One stage at a time, with `--variant` repeatable (default: all five):

```sh
uv run --locked python bench.py fetch
uv run --locked python bench.py convert --variant fp16-fused
uv run --locked python bench.py ops --variant fp16-fused
uv run --locked python bench.py latency --variant fp16-fused --variant fp16-ane
uv run --locked python bench.py summarize results/<run id>
```

`latency` times both compute units of each variant for `--seconds` (8) in each of `--repeats` (3)
rounds. It holds one model at a time: before each timed window it loads the model, runs `--warmup`
(5) untimed predicts and sleeps 1 s. All five variants make 4 minutes of timed windows; the total
run time with loading has not been measured. Run it on an otherwise idle Mac. `latency.json` is
saved after each window, and a variant that fails is listed there while the others carry on.

## The model the macOS daemon ships

```sh
uv run --locked python export.py
```

It fetches the pinned revision, checks every file hash, converts `fp16-fused` with an image input,
fails if any level's probability differs from PyTorch by more than 0.01 on synthetic pixels, and
writes `model.mlpackage`, `model.json` and both MIT notices to `data/models/freepik-nsfw/`, which git
ignores. It also writes `input_probe.mlpackage`, the input preamble alone, and
`tensor_probe.mlpackage`, a model with a tensor input, which tests of `packages/image-sandbox` read.
`native-modules/mac-daemon/scripts/bundle.sh` takes it from there.
`--seed-from` takes a directory that already holds the pinned files instead of downloading them.

## Power

Both stages need `fp16-fused` and `fp16-ane` converted with the current bench source, and compare
idle, `fp16-fused` on the GPU, and both on the Neural Engine. Each runs `--repeats` (3) rotated
rounds. `--variant` does not apply.

```sh
uv run --locked python bench.py convert --variant fp16-fused --variant fp16-ane
uv run --locked python bench.py battery   # unplugged, no password, about 1 h at the defaults
uv run --locked python bench.py power     # one macOS administrator dialog, about 20 minutes
```

Both stages hold a `caffeinate` no-idle-sleep assertion and stop if the Mac slept anyway or the
power source differs at the start or end of a window; a replug inside one goes unnoticed. A stopped run keeps its finished windows, and `summarize` marks it incomplete.

`battery` reads the whole machine's load accumulator from `ioreg`, at `--rate` (4) scans per second,
over windows of at least `--window` (180 s) after `--settle` (45 s). The counter was observed to
publish about once a minute. It turns the screen off; leave the lid open and do not touch the Mac.

`power` runs `powermetrics` as root for the whole run, at `--rate` (1) scan per second over
`--window` (60 s) after `--settle` (15 s). Its energy figure is the GPU and Neural Engine rails minus
idle, so it leaves out CPU and DRAM energy. Root writes only into a folder it creates under
`/private/var/tmp` and removes on exit, which happens when the stage ends or its process dies. A copy
of the raw text, up to the last second read, is left in the run folder as `powermetrics.txt`, which git ignores; the parsed per-sample values are in `power.json`.

The stages have been unit-tested but not run since they were ported from the scripts that preceded
them. One result from before the port is in
[results/20261225T171904Z-power-pre-port](results/20261225T171904Z-power-pre-port/README.md).
[investigations/](investigations/README.md) holds unmaintained one-off scripts.

## NumPy 2.5.5

The conversion failure under NumPy 2.5.5, in its own cache so it leaves the good models alone:

```sh
uv run --locked --with numpy==2.5.5 python bench.py all --variant fp16-fused \
  --cache-dir .cache/numpy-2.5.5 --seed-from .cache/hf/15b85477e4fd2000db76ae9aae0f89a72f95e2e3
```

The NumPy 2.5.5 overlay is not in `uv.lock`, so that one package is not hash-pinned.

## What a run holds

Every invocation except `summarize` writes `results/<UTC time>-<commit>/`:

| File                          | Content                                                                 |
| ----------------------------- | ----------------------------------------------------------------------- |
| `manifest.json`               | commit and dirty flag, machine, OS, Xcode, power, packages, model, args |
| `fetch.json`                  | verified hashes and where each file came from                           |
| `convert-<variant>.json`      | status or full error, workarounds, MIL operations, parity               |
| `plan-<variant>-<units>.json` | per operation: preferred and supported devices, estimated cost weight   |
| `latency.json`                | per variant and unit: each predict time, probability difference, bandwidth histograms |
| `battery.json`                | per run: every counter update, watts, scans                             |
| `power.json`                  | per run: each parsed `powermetrics` sample, mean watts, scans           |
| `summary.md`                  | generated from the files above                                          |

Weights and `.mlpackage` files stay in `.cache/`. `ops` and `latency` reuse a cached conversion, failed
ones included, only if the revision, package hash, bench source, package versions, Python, macOS build
and seed all match, and records which run converted it.

## Comparing runs

Core ML writes new identifiers into each `.mlpackage`, so `package_sha256` differs between two
conversions of the same model. On the same machine, OS and lock, these should match across runs:
`revision` and file hashes, `status`, `mil_ops`, `const_count`, `parity`, and each plan's
`operations`. In `cost_weight`, expect floating-point noise (about 1e-17 was observed), so compare it
with a tolerance. Timings, run ids and `package_sha256` need not match.

## Reading the results

- Variants are `{fp32,fp16}-{fused,decomposed}`: `fused` keeps `scaled_dot_product_attention`,
  `decomposed` writes it out as `matmul` and `softmax`.
- `fp16-ane` runs attention one head at a time in the layout Apple recommends for the Neural
  Engine (`nsfwbench/ane_attention.py`). The linear layers and MLP are unchanged.
- `MLComputePlan` predicts placement. It does not observe what ran. The compute units named in
  `latency` and the power stages are the ones requested from Core ML.
- Parity is one seeded synthetic input on CPU_ONLY, a sanity check for the conversion. It is not an
  accuracy measurement, and no image data is involved. `latency` repeats the comparison on the GPU
  and Neural Engine units.
- DRAM traffic is an estimate. This Mac (M5) exposes no byte counters to the reader, only sampled
  bandwidth histograms (`PMP` / `DCS BW`) in the private libIOReport library, with coarse buckets and
  a top bucket. The figures include other processes. A unit's channel records fewer samples, or
  none, while the unit is idle. The `ANE0` buckets stop at 32 GB/s, so compare compute units on the
  memory controller (`AMCC`) columns. If the library or channels are missing, the
  stage still records times and reports traffic as unavailable.
- Use one run per cache directory at a time, do not edit bench source during a run, and delete
  `.cache` when moving a checkout to another Mac: the reuse check does not cover these.

A new stage is a function taking a `Run`, added to `STAGES` in `bench.py`.
