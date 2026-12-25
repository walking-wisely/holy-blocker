# Core ML bench for Freepik/nsfw_image_detector

Converts [Freepik/nsfw_image_detector](https://huggingface.co/Freepik/nsfw_image_detector) (EVA-02
base, 448 px, MIT) to Core ML and records what fails to convert, where Core ML plans to run each
operation on this Mac, and how long a prediction takes and how much memory traffic it causes.

Needs an Apple Silicon Mac, Xcode, [uv](https://docs.astral.sh/uv/) and about 2 GB of free disk.
The environment is separate from `machine-learning/pyproject.toml` and locked in `uv.lock`.

## Reproduce

From this directory:

```sh
uv sync --locked
uv run --locked pytest                  # no model or network needed
uv run --locked python bench.py all     # fetch, convert, ops, latency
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
rounds, so all five take about five minutes. Run it on an otherwise idle Mac.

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
- `MLComputePlan` predicts placement. It does not observe what ran.
- Parity is one seeded synthetic input on CPU_ONLY, a sanity check for the conversion. It is not an
  accuracy measurement, and no image data is involved. `latency` repeats the comparison on the GPU
  and Neural Engine units.
- DRAM traffic is an estimate. This Mac (M5) exposes no byte counters to the reader, only sampled
  bandwidth histograms (`PMP` / `DCS BW`) in the private libIOReport library, with coarse buckets and
  a top bucket. The figures include other processes. A unit's channel records fewer samples, or
  none, while the unit is idle. If the library or channels are missing, the
  stage still records times and reports traffic as unavailable.
- Use one run per cache directory at a time, do not edit bench source during a run, and delete
  `.cache` when moving a checkout to another Mac: the reuse check does not cover these.

A new stage is a function taking a `Run`, added to `STAGES` in `bench.py`.
