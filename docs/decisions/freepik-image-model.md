# ADR: Freepik/nsfw_image_detector as the screen image model

| Field             | Value                                                                     |
| ----------------- | ------------------------------------------------------------------------- |
| **Status**        | Proposed. Shipping the model is decided; the five questions below are not |
| **Date**          | 2026-12-25                                                                |
| **Owner**         | Ivan Dutov                                                                |
| **Supersedes**    | On approval, the three-class contract in [classifier-operating-point.md](classifier-operating-point.md) |
| **Superseded by** | —                                                                         |

---

## Context

No local model satisfies the three-class contract, so image scanning loads nothing and allows
everything. The owner has decided to ship
[`Freepik/nsfw_image_detector`](https://huggingface.co/Freepik/nsfw_image_detector). This record is
about connecting it to the macOS daemon.

## Facts checked

Checked on 2026-12-25 against revision `15b85477e4fd2000db76ae9aae0f89a72f95e2e3`.

| Fact | Source |
| --- | --- |
| Licence is MIT, "Copyright 2025 Freepik Company S.L.". The model repository has no `LICENSE` file; the card declares it | model card |
| Base weights are `timm/eva02_base_patch14_448.mim_in22k_ft_in22k_in1k`, declared MIT; `baaivision/EVA` is MIT | both cards, GitHub API |
| The base was pretrained and fine-tuned on ImageNet-22k and ImageNet-1k, with EVA-CLIP as the teacher | base model card |
| Fine-tuned on 100,000 "synthetically labeled images". **Their source, content and the labeller are not stated** | model card |
| Four outputs, in order `neutral`, `low`, `medium`, `high`. **The card does not define what the levels contain** | `config.json`, model card |
| The publisher's score for a level is the sum of that level and those above it. Its package defaults to `medium` at 0.5 | model card, `nsfw-image-detector` 0.1.2 `detector.py` |
| Input is 448 x 448, squashed (not cropped), bicubic with antialias, CLIP mean and std | `config.json`; `timm.create_transform` printed |
| Accuracy figures are the publisher's, on its own data. None can be reproduced here ([image-corpus-custody.md](image-corpus-custody.md)) | model card |
| Weights are 173 MB of bf16 safetensors; the fp16 Core ML model is 165 MB compiled | repository listing, `coremlcompiler` |

### Runtime on the Mac

One Apple M5, macOS 27.2.1, on mains power, median of 15 runs of one tile. Placement is what was
requested from Core ML, not an observation of where it ran.

| Path | GPU | Neural Engine | First load |
| --- | --- | --- | --- |
| Core ML from Python, `fp16-fused` | 24.4 ms | 73.5 ms | not timed |
| Core ML from Rust (`objc2-core-ml` 0.3.2), same compiled model | 25.3 ms | 74.3 ms | 0.3 s / 6.9 s |
| ONNX Runtime 1.28.0, CoreML provider, fp16 | 69 ms | 166 ms | 54 s / 51 s without a model cache; 0.1 s / 15 s with one |
| ONNX Runtime 1.28.0, CoreML provider, fp32 | 121 ms | 229 ms | 53 s / 55 s |
| ONNX Runtime 1.28.0, CPU, fp32 | 332 ms | — | 0.1 s |

The CoreML provider split the graph into 13 parts and left `Cast` and `Neg` nodes on the CPU.
Editing the graph might close the gap; that was not tried. The ONNX export needed attention written
out as `matmul` and `softmax`, and the fp16 conversion needed its internal casts rewritten by hand.
The Rust and ONNX timings come from one-off scripts that are not in the repository.

Energy per scan, from `machine-learning/bench` (one run, GPU plus Neural Engine rails above idle,
DRAM excluded): 0.41 J on the GPU, 0.22 J on the Neural Engine. At fp32 the Neural Engine does not
support the model.

## Recommendations awaiting the owner

### 1. What the four levels do

Product, and a contract every platform consumes.

**Recommended:** replace the three classes with two cumulative scores computed from the four
outputs: `explicit` = `medium` + `high`, `sexy` = 1 − `neutral`. Block on `explicit`, warn on
`sexy`, otherwise allow. `SandboxConfig`, the FFI, the daemon and the proxy keep their two
thresholds.

Alternatives: block from `low` up, which follows the mission's "enflame lust even without explicit
imagery" more closely and over-blocks by an amount nothing here can measure; or warn from `medium`
and block only `high`, which the publisher's own `medium` default argues against. The level names
have no published definition, so what `low` catches is unknown.

### 2. Thresholds

Product. None is measured for this model, on any geometry, and the miss side cannot be measured here.

**Recommended:** ship 0.5 for both, labelled provisional. 0.5 is the publisher's default for `medium`
only, on whole images; applying it to `sexy` and to screen crops is a guess. Keep the values out of
code, in a model manifest sealed in the signed bundle that names the revision, the geometry and the
thresholds, so they stay tied to one checkpoint and are not editable through the LaunchAgent's
environment. This amends the rule in
[classifier-operating-point.md](classifier-operating-point.md) that no default ships. A development
build may still override them.

Alternative: ship no values and leave image scanning off until a false-positive curve on benign
screens has been measured. Such a curve bounds over-blocking and says nothing about misses.

### 3. Compute unit

Product (battery against delay).

**Recommended:** Neural Engine, on battery and mains. It costs about half the energy of the GPU, and
three tiles of a 16:10 frame take about 0.22 s of the 0.5 s cadence. The GPU is three times faster.
The rewritten attention layout (`fp16-ane`, 58 ms) costs the same energy and needs custom model code,
so it is not used.

### 4. Runtime split

Architecture: cross-platform, and hard to reverse once personalisation data exists.

**Recommended:** macOS runs Core ML, called from `packages/image-sandbox` in Rust behind a `coreml`
feature; other desktop builds keep ONNX Runtime. Preprocessing, gating and verdict stay in one
crate, the FFI shape does not change, and the daemon and the proxy share the backend. Android is
not given this model.

Rejected: ONNX Runtime with the CoreML provider on the Mac (about three times slower on the GPU,
with a slow first load); Core ML called from Swift (needs a callback across the FFI for the same
result, and does not serve the proxy, which is a Rust process).

What this gives up: [learning-from-feedback.md](learning-from-feedback.md) has one head shared by
Android and desktop over one frozen backbone. With this model on desktop only, their embeddings
differ and no head weights transfer. The recommendation is to keep that plan for Android and decide
desktop personalisation later.

### 5. Undocumented training data

Legal. [image-corpus-custody.md](image-corpus-custody.md) asks to prefer checkpoints with documented
adult-only sourcing. This one documents no sourcing at all. Holding the weights is not holding the
images, but the diligence limit recorded there applies in full.

**Recommended:** accept it knowingly and record it here; optionally ask Freepik for the source of the
training set before a public release. This is not legal advice.

## Decided as implementation

- **Artifact.** Converted at build time from the pinned revision and file hashes by a locked script,
  compiled with `coremlcompiler`, and sealed in the bundle's `Resources`. Nothing is downloaded at
  runtime, and no weights enter git. The build machine needs Apple silicon, Xcode, `uv` and network
  access. The bundle grows by about 165 MB.
- **Attribution.** The MIT notices for Freepik and EVA ship beside the model in the bundle.
- **Geometry.** The existing tile-max rule at 448: shorter side to 448, half-overlapping windows,
  maximum per score. A near-square picture is one tile, which is the model's own squash to within
  its aspect ratio; a 1512 x 982 frame is three. The 96 px size floor is carried over unmeasured.
- **Model load failure** leaves image scanning off and says so, as today.
- **Pass count.** With scan gating (`docs/decisions/scan-gating.md`, approved and not yet on `master`), a changed screen needs many passes (its plan
  reports a median of 6, a mean near 30 and a maximum over 900 on synthetic screens). At 74 ms that
  is 0.4 s, about 2 s and over a minute. Each scan therefore has a pass budget, largest regions
  first; the rest stay queued and are never recorded as scored.

## Platforms and the proxy

- **macOS screen.** The only route this plan connects.
- **macOS HTTPS proxy.** The daemon passes it no image model today, and this plan does not. It would
  also run as a root daemon, where Core ML on the GPU or Neural Engine has not been tried.
- **Windows.** No screen capture exists. The proxy could load an ONNX export (358 MB fp32, 179 MB
  fp16); speed on Windows hardware is unmeasured, and the fp32 CPU figure above is 332 ms per tile
  on an M5.
- **Android.** Out of scope. The model is 87 M parameters and about 107 GMACs per tile; it was not
  tried on a phone.
- **MVP and release wording.** Images stay outside the MVP ([mvp-scope.md](mvp-scope.md)), and no
  release claims them until a block has been observed.

## What a red-team found

Bypass, mission intent, and legal and privacy lenses, in one pass by the drafting agent, not by
independent reviewers.

- A page of many textured thumbnails delays the pass over a small explicit one, because of the pass
  budget. Largest-first ordering does not help a small picture.
- A load or inference failure allows the screen. The status line shows a load failure; a failure at
  inference shows only as a missing score.
- The first Neural Engine load took 6.9 s, during which nothing is scanned.
- `warn` lets the user continue, so `low` content is flagged and not stopped.
- Thresholds in environment variables can be raised to 1 by the user; the sealed manifest closes
  that for release builds.
- No pixels or tensors are written. Core ML may cache a device-specific form of the model on disk;
  what it writes was not inspected.

## What this does not cover

- Recall on explicit content, drawn or photographic: inherited from the publisher, never measured.
- Over-blocking on real screens: unmeasured.
- Chips other than the M5, and Intel Macs.
- Image scanning in the proxy, Windows capture, Android.
