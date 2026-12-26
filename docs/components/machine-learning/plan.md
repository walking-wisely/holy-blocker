# Machine Learning Pipeline — Implementation Plan

The threshold-choosing _method_ (miss-rate budget, not accuracy; ranking metrics for model
comparison; a threshold is model-and-geometry-specific with no built-in default) is
recorded in
[decisions/classifier-operating-point.md](../../decisions/classifier-operating-point.md).
That document no longer carries specific measured numbers or model/checkpoint names — they
came from the same local, never-merged fine-tuning pipeline described (and removed) below,
and were scrubbed for the same reason.

The classification strategy and model gating rationale live in [../content-classification.md](../../architecture/content-classification.md).

## Decided: no corpus of real explicit imagery, ever, in any form

A prior local (never pushed) pipeline fine-tuned against a gated real-imagery corpus —
downloaded via `HF_TOKEN`, decoded in memory, immediately reduced to cached feature
vectors so raw images touched disk only inside one extraction pass. That was already
more careful than "just keep a folder of images", and it still produced a real near-miss:
a `.gitignore` anchoring bug once left 58 MB of feature vectors derived from that corpus
sitting as ordinary untracked files, one `git add -A` away from being committed (full
account in this repo's PR/commit history for context, not reproduced here).

**As of 2026-08-07, this project holds no explicit corpus and will not acquire one again
— not on disk, not gitignored, not as cached feature vectors, not transiently in memory.**
Recall (does the classifier still catch explicit content) therefore cannot be
self-measured against a held-out positive set the way `false-positive rate` is measured
against `synthetic-ui`/`real-world-macbook` below. Whatever validates recall going
forward has to work without this project ever taking custody of the material.

**The no-custody approach is now chosen (2026-09-19)**, in
[decisions/learning-from-feedback.md](../../decisions/learning-from-feedback.md)'s
Evaluation section: Confidence-Based Performance Estimation off the deployed model's own
score stream, third-party vendor benchmarks cited as reference only, and a release gate
built from a cross-style specificity regression suite (legally-clean imagery: classical
art nudity, licensed swimwear/lingerie stock, safe-for-work anime, breastfeeding/medical,
the bed-photo case) plus a dogfood-only shadow-mode comparison — never fleet-wide dual
inference. That same section also records why holding _any_ explicit benchmark, even
privately and out of this repo, is foreclosed for this project specifically (a
jurisdictional constraint, not just a preference), and why domain-blocklist coverage
means the residual distribution this classifier has to catch is now narrow enough that
live-usage signal converges slowly by construction — read that section before proposing
a new eval mechanism here.

This document is otherwise the build plan for what exists today: the baseline evaluation
harness. It does not describe a fine-tuning pipeline — none is planned while the decision
above holds.

## Baseline evaluation (v0)

**Done**, on `machine-learning/` as it exists on this branch. Uses
[`Falconsai/nsfw_image_detection`](https://huggingface.co/Falconsai/nsfw_image_detection)
(ViT-base, Apache-2.0, `id2label = {0: "normal", 1: "nsfw"}`), downloaded from Hugging Face
on the first evaluation run rather than shipped as weights in this package, exactly as
published — no fine-tuning — and measures its false-positive behavior on **rendered UI / text-heavy
screenshots**, a distribution no model or geometry this project has shipped has been
measured against. Per [classifier-operating-point.md](../../decisions/classifier-operating-point.md)'s
"a threshold belongs to a model _and_ a geometry" rule, **the numbers below describe a
different model under a different geometry** — this classifier's own published
whole-image resize, not `packages/image-sandbox`'s tile-max — and are not comparable to
`image-sandbox`'s configured threshold.

- `model.py` — loads the pretrained classifier; resolves the NSFW class index from the
  model's own `id2label` rather than hardcoding it (a silent label-order flip would
  otherwise score every image backwards with no error anywhere, the same failure mode
  `packages/image-sandbox`'s pinned `BINARY_LABELS` guards against).
- `synth_ui.py` — a fully synthetic generator for the benign corpus (code editors, chat,
  documents, terminals, spreadsheets, forms; common desktop/phone resolutions; light/dark
  themes). No captured screen content, no third-party imagery.
- `corpus.py` — loads a labeled-by-directory corpus from a gitignored local path; raises
  loudly rather than silently scoring zero images if the path is missing.
- `eval.py` — pure: score distribution (mean/median/p90/p95/p99) plus a threshold sweep,
  plus (when the caller supplies labels, as `evaluate_corpus` does) the top-N
  highest-scoring filenames in `report()`, so a tail statistic is never an unexplainable
  number — see the README's "top 10 highest-scoring items" for what this actually found.
  No single threshold is picked — this model has no measured operating point yet.
- `scripts/run_baseline_eval.py` — generates the corpus if needed and runs the eval.
- 32 tests, all deterministic (no torch/transformers, no network, no model download, no real
  corpus needed to run) — most are pure-logic, and the synthetic UI tests additionally use
  Pillow and write to a temp directory on disk.

**Measured** (300 synthetic images, seed 0; reproduced at seed 1, max drift 1.34pp per
threshold — see `machine-learning/README.md` for the full second-seed sweep): mean score
0.052, median 0.002 — most rendered UI scores very low — but the tail is real: p95 =
0.31, p99 = 0.63 (the 4th-highest of 300 scores), max = 0.77 (a single image). False-
positive rate by candidate threshold: 14.3% @ 0.10, 9.7% @ 0.20, 6.0% @ 0.30, 2.3% @
0.50, 0.7% @ 0.70 (**2 of 300 images** — at n=300 the tail thresholds are a handful of
samples wide and should not be read as precise). No threshold is chosen here; this is a
first data point on an off-the-shelf model, under its own preprocessing, against a fully
synthetic corpus containing no photographic or illustrated content — the two biggest gaps
to a production number, both listed below.

**Real screenshots.** ~~a small batch of real local screenshots (never committed) would
sanity-check the synthetic set against reality~~ **Done.** A manually captured 9-image
batch (`data/eval/real-world-macbook/`, gitignored — Finder, 4 real Safari tabs,
Calculator, TextEdit, System Settings, Maps) confirms the synthetic tail is real, not a
generator artifact: `05_calculator.png` scores 0.71, in the same range as the synthetic
corpus's `document`-scene tail (max 0.77). FPR 11.1% (1 of 9) at every threshold 0.10
through 0.70, 0% at 0.90 — n=9 is too small to be a rate estimate, its job was only to
confirm the synthetic signal isn't spurious. `scripts/run_baseline_eval.py` now evaluates
both corpora in one run via `corpus.discover_corpora`, which finds whichever named
corpora exist under `data/eval/` and skips the rest with a note rather than raising,
since a real-screenshot batch (unlike the synthetic one) cannot be regenerated from code.

**What this does not cover, deliberately deferred:**

- **Geometry** — evaluated with the model's own published preprocessing (direct resize to
  224×224, mean/std 0.5), not `packages/image-sandbox`'s tile-max geometry. Building a
  faithful tile-max harness in Python is only worth it once a backbone is actually chosen
  for production.
- **Recall** — only the benign/false-positive side is measured. Recall needs a held-out
  explicit corpus, which this pipeline deliberately does not source or store (see
  `corpus.py`'s docstring), and per
  [decisions/learning-from-feedback.md](../../decisions/learning-from-feedback.md)'s
  2026-09-19 revision, no such corpus will be sourced or stored going forward either —
  see that section for what replaces it (CBPE off the live score stream, vendor
  benchmarks as reference only, and a specificity-suite release gate).
- **Fine-tuning** — considered and deliberately not attempted, not merely deferred.
  Fine-tuning against `synthetic-ui`/`real-world-macbook` would only have safe-labeled
  examples to train on, and with no held-out explicit corpus to check afterward (see
  Recall, above), a recall regression from that fine-tune would be silent — the one
  failure mode a content blocker least affords. Separately, 300 images from one
  procedural generator is a narrow enough style that fine-tuning the whole head against
  it risks learning "not this synthetic look" rather than "UI is safe", with nothing to
  catch that either. Per the decision above, this project does not hold an explicit
  corpus to validate against and is not acquiring one — any future fine-tuning needs a
  no-custody way to check recall first, not just "a validation split".

See `machine-learning/README.md` for setup and how to re-run the eval.

## Current state

Not yet built. This is the plan for a `machine-learning/` package under
`machine-learning/src/holy_blocker_ml`; nothing in it should be assumed to
exist until the modules below are implemented and their tests pass.

The intended v0 adopts open pretrained NSFW weights rather than training from
a curated corpus, which avoids taking permanent custody of explicit material —
any fine-tuning path this plan describes must read a corpus archive in memory
and delete it afterwards rather than persisting it to disk.

## What to add

### `dataset.py`

```
src/holy_blocker_ml/dataset.py
```

Loads images from a local directory tree where each subdirectory name is a label. Mirrors the standard PyTorch `ImageFolder` contract but keeps the implementation explicit so augmentation policy is easy to read and change.

Expected data layout (gitignored — private assets):

```
data/train/<label>/<image>
data/val/<label>/<image>
```

Key signatures:

```python
class LocalImageDataset(Dataset):
    def __init__(self, root: Path, image_size: int, augment: bool) -> None: ...
    def __len__(self) -> int: ...
    def __getitem__(self, idx: int) -> tuple[Tensor, int]: ...

def load_dataset(root: Path, image_size: int, augment: bool) -> DataLoader:
    """Return a DataLoader over LocalImageDataset.

    Training transforms: random horizontal flip, random resized crop, color jitter.
    Validation transforms: resize then center crop only.
    """
```

Tests use `tmp_path` fixtures with small synthetic PNG images so real data is never required in CI.

### `eval.py`

```
src/holy_blocker_ml/eval.py
```

Pure evaluation function — no file I/O. Receives a model and a loader, returns a structured result.

```python
@dataclass
class EvalResult:
    accuracy: float
    per_class_precision: dict[int, float]
    per_class_recall: dict[int, float]
    confusion_matrix: list[list[int]]

def evaluate(model: nn.Module, loader: DataLoader) -> EvalResult:
    """Run inference over loader and return metrics. Sets model to eval mode."""

def report(result: EvalResult) -> str:
    """Return a human-readable summary of an EvalResult."""
```

### `export_tflite.py`

```
src/holy_blocker_ml/export_tflite.py
```

Converts a PyTorch checkpoint to a TFLite flatbuffer for Android (ONNX Runtime handles Windows).

**The conversion path was revised after a toolchain review (2026-07-18).** The
original `torch → ONNX → TF SavedModel → TFLite` route is a dead end: it depends on
`onnx-tf`, whose README carries an explicit deprecation notice and whose last release
was 1.10.0 in March 2022. Current guidance:

- **Primary: `litert-torch`** — Google's supported PyTorch→LiteRT converter, formerly
  named `ai-edge-torch` (the GitHub repo now redirects; the import is `litert_torch`).
  Converts directly from a `torch.nn.Module`, no ONNX hop. Converter status is Beta.
- **Fallback: `onnx2tf`** (PINTO0309) — actively maintained, converts ONNX → LiteRT
  directly and handles the NCHW→NHWC transposition that the old path got wrong.
- **Do not use `onnx-tf`.**

`litert-torch` does _not_ require a full `tensorflow` install — it brings its own
runtime stack (`ai-edge-litert`, `litert-converter`, `ai-edge-quantizer`). The
`tensorflow` dependency in `pyproject.toml` should be dropped when this module lands.

Constraints to check before starting — these bound the whole dev environment:

| Constraint             | Value                      | Status                                            |
| ---------------------- | -------------------------- | ------------------------------------------------- |
| `litert-torch` version | 0.9.1 (2026-05-19)         |                                                   |
| Python                 | `>=3.10, <3.14`            | Verified — 3.13.14 works; 3.14 is out of range    |
| torch                  | `>=2.4.0, <2.13.0`         | Verified — resolves to torch 2.12.1               |
| Platform               | Linux only per repo README | **Contradicted — conversion runs on macOS arm64** |

The `.tflite` file extension and format are unchanged by the LiteRT rename.

#### Conversion smoke test (run 2026-07-18, macOS arm64, Python 3.13.14)

Converting `mobilenet_v3_small` with a 2-class head — the exact shape
`model.create_classifier()` produces — **succeeds**, which settles the open question
about `hardswish` and squeeze-and-excite op support:

| Measure                           | Result                                                                       |
| --------------------------------- | ---------------------------------------------------------------------------- |
| Conversion                        | Succeeds in ~11 s                                                            |
| Artifact size (fp32, unquantized) | **6.19 MB** — inside the 15 MB `max_model_mb` budget before any quantization |
| Compute                           | 112.7 M arithmetic ops / 56.4 M MACs                                         |
| Numerical fidelity vs torch       | max abs logit difference **4.5e-7**                                          |

Two practical notes for whoever writes `export_tflite.py`: the README's Linux-only
claim did not hold — the macOS arm64 wheels install and convert correctly, so no
Docker is required for conversion. And the runtime emits `FutureWarning`s from
`litert_torch/_convert/signature.py` about deprecated `treespec.children_specs`;
these are internal to the library and harmless.

#### CLIP attention-pool smoke test (same run)

A candidate long-run backbone is `TinyCLIP-ResNet-30M-Text-29M-LAION400M` (MIT). Its
vision tower is a CLIP `ModifiedResNet` — conv layers, which the MobileNetV3 test
already covers, plus **one** `AttentionPool2d` block at the end over a fixed 7×7+1
token grid. That attention block was the only unverified op risk, so it was tested in
isolation (module rebuilt to the checkpoint's shapes, random weights, static input —
convertibility depends on ops, not weights):

| Measure                                                     | Result                        |
| ----------------------------------------------------------- | ----------------------------- |
| Conversion of `AttentionPool2d(1792 → 1024, 7×7, 28 heads)` | **Succeeds in ~1.3 s**        |
| Output shape                                                | `(1, 1024)` as expected       |
| Numerical fidelity vs torch                                 | max abs difference **2.0e-7** |

So `F.multi_head_attention_forward` converts through `litert-torch` at a static shape.
Note the attention pool alone is ~11.5 M parameters — roughly a third of the 29.6 M
vision tower — so the documented fallback of dropping it for global-average pooling
(the `timm/resnet50_clip_gap.openai` pattern) would also shrink the artifact
substantially, at some cost in embedding quality.

**Still untested:** the full assembled ResNet tower, and int8 quantization, which has
an [open crash report](https://github.com/google-ai-edge/litert-torch/issues/150) when
a representative dataset is passed. Both probes above were fp32.

#### Export contract (decided)

Whatever backbone is chosen, `export_tflite.py` must export the **backbone only**,
terminating at the embedding. Classification stays outside the graph — see the runtime
findings recorded in
[../../decisions/learning-from-feedback.md](../../decisions/learning-from-feedback.md#on-device-runtime-and-where-the-head-lives-decided-2026-07-18),
and [classifier-head/plan.md](../classifier-head/plan.md) for the crate that consumes the
embedding.
Baking the head into the `.tflite` would forfeit the ability to retarget the runtime
later, and would break the on-device training design. The quantization recipe must be
pinned and the embedding dtype/scale treated as a versioned interface: an int8
backbone's scale and zero-point become part of the head's input contract, so a silent
re-export would invalidate every fine-tuned head in the field.

**Where "the embedding" is: after the Hardswish.** For `mobilenet_v3_small` the cut is
`classifier[1]`, so the exported graph emits the **1024-d** penultimate activation and
the head is the single remaining affine layer, `Linear(1024 → 2)` — 2,050 parameters,
8.2 KB in f32. (For MobileNetV3-Large, which is **not adopted**, the same cut gives
1280-d and `Linear(1280 → 2)`.) This is deliberately **not** `BackboneFeatures`, which
stops at `avgpool` and emits `BACKBONE_FEATURE_DIM = 576`: cutting there would make the
head the entire `classifier` block, 592,898 parameters and 2.37 MB. The trade-off, the
rejected option and the consequences for cached 576-d feature artifacts are argued in
[classifier-head/plan.md § Where the backbone ends and the head begins](../classifier-head/plan.md#where-the-backbone-ends-and-the-head-begins-decided).

**Status: decided, not implemented.** `export_tflite.py` today converts
`create_classifier(...)` — the whole model, head included — so the artifact it produces
emits logits, not an embedding, and nothing writes a head-weights file. Two pieces of
work are outstanding, and they belong together because the second is only valid against
the first:

1. **`holy_blocker_ml/embedding.py`** — a `PenultimateEmbedding` module (up to and
   including `classifier[1]`), plus an `--embedding-only` path through
   `export_tflite.py` producing `data/models/baseline-v0-embedding.tflite` and a sidecar
   `.json` carrying `backbone_id`, `embedding_dim`, `arch`, `cut` and `sha256`. The
   `backbone_id` must be **derived from the exported artifact's bytes**, so a silent
   re-export cannot keep the old identity — that string is what the Rust head compares
   against before it agrees to score. The existing whole-model export **stays**;
   `packages/image-sandbox` consumes a logits-emitting ONNX graph and is unaffected.
2. **`holy_blocker_ml/export_head.py`** with a `holy-blocker-export-head` console script,
   writing `model.classifier[-1]`'s weight and bias into the versioned binary format
   specified in
   [classifier-head/plan.md § `weights`](../classifier-head/plan.md#2-weights--provisioning-and-persistence).
   `nn.Linear.weight` is `[out_features, in_features]` and the format is row-major
   `[classes, embedding_dim]`, so the export is `.numpy().astype("<f4").tobytes()` with
   no transpose. Target artifact `data/models/baseline-v0.head`.

Both artifacts should be produced by a single run computing the identity once; emitting
them separately is how they get out of sync.

Reference documents:

- [litert-torch repository](https://github.com/google-ai-edge/litert-torch)
- [Convert PyTorch to LiteRT](https://developers.google.com/edge/litert/models/convert_pytorch)
- [LiteRT for Android](https://developers.google.com/edge/litert/android)
- [ai-edge-quantizer](https://github.com/google-ai-edge/ai-edge-quantizer)
- [onnx2tf](https://github.com/PINTO0309/onnx2tf) (fallback path)

```python
def export_tflite(
    checkpoint_path: Path,
    output_path: Path,
    config: TrainingConfig,
) -> Path:
    """Convert checkpoint to TFLite via litert_torch.convert().

    Applies dynamic range quantization for the first export.
    Int8 static quantization requires a calibration dataset and is not done here.
    Target artifact: data/models/baseline-v0.tflite
    """
```

MobileNetV3 op support (`hardswish`, squeeze-and-excite) through this converter is
**unverified** — the review found no evidence either way. Both decompose into Core
ATen primitives the converter targets, so it is expected to work, but treat a
conversion smoke test as a required first step rather than a formality. If conversion
fails, `litert-torch` ships a `find_culprits` tool that bisects the graph to the
offending op.

### `corpus.py` and `gate.py`

The false-positive / false-negative measurement harness. Both corpora are single-class
by construction, so no per-file labels exist on disk — the label comes from the corpus
kind, and one computation (the rate of explicit predictions) reads as the
false-positive rate on a benign corpus and as recall on an explicit one.

```python
class CorpusKind(Enum):        # BENIGN -> false_positive_rate, EXPLICIT -> recall
class CorpusSpec:              # name, root, kind
class CorpusMeasurement:       # name, kind, item_count, value, metric_name

def load_corpus(spec, image_size, batch_size) -> DataLoader
def explicit_prediction_rate(model, loader) -> float
def measure_corpus(model, spec, image_size, batch_size) -> CorpusMeasurement
```

`gate.py` implements the release rule from
[../../decisions/learning-from-feedback.md](../../decisions/learning-from-feedback.md):
recall regression is CRITICAL and rolls back; failure to improve the false-positive
rate is a WARNING only. A false-positive win can never buy a recall regression — the
corruptible metric has no authority over the guarded one.

```python
class MetricSnapshot:          # recall, false_positive_rate
class GuardrailThresholds:     # max_recall_drop, min_false_positive_improvement
class GateSeverity(Enum):      # OK, WARNING, CRITICAL

def check_guardrail(baseline, candidate, thresholds=None) -> GateResult
```

**Corpus data never enters the repo.** `CorpusSpec.root` points at a gitignored local
path; `load_corpus` raises a `FileNotFoundError` that says so. Tests exercise the
plumbing with synthetic noise images only.

### `synth_composite.py` and `transport.py` — the screen-path measurement

**Planned 2026-08-08, and the next thing to build in this package.** It is the Stage 0 of
[image-sandbox's screen path](../image-sandbox/plan.md#the-screen-path), and everything downstream
of it waits on the numbers it produces.

#### Why this exists

[classifier-operating-point.md](../../decisions/classifier-operating-point.md) records that the
screen path operates outside every measurement this project has, and the macOS daemon has since
shipped a classifier onto real frames anyway. The gap cannot be closed the obvious way —
[image-corpus-custody.md](../../decisions/image-corpus-custody.md) forbids acquiring a corpus of
explicit screen frames, and nothing else would do.

What can be measured instead is the **transport shift**: what the pipeline's _geometry_ does to a
score, independent of content.

```
shift(X) = s(X) - s(pipeline(X))
```

where `s` is the classifier under its own published preprocessing and `pipeline` is
composite-into-UI → capture-geometry → `check_raw`. Because crop, scale, composite and overlay are
**content-blind** — they do the same thing to a photo of a dog as to anything else — a shift
measured on benign imagery describes what the pipeline does to any image, including ones this
project cannot hold. If the shift is near zero, the checkpoint's published operating point
transfers to the screen path; if it is not, the size of it is the quantified loss.

This is a **paired** design, and that is load-bearing twice over: it licenses the transfer
argument, and it cancels photo-source bias, since a source's quirks sit in both terms and subtract
out.

#### `synth_composite.py` — the corpus is a compositor, not a download

Reuses `synth_ui.py`'s pattern exactly: a pure, Pillow-free `plan_*` function that is
deterministic in `(count, seed)`, a separate renderer, and a `manifest.json` so a stale run is
detectable.

```python
@dataclass(frozen=True)
class OverlaySpec:                 # style, coverage, opacity, font, colour, scrim
@dataclass(frozen=True)
class CompositeSpec:
    background: BackgroundKind     # "synthetic_ui" | "own_screen"
    inset: InsetKind               # "photo" | "flat_panel"   <- the keep/discard label
    inset_rect: Rect               # ground truth for any future region proposal
    overlay: OverlaySpec
    seed: int

def plan_composites(count: int, seed: int) -> list[CompositeSpec]: ...
def render_composite(spec: CompositeSpec, photos: PhotoPool) -> Image: ...
```

Every label falls out of the spec — where the picture is, whether it is one, and how much text
covers it. No human annotation, nothing to review, nothing explicit anywhere near it.

**Overlay styles are generated, not sourced.** The overlays that matter here — a caption bar with a
dark scrim, burned-in subtitles, a corner watermark, meme text, a timestamp pill, play-button
chrome — are axis-aligned and drawn by a compositor. `SynthText`'s value is perspective-warping
text onto scene geometry (a sign on a wall), which is the opposite of what is needed; borrow
`SynthTIGER`'s font/colour/opacity sampling _ranges_ and cite them, but take neither dependency.
Fonts from Google Fonts (OFL), vendored so runs reproduce.

**Photo sources**, per [image-corpus-custody.md](../../decisions/image-corpus-custody.md):
developer's camera roll first, 3D renders second, COCO `val2017` third. Mix them deliberately —
a single-source pool shares one compression signature, and the statistics under test are sensitive
to exactly that, so a result could be "can I detect JPEG" wearing the wrong label. **Report every
number sliced by photo source**; a source-specific effect then announces itself.

#### `transport.py` — the measurement

```python
@dataclass(frozen=True)
class TransportResult:             # per-cell shift distribution + n
def measure_transport(scorer, composites) -> list[TransportResult]
```

Report median and p95 of the shift, sliced by **inset scale**, **text-overlay coverage**, and
**photo source**. Improvement means the distribution collapsing toward zero, especially in the
small-inset and high-overlay cells, which is where it is expected to be worst today.

Two negative controls that must hold, or the corpus is not testing what it claims:

- a photographic inset must survive at _every_ overlay coverage level;
- a flat-UI inset under the _same_ overlays must not.

#### What this measures, and what stays an argument

| Term                            | How                                                    | Needs explicit content? | Kind            |
| ------------------------------- | ------------------------------------------------------ | ----------------------- | --------------- |
| Classifier quality on images    | inherited from the checkpoint's published eval         | someone else's          | measurement     |
| **Transport shift**             | paired, benign, above                                  | no                      | **measurement** |
| False positives on real screens | run the daemon on the developer's own screen and count | no                      | measurement     |
| Gate false-discard rate         | gated vs ungated, 1 frame in 20                        | no                      | measurement     |
| Latency                         | timer                                                  | no                      | measurement     |
| **Screen miss rate**            | inherited miss rate × measured ≈0 shift                | —                       | **argument**    |

The last row is the only inference, and it is labelled as one. Everything else is a number.

**The harness this builds on is on `master`**: `synth_ui.py`, `corpus.py` and `eval.py` landed with the baseline evaluation harness.

### `quantize.py`

```
src/holy_blocker_ml/quantize.py
```

Reduces ONNX artifact size for Windows deployment using `onnxruntime.quantization.quantize_dynamic`. Kept deliberately thin.

```python
def quantize_onnx(model_path: Path, output_path: Path) -> Path:
    """Apply dynamic range quantization to an ONNX model.

    Uses onnxruntime.quantization.quantize_dynamic with default settings.
    Returns output_path.
    """
```

### `tests/`

Add `pytest` as a dev dependency and a `[tool.pytest.ini_options]` section pointing at `tests/`.

```
tests/
  test_model.py      — create_classifier output shape for several class counts
  test_export.py     — export_onnx produces a loadable .onnx file (synthetic model, tmp_path)
  test_dataset.py    — LocalImageDataset with a tmp_path fixture containing a few dummy images
  test_eval.py       — evaluate with a trivially correct model on a two-sample synthetic dataset
```

The `pyproject.toml` additions:

```toml
[project.optional-dependencies]
test = ["pytest"]

[tool.pytest.ini_options]
testpaths = ["tests"]
```

### `bench/` — Core ML conversion and operation placement

```
machine-learning/bench/
```

Scripted, rerunnable measurement of
[Freepik/nsfw_image_detector](https://huggingface.co/Freepik/nsfw_image_detector) (EVA-02 base,
448 px, 4 classes, MIT) on Apple Silicon. It answers two questions: what fails to convert to Core
ML, and which operations Core ML would not run on the GPU or Neural Engine. It uses synthetic input
only, adopts no model and picks no threshold.

Three stages behind one entry point, `bench.py`: `fetch` (pinned revision, sha256), `convert`
(mlprogram, fp32 and fp16, fused and decomposed attention, sanity parity against PyTorch CPU fp32),
`ops` (`MLComputePlan` for `CPU_AND_GPU` and `CPU_AND_NE`). Each invocation writes its own results
folder with a manifest and raw JSON; the summary is generated from those files. Commands are in
[the bench README](../../../machine-learning/bench/README.md). The environment is locked separately
from this package's `pyproject.toml`, which leaves torch unpinned.

A fourth stage, `latency`, times `predict` per variant and compute unit, compares probabilities with
the PyTorch fp32 reference, and estimates DRAM traffic per predict from the private libIOReport
bandwidth histograms. It has not been run end to end. Two further stages, run only by name, measure
power: `power` (chip rails through `powermetrics`) and `battery` (whole machine). Findings and next
steps are in [inference-optimization.md](inference-optimization.md).

`MLComputePlan` is a prediction.

**Observed** in
[run `20261225T163607Z-da414f2`](../../../machine-learning/bench/results/20261225T163607Z-da414f2/summary.md):
all four variants convert. The plan puts every non-constant operation of both fp16 variants on the
accelerator under `CPU_AND_GPU` and `CPU_AND_NE`, and of both fp32 variants on the GPU. It reports no
non-constant fp32 operation as supported on the Neural Engine.

#### Reference documents

- [Freepik/nsfw_image_detector](https://huggingface.co/Freepik/nsfw_image_detector)
- [coremltools: PyTorch conversion workflow](https://apple.github.io/coremltools/docs-guides/source/convert-pytorch-workflow.html)
- [coremltools: typed execution](https://apple.github.io/coremltools/docs-guides/source/typed-execution.html)
- [Apple: MLComputePlan](https://developer.apple.com/documentation/coreml/mlcomputeplan-1w21n)
- [EVA-02 paper](https://arxiv.org/abs/2303.11331)

#### Assumption audit

Run 2026-12-25 on an Apple M5, macOS 27.2.1, coremltools 9.0, torch 2.7.0.

| Claim                                                             | Falsifier                                                     | Observed                                                                                                                                               | Verdict                                                        |
| ----------------------------------------------------------------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------- |
| Revision `15b8547` holds the weights the bench pins               | HF `tree/<revision>` API against `shasum -a 256` of the files | LFS oid `024a9d48…` equals the local `model.safetensors`; `config.json` `39f53e86…`                                                                    | **TRUE**                                                       |
| The checkpoint loads strictly into timm `eva02_base_patch14_448`  | `load_state_dict(strict=True)` after stripping `timm_model.`  | loads; tensors are stored as bfloat16                                                                                                                  | **TRUE**                                                       |
| coremltools 9.0 converts the traced model                         | `ct.convert` of the trace                                     | NumPy 2.5.5: `TypeError: only 0-dimensional arrays can be converted to Python scalars` on an `int` op. NumPy 2.3.5: converts, fused attention included | **FALSE** with current NumPy, **TRUE** with the lock below 2.4 |
| `MLComputePlan` reports devices and cost per operation on this OS | plan of a three-op model                                      | preferred, supported and weight for each op; none for `const`                                                                                          | **TRUE**                                                       |
| `compute_units` restricts what the plan reports                   | same model, both units                                        | `CPU_AND_GPU` never lists the Neural Engine, `CPU_AND_NE` never the GPU                                                                                | **TRUE**                                                       |
| Plan operations can be traced back to torch modules               | join plan output names with the converter's MIL program       | 585 of 585 names match, with module class scopes                                                                                                       | **TRUE**, through the private `_mil_program`                   |
| libIOReport exposes DRAM byte counters on this M5                 | list its channels                                             | none found; `PMP` / `DCS BW` holds 32-bucket bandwidth histograms for `AGX`, `ANE0` and `AMCC`                                                         | **FALSE**                                                      |
| A unit's histogram samples at the memory controller's rate        | sample counts over 1 s, mostly idle                           | `AMCC` 4801, `AGX` 918, `ANE0` 0; under load not observed                                                                                              | **FALSE** when idle                                            |

### `bench/android/` — LiteRT conversion and device bench

```
machine-learning/bench/android/
```

The same model on Android. `android.py` has four stages: `fetch` (weights and LiteRT 2.5.0 binaries,
sha256), `convert` (litert-torch 0.12.0, fp32 and fp16 weights, parity on the LiteRT CPU
interpreter), `host` (PyTorch CPU against LiteRT CPU on the Mac) and `run` (`benchmark_model` and
`run_model` on a device named by serial: CPU, GPU at both precisions, NPU where a runtime exists).
The environment is locked separately. Commands, phone settings and the battery method are in
[its README](../../../machine-learning/bench/android/README.md).

An emulator run records no timing. It stands for model load, delegate refusals and process memory,
on an OpenGL delegate where a phone normally uses OpenCL.

#### Reference documents

- [litert-torch](https://github.com/google-ai-edge/litert-torch)
- [LiteRT benchmark tool](https://developers.google.com/edge/litert/next/benchmark)
- [LiteRT NPU acceleration](https://developers.google.com/edge/litert/next/npu)
- [benchmark_model and run_model sources, v2.5.0](https://github.com/google-ai-edge/LiteRT/tree/v2.5.0/litert/tools)

#### Assumption audit

Run 2026-12-25 on an Apple M5, litert-torch 0.12.0, LiteRT 2.5.0, torch 2.12.1, and an Android 16
arm64 emulator.

| Claim | Falsifier | Observed | Verdict |
| --- | --- | --- | --- |
| litert-torch converts the model from the `torch.nn.Module` | `litert_torch.convert` on the pinned weights | all variants convert; a constant built with `torch.eye` and `kron` exports as `STABLEHLO_IOTA`, which the interpreter cannot load | **TRUE** |
| `benchmark_model` 2.5.0 runs from `adb shell` without an app | push and run on the emulator | runs on CPU and GPU | **TRUE** on the emulator |
| The GPU delegate takes the model as converted | partition report of `fp16-fused` | 91 of 1299 nodes; rank-5 RoPE and attention shapes refused | **FALSE** |
| Without rank-5 tensors it takes the whole model | partition report of `fp16-rank4` | 1156 of 1156 nodes | **TRUE** on the emulator |
| A delegated model returns the CPU's output | `run_model` output against PyTorch | NaN at fp16 GPU precision, from a LayerNorm square that overflows | **FALSE** as converted on the emulator, not observed on a phone |
| TensorFlow's GPU compatibility analyzer predicts the refusals | `Analyzer(gpu_compatibility=True)` 2.22.1 on `fp32-fused` | reports compatible | **FALSE** |
| `benchmark_model` reports peak memory | its memory block | "Peak memory usage not available"; `run_model` prints `VmHWM` | **FALSE** |

## Implementation order

## Implementation order

1. Add `pytest` to `pyproject.toml` `[project.optional-dependencies]` as `test = ["pytest"]`; add `[tool.pytest.ini_options]` pointing at `tests/`.
  <!-- step: machine-learning.pytest-config -->
2. `dataset.py` — implement `LocalImageDataset` and `load_dataset`; write `tests/test_dataset.py` with synthetic images using `tmp_path`.
  <!-- step: machine-learning.dataset -->
3. `eval.py` — implement `evaluate` and `report`; write `tests/test_eval.py` with a trivially correct model on a two-label synthetic loader.
  <!-- step: machine-learning.eval -->
4. Wire `dataset.py` and `eval.py` into `train.py` — replace the placeholder training loop with a real epoch loop over `load_dataset`, a validation call to `evaluate` after each epoch, and progress printing via `report`.
  <!-- step: machine-learning.train-wiring -->
5. `quantize.py` — implement `quantize_onnx`; extend `tests/test_export.py` to verify the quantized model loads and has a smaller file size than the original.
  <!-- step: machine-learning.quantize -->
6. `export_tflite.py` — implement TFLite export; add `tests/test_export.py` coverage for the TFLite path using a tiny synthetic model.
  <!-- step: machine-learning.export-tflite -->
7. ~~`bench/` — Core ML conversion and operation placement for Freepik/nsfw_image_detector.~~ **Done.**
  <!-- step: machine-learning.bench-ops -->
8. `bench/` — attention one head at a time in Apple's layout, as an `fp16-ane` variant, with time and
   memory traffic per variant.
  <!-- step: machine-learning.bench-ane -->
9. `bench/android/` — LiteRT conversion and Android device bench.
  <!-- step: machine-learning.bench-android -->

7. ~~A locked script that fetches the pinned Freepik revision, checks every file hash, converts it to
   the fp16 Core ML model, compares its probabilities with PyTorch on a synthetic input, fails above a
   stated tolerance, and writes the model and both MIT notices under `data/models/`. It reuses
   `machine-learning/bench`. Decision:
   [freepik-image-model](../../decisions/freepik-image-model.md).~~ **Done.**
   `machine-learning/bench/export.py`, tolerance 0.01 in probability, measured 0.00054.
  <!-- step: machine-learning.export-freepik -->

## Notes for whoever builds this

TFLite conversion should go through `litert-torch` (the renamed successor to
`ai-edge-torch`), converting a torch `ExportedProgram` straight to a LiteRT
flatbuffer, rather than `torch → ONNX → TF SavedModel → TFLite`: that route
needs a full `tensorflow` install purely as a conversion middleman, and
`tensorflow` publishes no wheel for current Python builds. `litert-torch`
depends on `torchao`, which does not import on Python 3.14, so the package
should declare `requires-python = ">=3.11,<3.14"`. Static int8 quantization on
the TFLite path needs a calibration dataset (see "What this does not cover")
and can wait; ONNX dynamic quantization for Windows does not need one and
should be implemented first. `torch>=2.9`'s default dynamo ONNX exporter has
been unreliable for MobileNetV3-shaped classifier heads in adjacent work in
this repository — check whether the legacy exporter (`dynamo=False`) is still
needed before relying on the dynamo path.

## Next steps

1. **The screen-path transport measurement** — `synth_composite.py` + `transport.py` above. This is
   the highest-value next step in this package: it is the baseline for every claim about the macOS
   daemon's image path, it needs only benign imagery, and it splits the live-observed failures into
   geometry (fixable and measurable here) versus concept (needs a second expert, unmeasurable
   here). Run it against the pipeline as it exists **before** changing anything.
2. **Sourcing rules are now a decision, not a judgement call** — see
   [image-corpus-custody.md](../../decisions/image-corpus-custody.md). It supersedes the
   "read a corpus archive in memory and delete it afterwards" allowance for corpora of _unknown_
   provenance: no third-party imagery is ingested at all.

## What this does not cover

- Federated learning, server aggregation, or any cloud components. This pipeline stays
  strictly local and self-contained. The head that federated learning would train is
  described above as a design direction only; the crate it belongs in is planned as
  [classifier-head](../classifier-head/plan.md), not here, and any network path must be opt-in and off by default per the
  local-first rule in AGENTS.md.
- Sourcing or curating training data. The `data/` directory is gitignored; data curation is a separate out-of-repo process.
- Text NLP model training. Text classification is handled deterministically by `packages/text-policy`; see [../content-classification.md](../../architecture/content-classification.md) (§ When To Add ML) for the gating rationale.
- Export/quantization tooling (ONNX, TFLite, int8) — belonged to the removed fine-tuning
  pipeline above and is not part of the baseline evaluation harness this document now
  describes.
