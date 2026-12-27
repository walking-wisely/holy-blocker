# Image Sandbox — Implementation Plan

The design rationale and pipeline context live in [network-pipeline.md](../../architecture/network-pipeline.md) (Phase 4) and [content-classification.md](../../architecture/content-classification.md) (image classifier strategy).
This document is the build plan: what modules to add, in what order, and what each one is responsible for.

## Current state

**v0 is built and wired.** `packages/image-sandbox/` exists as a Rust library crate and
`mitm-proxy` calls it at the Phase 4 hook. Verified live: an HTTPS PNG fetched through the
tunnel returns `403 Blocked` at `--image-threshold 0` and 200 at `1`.

**This crate is the Windows/desktop half of a deliberate per-platform split, and is not the
Android path.** The runtime decision recorded in
[learning-from-feedback.md](../../decisions/learning-from-feedback.md#on-device-runtime-and-where-the-head-lives-decided-2026-07-18)
is LiteRT on Android, ONNX Runtime here, and the head — the part after the embedding — hand-written
in Rust behind UniFFI and shared by both (see [classifier-head/plan.md](../classifier-head/plan.md)).
Wiring `apps/mobile` to this crate would collapse that split; `ort` also ships no prebuilt runtime
for two of the three Android ABIs the app targets, measured 2026-07-26. When the head crate lands,
`classifier.rs` should hand its score contract over rather than keep a second copy of it.

What shipped, and how it differs from the order below:

- **ONNX first, hashing deferred.** The plan builds pHash and the SQLite blocklist before the
  model. No hash database exists or can be populated in-repo — the plan itself calls curation
  an out-of-repo operation — so that path blocks nothing on day one. It is a cache in front of
  the model, not a prerequisite for it. `hash.rs` and `db.rs` are still unbuilt.
- **`preprocess.rs` replaced the transform this plan specified.** See the correction below.
- **`classifier.rs`, not `onnx.rs`**, and it exposes the score rather than a label, because the
  threshold comparison belongs to the caller.

### Correction: the preprocessing in this plan was wrong

Sections 3 and 4 below say to "resize to 224×224 (bilinear)". That is a squash, and it matches
neither the training nor the evaluation transform. The model was evaluated under
`dataset.build_transform(224, augment=False)`:

```
Resize(int(224 * 1.14))   # shorter side to 255, aspect preserved
CenterCrop(224)
ToTensor(); Normalize(IMAGENET_MEAN, IMAGENET_STD)
```

`torchvision.transforms.Resize` with a scalar resizes the **shorter** side. Every number in
the published results (that record was removed from the repo — see [machine-learning/plan.md](../machine-learning/plan.md)) was measured under that pipeline, so a squash
would mean the published accuracy describes something other than what ships.

`tests/parity.rs` guards this against a torchvision-generated fixture, and it immediately caught
a second-order version of the same class of bug: torchvision's `CenterCrop` computes
`int(round((extent - crop) / 2.0))`, rounding a half-pixel offset **up**, where the obvious Rust
integer division truncates. That one-pixel shift moved the tensor mean by 0.0085 — systematic,
not noise, and invisible to any test that only checks Rust against itself.

### Correction, part two: the centre crop is not what ships either

The deployed geometry is **tile-max**, not the centre crop described above. The
input-handling experiment (record removed from the repo — see [machine-learning/plan.md](../machine-learning/plan.md)) measured four
candidates against off-centre composites and the centre crop lost badly: it caught **41%** of
explicit content where tiling caught **62%** at each arm's own calibrated threshold, because it
discards ~23% of a wide image and explicit content in the side of a banner is simply never seen.
Tiling costs nothing on ordinary imagery — a near-square image yields exactly one tile, and plain
validation AUC is unchanged at 0.9806 against 0.9796.

`preprocess_tiles` resizes the shorter side to **224 exactly** — not `224 × 1.14`, since no crop
follows — then slides 224 windows along the longer axis at a half-window stride, with the final
window flush against the far edge. The caller takes the **maximum** score: averaging dilutes a
small explicit region into a large safe background, which is the failure being fixed.

`preprocess` (the centre crop) is kept, because every published figure was measured under it and
`tests/parity.rs` pins it against torchvision. `tests/tile_parity.rs` does the same for the tiled
path against `holy_blocker_ml.inputs.tile_geometry`, using a fixture whose green channel ramps
left-to-right so that tile _position_ is visible in each tile's mean.

### Measured constants

Both were guesses on the first pass and both were wrong.

- **Threshold** — has no shipped default at all: `SandboxConfig`, the FFI surface, and the
  daemon's `HOLY_BLOCKER_IMAGE_THRESHOLD` all require the caller to supply one explicitly. A
  threshold belongs to a model _and_ a geometry, because the max over tiles shifts the whole
  score distribution relative to a centre crop, and this project has already shipped the wrong
  pairing more than once with nothing failing to indicate it. See
  [the operating point decision](../../decisions/classifier-operating-point.md).
- **96px size floor** — the smallest measured arm still at or above 0.93 combined ROC-AUC. It
  replaces a provisional **32px**. Degradation is smooth rather than cliff-edged, so this is a
  chosen point on a curve. A floor is also a bypass: content served just under it is unfiltered.

The 8:1 aspect clamp remains, now bounding _inference count_ rather than allocation — the widest
admissible image resizes to 1792×224 and costs 15 forward passes.

## Modules to add

### 1. `hash` — perceptual hashing

```
src/hash.rs
```

Pure computation module — no I/O, no state, easy to unit test.

Responsibilities:

- Compute a DCT-based perceptual hash (pHash) from raw pixel data.
- Compare two hashes by Hamming distance.
- Expose the default similarity threshold used by the lookup layer.

Key types and signatures:

```rust
/// Compute a 64-bit DCT-based perceptual hash from raw pixel data.
/// `pixels` is an RGB or greyscale flat buffer, row-major.
pub fn perceptual_hash(pixels: &[u8], width: u32, height: u32) -> u64

/// Number of bits that differ between two hashes.
pub fn hamming_distance(a: u64, b: u64) -> u32

/// Images whose Hamming distance is at or below this value are treated as
/// visually identical for blocking purposes.
pub const BLOCK_THRESHOLD: u32 = 10;
```

The pHash algorithm: reduce to 32×32 greyscale, apply a 2-D DCT, retain the top-left 8×8 DC coefficients (excluding the DC mean), compare each coefficient to the mean of the 64 values, encode the comparison results as one bit per coefficient. This yields a stable 64-bit fingerprint that is robust to JPEG re-encoding, minor crops, and colour shifts.

### 2. `db` — SQLite hash lookup

```
src/db.rs
```

Wraps a `rusqlite` connection to the local hash database and exposes a Hamming-distance–aware lookup.

Responsibilities:

- Open and hold a connection to `data/hash-db/hashes.sqlite`.
- Provide a schema migration that creates the `hashes` table on first run.
- Query for stored hashes within a configurable Hamming distance of a probe hash.

Key types and signatures:

```rust
pub struct HashDb {
    conn: rusqlite::Connection,
}

/// Result returned when a stored hash is within `threshold` bits of the probe.
pub struct DbMatch {
    pub stored_hash: u64,
    pub label:       String,
    pub distance:    u32,
}

impl HashDb {
    /// Open (or create) the database at `path`.
    pub fn open(path: &std::path::Path) -> rusqlite::Result<Self>

    /// Return the closest matching entry within `threshold` Hamming bits,
    /// or `None` if no entry is close enough.
    pub fn lookup(&self, hash: u64, threshold: u32) -> Option<DbMatch>
}
```

Schema:

```sql
CREATE TABLE hashes (
    hash  INTEGER PRIMARY KEY,
    label TEXT    NOT NULL
);
```

Hamming lookup strategy: SQLite does not support a native bitwise Hamming distance operator efficiently. The chosen approach for the first implementation is a full-table scan with a computed `(hash ^ probe) POPCOUNT` equivalent applied in the Rust layer after fetching all hashes. For databases up to several million rows this remains fast enough because each row is a single 8-byte integer. A neighbourhood-index optimisation (BK-tree pre-built at load time or a Vantage-Point tree over hashes) is deferred and noted with a TODO comment.

### 3. `onnx` — ONNX inference fallback

```
src/onnx.rs
```

Wraps an ONNX Runtime session behind a Cargo feature flag. When the `onnx` feature is disabled the module compiles to a zero-cost stub that always reports safe.

Responsibilities:

- Load a quantized ONNX vision model from `data/models/web-image-v1/model.onnx` (see [architecture.md](../../architecture/overview.md)).
- Resize and normalise an image to 224×224 using ImageNet mean/std before inference.
- Return a label and confidence score.

Key types and signatures:

```rust
pub struct ClassifyResult {
    pub label:      String,
    pub confidence: f32,
}

pub struct ImageClassifier {
    #[cfg(feature = "onnx")]
    session: ort::Session,
}

impl ImageClassifier {
    /// Load the model from `model_path`. Requires the `onnx` feature.
    #[cfg(feature = "onnx")]
    pub fn load(model_path: &std::path::Path) -> ort::Result<Self>

    /// Run inference on raw pixel data.
    /// When the `onnx` feature is disabled, always returns
    /// `ClassifyResult { label: "safe", confidence: 1.0 }`.
    pub fn classify(&self, pixels: &[u8], width: u32, height: u32) -> ClassifyResult
}
```

Model input preparation: resize to 224×224 (bilinear), convert to `f32`, apply per-channel normalisation with ImageNet mean `[0.485, 0.456, 0.406]` and std `[0.229, 0.224, 0.225]`, arrange as `NCHW`. The `ort` crate (ONNX Runtime Rust bindings) is the intended dependency, gated behind the `onnx` feature so that builds without a local ONNX Runtime install remain functional as stubs.

### 4. `sandbox` — decision entry point

```
src/sandbox.rs
```

Wires decoding → hashing → DB lookup → optional ONNX inference into a single public call.

Responsibilities:

- Accept raw compressed image bytes (JPEG, PNG, WebP, or GIF).
- Decode using the `image` crate.
- Compute the perceptual hash.
- Query `HashDb`; on a hit, return a block verdict immediately.
- On a miss, run `ImageClassifier` if the `onnx` feature is enabled; if the model returns an unholy label above its confidence threshold, return a block verdict.
- If neither the DB nor ONNX identifies the image, return Allow.

Key types and signatures:

```rust
pub enum ImageVerdict {
    Allow,
    Block { reason: String },
}

pub struct ImageSandbox {
    db:         HashDb,
    classifier: Option<ImageClassifier>,
}

impl ImageSandbox {
    pub fn new(db: HashDb, classifier: Option<ImageClassifier>) -> Self

    /// Decode `image_bytes`, hash, look up, and optionally classify.
    /// Returns `Allow` or `Block { reason }`.
    pub fn check(&self, image_bytes: &[u8]) -> ImageVerdict
}
```

Decision pipeline:

```text
image_bytes
  -> image::load_from_memory (JPEG / PNG / WebP / GIF)
  -> convert to RGB8 flat buffer
  -> perceptual_hash(pixels, width, height)
  -> db.lookup(hash, BLOCK_THRESHOLD)
       Some(match) -> Block { reason: match.label }
       None        -> continue
  -> classifier.classify(pixels, width, height)   [if Some]
       unholy above confidence threshold -> Block { reason: label }
       safe or classifier is None        -> Allow
```

Decode errors (unsupported format, truncated buffer) return Allow and log a warning rather than blocking, to avoid false positives on malformed but harmless images.

### 5. `lib` — crate root and re-exports

```
src/lib.rs
```

Re-exports the public API surface:

```rust
pub use sandbox::{ImageSandbox, ImageVerdict};
pub use db::{HashDb, DbMatch};
pub use hash::{perceptual_hash, hamming_distance, BLOCK_THRESHOLD};
pub use onnx::{ImageClassifier, ClassifyResult};
```

## Implementation order

The order below is the original plan. What was actually built is recorded under
**Current state** — steps 1 and 2 are deferred, and the model path was built first.

1. `hash.rs` — pHash computation and Hamming distance; unit test with known image pairs and known hash values to pin the algorithm output. **Deferred** — no hash database exists to look into.
<!-- step: image-sandbox.hash -->
2. `db.rs` — SQLite wrapper; test with an in-memory database (`rusqlite::Connection::open_in_memory()`), insert known hashes, verify lookup returns the correct match and correct distance. **Deferred** for the same reason.
<!-- step: image-sandbox.db -->
3. ~~`sandbox.rs`~~ **Done**, though with `db: None` rather than `classifier: None` — the model is what blocks, so the stub went on the other side.
<!-- step: image-sandbox.sandbox -->
4. ~~`onnx.rs` behind the `onnx` feature flag~~ **Done** as `classifier.rs`. Non-default feature; without it the crate compiles and allows everything, so a build without an ONNX Runtime is a functioning build. `tests/inference.rs` exercises the real exported artifact and skips when it is absent, since `data/models/` is gitignored.
<!-- step: image-sandbox.classifier -->
5. ~~Wire `ImageSandbox` into `packages/mitm-proxy` at the Phase 4 hook~~ **Done.** Inference runs under `tokio::task::spawn_blocking` — `image_scanner` is a sync `Fn` invoked inside the async handler, so running a MobileNetV3 forward pass inline would hold a tokio worker and stall every other connection it drives.
<!-- step: image-sandbox.mitm-wiring -->

6. ~~Replace the provisional threshold and size floor with measured values, and adopt whichever
   geometry the input-handling measurement selects.~~
   **Done.** The size floor is now **96px**, the geometry is **tile-max**, and the threshold has
   no shipped default at all — the caller supplies it explicitly. See
   [Measured constants](#measured-constants).
<!-- step: image-sandbox.measured-geometry -->

- ~~Refuse a model whose output is not three classes at load.~~ **Done.** The three-class contract
  replaced the two-class one with no artifact to match: a two-class model loaded, every tile then
  errored, and fail-open allowed every image. `ImageClassifier::load` now runs one inference on a
  blank tensor and returns its error. **No three-class model exists yet**, so this makes the image
  path report itself off; it does not make it block anything.
<!-- step: image-sandbox.output-contract -->

Still to do:

7. `hash.rs` + `db.rs` as a short-circuit cache, if and when a hash database exists.
8. A **fully convolutional** equivalent of tile-max. MobileNetV3's `AdaptiveAvgPool2d(1) →
   Linear(576,1024) → Linear(1024,2)` head converts mechanically to 1×1 convolutions with
   identical weights, so one pass over a larger input yields a spatial logit grid whose max equals
   the tiled max — and, as a side effect, the coarse heatmap the screen-capture path needs for
   localisation. **Promoted from "if cost becomes a problem" to Stage 1 of
   [The screen path](#the-screen-path)**: on a screen frame it is not a cost optimisation but the
   option that removes the region-proposal problem entirely, since it scores every pixel and so
   carries no silent-miss class.

## The Freepik model

Decision: [freepik-image-model](../../decisions/freepik-image-model.md). Order across components:

1. `machine-learning.export-freepik` builds the model artifact.
2. The two steps below.
3. `mac-daemon.freepik-bundle`, then `mac-daemon.freepik-demo`.

- ~~**Contract and geometry.** Four logits become the two cumulative scores `sexy` and `explicit`, in
  one function; the loader refuses any other output count. Input is 448 px with CLIP mean and std,
  bicubic with antialias, under the existing tile-max rule. A fixture generated by the publisher's
  transform pins the resize, because the `image` crate's Catmull-Rom filter has not been shown to
  match it. The MobileNetV3 constants and their parity tests go.~~ **Done.** The filter matches
  Pillow only when each axis is resized on its own, horizontal first, so that the overshoot is
  clipped between the passes; resized in one call it differed by up to 9 of 255 levels on a 3 px
  checkerboard.
  <!-- step: image-sandbox.freepik-contract -->
- ~~**Core ML backend.** A `coreml` feature loads a compiled model through `objc2-core-ml`, with the
  compute unit chosen by the caller, behind the same `ImageClassifier` interface as ONNX. Loading
  runs one inference and returns its error. Each prediction runs in an autorelease pool. A test
  without the artifact reports that it did not run.~~ **Done.** `tests/coreml.rs` passed on an M5.
  The model's inputs and outputs are Float16; Core ML accepts the Float32 array the crate gives it.
  The converted model needs macOS 15, one release above the daemon's minimum, so on macOS 14 it
  fails to load and image scanning is off.
  <!-- step: image-sandbox.freepik-coreml -->
- ~~**Pass budget.** A scan stops at a fixed number of model passes and returns as soon as a newly
  scored region crosses the block threshold.~~ **Done.** `PASS_BUDGET` is 6, from 500 ms between
  scans at about 74 ms a pass. Over the budget, the whole frame is scored first and the remaining
  regions are queued, largest first, for the following scans. Nothing joins the queue until it is
  empty, so changing content cannot keep a region that is in it from being reached; content that
  appears while a round runs waits for the next one. A positive place keeps counting, even if the
  finder boxes it differently, until what is there now scores clean or has nothing in it. A place
  whose pixels changed is rescored before anything else, and is let go once the model has
  failed to answer for it for 10 s; time in which a block or the budget keeps it from being asked
  does not count. A picture that moves off its place lifts the block until it is found again. While regions wait, a clean frame is
  reported without a score. A round takes about the pending passes divided by the budget less the
  whole-frame passes, in scans: at most 20 scans, 10 s, for the 60 passes that bound a 2880x1800
  screen of equal boxes. A picture that keeps changing every few hundred milliseconds is scored as it was when
  its turn came, and can change again before the next.
  <!-- step: image-sandbox.pass-budget -->

### Assumption audit, Freepik model

| Claim | Observed | Verdict |
| ----- | -------- | ------- |
| The pinned weights and config have the recorded SHA-256 | `shasum` of the downloaded files matches | holds |
| Labels are neutral, low, medium, high; input is squash-resized, bicubic, CLIP normalised | `config.json` at the pinned revision | holds |
| Core ML accepts the Float32 array the crate builds, for a model with Float16 inputs | a prediction from Swift | holds |
| A pass costs tens of milliseconds on the Neural Engine | about 73 to 79 ms a tile on an M5; first load 6.8 s | holds on that machine only |
| The converted model loads on the daemon's minimum macOS 14 | the compiled model requires macOS 15.0 | **false** |
| The `image` crate resizes as Pillow does | parity fixtures | false in one call, true one axis at a time |
| Signing the bundle seals the compiled model and manifest | `codesign --verify` fails after one byte is appended to the manifest | holds |

Reference documents: [MLModel](https://developer.apple.com/documentation/coreml/mlmodel),
[MLComputeUnits](https://developer.apple.com/documentation/coreml/mlcomputeunits),
[model repository](https://huggingface.co/Freepik/nsfw_image_detector).

## The screen path

**Added after the macOS daemon's `ImageScanner` (module 18) shipped and was run live.** The
screen path is no longer independent of this crate — `check_raw` is its entry point, and
`packages/image-sandbox-ffi` carries it to the daemon. This section is the plan for making that
path correct, and its first instruction is **not to build anything yet**.

### The problem

`ImageScanner` hands `check_raw` a whole screen frame. Tile-max then cuts 224 windows across
3000×2000 of mostly application chrome — toolbars, flat colour fields, walls of monospace text —
none of which exists anywhere in the training distribution, and takes the **max** over those
out-of-distribution scores. Simultaneously, a 300px thumbnail inside that frame is a small patch of
one tile once the shorter side is resized to 224, so the detail that would decide the verdict is
discarded before inference.

Both live observations point here. Ordinary non-sexual photos firing is the first effect; drawn
content not firing is partly the second and partly a genuine concept gap in the checkpoint.

Note the three failures are separate and only one is a model problem:

1. **Geometry** — chrome scored, small regions destroyed. No amount of retraining touches this.
2. **Taxonomy** — a binary head cannot express "suggestive". Addressed by the three-tier contract.
3. **Medium** — a photo-trained concept does not transfer to drawn content. Needs positives to fix
   by training, which [image-corpus-custody.md](../../decisions/image-corpus-custody.md) forbids,
   so it is addressed by _delegation_ to a second pretrained expert instead.

### What the literature actually calls this

Surveyed 2026-08-08. The nearest field is **screen content detection** in video coding, not
document analysis and not image forensics.

- **libaom** ships `estimate_screen_content()` in `av1/encoder/encoder.c`: tile the **luma** plane
  into 16×16 blocks, count **distinct luma values** per block, flag a block screen-ish at
  `n_colors ≤ 4`, tie-break on per-pixel variance. Frame verdict by block count.
- **SVT-AV1** adds an anti-aliasing-aware mode (`--scm 3`) with a three-way block taxonomy —
  _simple_ (2–4 values), _complex_ (5–40, re-counted after dilation), _photo-like_ (>40) — and its
  design document states the failure of the naive form outright: screen content "has too many
  colors in total, and so the detection algorithm can get easily fooled into thinking it's actually
  natural content."
- Google (US7657089), Intel (US11399187) and Microsoft's RemoteFX tile classifier converge
  independently on the same two features: colour-frequency histogram plus spatial variance.

Two conclusions from that survey are load-bearing:

- **Nobody publishes a recall number.** libaom, SVT-AV1, Intel and Microsoft all ship or patent one
  of these and none reports precision or recall; SVT-AV1's doc says the thresholds were "determined
  experimentally". There is no operating point to inherit — any figure this project uses has to be
  measured here.
- Every published instance answers _"is this **frame** screen content?"_, never _"which
  **rectangles** are pictorial?"_ The spatial version of the question is not solved anywhere
  public.

Rejected branches, recorded so they are not re-litigated: **document page segmentation / MRC /
Leptonica** (contract is 1bpp at 300–400ppi, and its halftone detector looks for print screening
that does not exist on a screen); **CG-vs-photo forensics** (95–98% headline accuracy, but the
signal is sensor noise and demosaicing residue, destroyed by the display pipeline — and its "CG"
class is content we must _keep_); **VIPS and web page segmentation** (DOM-driven, we have pixels);
**UIED / OmniParser / DocLayout-YOLO** (wrong target class — interactable widgets, not pictorial
regions — plus AGPL on the useful weights and, for PP-DocLayout-L, 760 ms on CPU).

### The finding that constrains the design

**A palette-cardinality discard rule would drop cel-shaded and anime artwork**, and that is not a
bug in someone's implementation — it is the design intent of the entire photo-vs-graphic
literature. Lienhart & Hartmann's canonical taxonomy places comics and cartoons on the _graphics_
side; Google's patent states the rationale ("a synthetic/graphical image is likely to contain a
limited range of colors compared to a natural photograph"); cel shading by construction quantises
light into 2–3 flat bands.

Drawn explicit content is precisely the class this path is already missing. So:

> **No discard rule keyed on colour cardinality alone may ship.** Any such rule needs a per-block
> variance/linework term, and even then the aggregation must be asymmetric — a 224 tile holds 196
> 16×16 blocks; discard only if _essentially all_ of them are simple _and_ low-variance.

And specifically: **do not port SVT-AV1's dilation step.** It exists to reclassify anti-aliased
text as screen content, and it would take flat art with it.

Anti-aliased text fails in the safe direction — it reads as photographic and is kept, costing an
inference. That makes it a cost problem, not a miss problem, but a large one, since a code editor
is mostly anti-aliased text.

**Evidence gap, do not treat as settled:** no published distribution of distinct-colour-per-block
for cel-shaded art vs UI vs photos, and no study of any of these statistics on modern translucent /
vibrancy / gradient OS UI — the standard screen-content corpora (SIQAD, SCID) predate it.

### The reframing that decides the order of work

This crate already tiles and takes a max. A region proposer is therefore **not proposing regions —
it is choosing which of the tiles we were going to run anyway to skip.** Measured cost is 5.3 ms
for one tile, 9.6 ms at 1024², and a 1.54-aspect display frame costs three tiles.

So a content gate buys roughly 15 ms twice a second, and pays for it with a **silent-miss class
that produces no log line**. That is the worst risk/reward shape in the system, and two
alternatives dominate it:

- **Dirty-rectangle change detection.** Per-16×16-block hash against the last frame _analysed_ —
  the same rule `apps/mobile`'s `FrameGate` already learned — skips tiles because nothing changed,
  not because something was judged boring. Same single pass, no silent-miss class. A static editor
  costs nothing; a playing video costs full price.
- **The fully convolutional pass already recorded as step 8 below.** One forward pass whose spatial
  max equals the tiled max, no recall liability at all, overlap computed once instead of twice, and
  it yields the heatmap that would finally populate the daemon's reserved
  `ScanVerdict.regions` and let `Overlay` cover a rectangle rather than hide a whole application.
  Open question is purely empirical: a stride-32 pass over 3000×2000 is roughly 50× a single 224²
  pass.

### Staged plan

Each stage is independently shippable, and each one's result decides whether the next is worth
doing. **Nothing here starts by writing a gate.**

**Stage 0 — the transport-shift measurement.** Build it in `machine-learning` (see that plan's
`synth_composite.py` and `transport.py`) and run it against the pipeline _as it exists today_.
This is the baseline every later claim is measured against, it needs only benign imagery, and it
splits the observed misses into "geometry, fixable and measurable" versus "concept, needs a
different expert". Right now that split is unknown.

**Stage 1 — the FCN cost measurement.** Convert the head to 1×1 convolutions, run one pass over a
real frame size, and time it. If it fits the ~500 ms tick budget, build it and **stop** — the gate
never gets written, and the region-proposal problem and its corpus both disappear.

**Stage 2 — dirty-rectangle dedup**, if cost still needs reducing. No recall liability, so it can
land regardless of what Stages 0 and 1 say.

**Stage 3 — a content gate, only if Stages 1 and 2 are insufficient.** Build libaom's, not a
region-level colour-concentration statistic: luma only; **every pixel** of every 16×16 block (see
the striding trap below); a 256-entry stack histogram; the three-way block taxonomy; aggregate per
224 tile; discard only when essentially every block is _simple_ and low-variance. No dilation. Zero
new dependencies, pure Rust, single pass, and the thresholds are `SandboxConfig` fields with no
built-in defaults, exactly as the existing constants are.

**Stage 4 — a second expert for drawn content**, routed non-exclusively (below confidence, run
both and take the max — fail toward more inference, never fewer). This is the only stage that
addresses failure (3), and its recall cannot be measured here; see _What stays unmeasurable_.

### Traps to carry into implementation

- **Do not subsample by striding.** Two mechanisms, both mechanical: striding can lock phase
  against ordered dithering or a subpixel-AA glyph grid and return an artificially _low_ colour
  count; and a 96×96 thumbnail — exactly the existing size floor — contributes ~144 samples to a
  region histogram of tens of thousands and is statistically invisible. libaom reads every pixel;
  its speed comes from one linear pass with a stack histogram, not from sampling.
- **Any resize that interpolates destroys the exact-palette signal**, making flat UI look
  photographic. Same class of bug as the `bytesPerRow` padding trap.
- **Block granularity, not region granularity.** Anything additive that covers part of a region —
  a caption bar, letterbox bars, a solid product-shot background — moves a region-wide statistic
  that is supposed to describe the rest of it. Per-block classification plus "any sufficiently
  large connected cluster" handles all three cases with one rule, and the block map _is_ the region
  proposal, so no separate growing step is needed.
- **A text overlay is not a reason to discard anything.** Explicit imagery routinely carries
  captions, subtitles, watermarks and meme text. The predicate must be _absence of pictorial
  evidence_, never _presence of text_. Text coverage is legitimately a **geometry selector** —
  heavy coverage argues for sub-tiling within the region so the unoccluded part gets a
  full-resolution look — but never a reject predicate.
- **Instrument every discard.** Log the gate's decision and its margin exactly as the classifier's
  score is logged, and **defeat the gate on 1 frame in 20**, running the full tile set and
  recording any gated-out tile that would have scored above threshold. ~5% extra cost, and it is
  the only route to a false-discard number, since no published source has one. A silently
  discarding gate is indistinguishable from a clean screen — the same failure the `pixelFormat`
  incident cost a session on.

### What stays unmeasurable

Under [image-corpus-custody.md](../../decisions/image-corpus-custody.md) these have no measurement
available here, and must not be given a number:

- **Recall on drawn explicit content.** A drawn-content expert can be validated on false positives
  and on latency; its recall is inherited from its publisher's evaluation plus live observation.
- **The "suggestive" tier's boundary.** The band has no measurable edge without positives spanning
  it.
- **Any threshold's absolute correctness.** Thresholds are chosen against the false-positive curve,
  which is observable; the miss side is inherited.

What substitutes for an end-to-end miss rate is an **argument, labelled as one**: the checkpoint's
published image-level miss rate, times a _measured_ near-zero transport shift, implies a comparable
screen miss rate. Its validity rests entirely on that shift being measured to be near zero and on
the transformation being content-blind — crop, scale, composite and overlay do the same thing to a
photo of a dog as to anything else. Everything else in the measurement table is a real number.

<!-- step: image-sandbox.hash-cache -->
8. A **fully convolutional** equivalent of tile-max, if the per-image cost of up to 15 forward
   passes becomes a problem. MobileNetV3's `AdaptiveAvgPool2d(1) → Linear(576,1024) →
   Linear(1024,2)` head converts mechanically to 1×1 convolutions with identical weights, so one
   pass over a larger input yields a spatial logit grid whose max equals the tiled max — and, as
   a side effect, the coarse heatmap the screen-capture path will need for localisation.
<!-- step: image-sandbox.fcn-tile-max -->

**This is the answer to a distinct, related cost problem worth naming explicitly (noted
   2026-09-19): a screen frame with many small thumbnails (a chat/gallery grid) costs one
   inference call per detected photo region under the naive crop-and-classify approach, i.e.
   linear in thumbnail count.** Batching those crops into one inference call (a stacked `[N, C,
   H, W]` tensor, one forward call instead of N) is a **constant-factor** win, not an
asymptotic one — it removes fixed per-call overhead (kernel launch, memory transfer, FFI
marshaling) but FLOPs still scale ~linearly with N, since each region still needs its own
backbone pass. The fully-convolutional conversion above is the actual answer to the
asymptotic question: cost then scales with the fixed canonical input resolution, not with how
many thumbnails are packed into it. Concretely, this would compose with a cheap region-detection
gate to find candidate photo regions first — no such gate exists in this repo yet; the nearest
related piece is the mac-daemon's `ScanVerdict.regions: [ImageDetection]` field, which is
explicitly unpopulated pending "a real detector model, not yet started" (see
`docs/architecture/content-classification.md`'s "Image Localization" section and the mac-daemon
row in this repo's status table). Once such a gate exists, pack the regions it finds into one
composite "contact sheet" canvas, run the FCN-converted model once over the canvas, and read
each region's score off the corresponding sub-area of the output heatmap — mechanically an
extension of `preprocess_tiles`'s existing sliding-window-plus-max-reduce, not new technique.
Until then, this whole item is design-only: nothing to build against here yet.
Fine-tuning the FCN head on multi-thumbnail screen layouts (as opposed to single centered
photos) can use synthetic composites of already-safe images — recombining legal SFW imagery
into synthetic grids raises no custody question — but tuning the model's explicit-detection
behavior itself is capped by the same no-corpus constraint recorded in
`docs/decisions/learning-from-feedback.md`.

## Scan gating

Decision: [scan-gating](../../decisions/scan-gating.md). It applies to the raw-frame path only; the
proxy path classifies each image once already.

1. ~~**`gate.rs`: unchanged regions.** Split a frame into regions, remember each region's score with a hash of all its source pixels, and classify only regions whose hash changed. Verdict is the maximum over current regions. Includes the periodic whole-frame pass, the reset conditions and the scored and skipped counts. Proved by unit tests with a counting fake classifier.~~ **Done.**
   <!-- step: image-sandbox.gate-unchanged -->
2. **Flat regions.** Do not classify a region whose every block is near-uniform. Unit tests include
   a small picture on a plain background.
   <!-- step: image-sandbox.gate-flat -->
3. **`regions.rs`: picture rectangles.** Find picture-like rectangles with edge and rectangle
   detection, classify their crops in place of fixed tiles, enlarge small crops, and fall back to the
   whole frame on failure. Unit tests use generated frames.
   <!-- step: image-sandbox.gate-regions -->
4. **Miss rate and scan count.** On the generated screens of
   [`tools/screens`](../../../tools/screens/README.md), report how many pictures reach the
   classifier, by worst case and mean, with the number of model passes before and after the gates.
   <!-- step: image-sandbox.gate-recall -->
   **Public datasets.** The same question on labelled screenshots from macOS, the web and Android,
   with drawn pictures added to the generated screens. Measurement only.
   <!-- step: image-sandbox.real-recall -->
   **A figure around a tiny image.** `convert.webui` drops a `figure` that contains an `img`
   however small the `img` is, so a large picture can leave the truth files and only the tiny one is
   counted. After the fix the WebUI truth files are prepared and run again.
   <!-- step: image-sandbox.webui-figure-dedup -->
5. **Demo.** A macOS e2e scenario: a still screen stops costing model passes, a picture that appears
   is classified, and the log shows scored and skipped counts.
   <!-- step: image-sandbox.gate-demo -->
6. **Debug frame capture.** A macOS daemon debug mode, off by default and compiled out of release
   builds, saves real frames with the rectangles found, so false boxes can be checked on the owner's
   screen. Files go outside the repository, in an owner-only directory excluded from backups, are
   never logged or sent, and are deleted after review
   ([scan-gating](../../decisions/scan-gating.md#measuring-misses)).
   <!-- step: image-sandbox.debug-frame-capture -->

### Measured on public datasets

`holy-screens datasets` ([how](../../../tools/screens/README.md#public-datasets)), finder and gate
unchanged, 448 px model input, pictures 96 px and up unless said. **Rico is partial**: 22355 of
59555 screens, spread evenly over the set; Screen2AX (986) and WebUI (20029) are whole. Brackets
are 95% intervals over apps (Screen2AX, Rico) or pages (WebUI). Mean and worst are over the three
datasets. Every screen is scanned cold, by a `Gate` that has seen nothing, so the passes, the screens
over 6 passes and both miss rows are what a first scan costs, not what a live stream does.

| Figure, %                            | Screen2AX (macOS) | WebUI (web)      | Rico (Android)   | Mean             | Worst            |
| ------------------------------------ | ----------------- | ---------------- | ---------------- | ---------------- | ---------------- |
| Miss in the first 6 passes           | 50.0 [34.8, 65.7] | 41.0 [39.5, 42.5] | 42.6 [40.4, 44.7] | 44.5 [39.3, 49.8] | 50.0 [41.7, 65.7] |
| Miss after all passes                | 25.1 [14.0, 37.8] | 16.0 [14.5, 17.7] | 18.8 [17.1, 20.3] | 19.9 [16.2, 24.2] | 25.1 [18.1, 37.8] |
| Screens with a miss, see below       | 40.7              | 48.6             | 44.4             | 44.5             | 48.6             |
| Screens over 6 passes                | 96.2              | 87.9             | 98.2             | 94.1             | 98.2             |
| False discovery share, crops         | 96.0              | 91.0             | 95.9             | 94.3             | 96.0             |
| Pixel false positive rate, crops     | 87.9              | 65.9             | 82.6             | 78.8             | 87.9             |
| False crops per screen (count)       | 19.7              | 9.4              | 9.8              | 13.0             | 19.7             |
| Passes per screen, p50 / p95 / max   | 21 / 47 / 96      | 12 / 30 / 105    | 15 / 28 / 70     |                  |                  |
| Finder CPU ms, p50 / p95 / max       | 18 / 50 / 79      | 8 / 28 / 97      | 8 / 20 / 37      |                  |                  |
| Pictures 96 px and up / under        | 586 / 3273        | 22534 / 33901    | 15047 / 6749     |                  |                  |

"Screens with a miss" is a share of the screens that have a picture 96 px and up (214 of 986, 7725
of 20029 and 6250 of 22355), not of all screens.

The tune and held-out halves agree within their intervals (mean miss 43.3 and 46.0). Under 96 px,
over 99% are missed in the first 6 passes.

| Miss in the first 6 passes by short side, % | Screen2AX | WebUI | Rico |
| ------------------------------------------- | --------- | ----- | ---- |
| 96 to 159 px                                | 90        | 86    | 80   |
| 160 to 383 px                               | 37        | 32    | 32   |
| 384 px and up                               | 0         | 4     | 0    |

By label type: `AXImage` 50.0, `img` 41.1, `figure` 26.2, CLAY `IMAGE` 42.6.

The miss rate depends strongly on screenshot resolution, and each set has its own mix of them, so
the columns do not compare platforms, and none of them is the macOS daemon's rate.

| Miss in the first 6 passes, % | Smaller screenshot    | Larger screenshot      |
| ----------------------------- | --------------------- | ---------------------- |
| WebUI                         | 16.5 at 1280x720      | 64.8 at 1920x1080      |
| Rico                          | 18.3 at 540x960       | 46.4 at 1080x1920      |

- On a cold scan every miss above is "covered but shrunk", because the whole-frame pass covers the
  screen. In a live stream that pass runs only when it is due (every 30 s), while its last score was
  positive, when a scan is over budget or when a crop is the whole frame, so a picture the finder's
  crops miss can go unlooked at until the pass is next due: 30 s, or a few more on a still screen,
  which the macOS daemon resends every 5 s. Pictures 96 px and up less than 90% covered by those crops
  alone: Screen2AX 3.6%, WebUI 5.7% (every 20th screen), Rico 3.2% (every 60th), drawn art 13.9%.
  "Shrunk" mixes a crop still queued past the budget with one that really is too small; the gap
  between the first two rows is the queued part.
- Over-budget screens are the rule here, unlike on the generated ones (33.5%).
- The false figures count every unlabelled picture as false. They also count a crop that wholly
  holds a labelled picture under half its area: 10.8, 14.9 and 6.1% of the false crops. No audit
  answer is filled in yet, so they are upper bounds, not a false-box rate.
- Finder CPU time was taken with six processes running beside a trial app.

**Drawn art.** The same 480 generated layouts (seed 5, 1893 pictures) with photos, drawn
illustrations and cel-shaded ones:

| %                                          | Photo | Drawn | Cel  |
| ------------------------------------------ | ----- | ----- | ---- |
| Not 90% covered by the finder's own boxes  | 0.5   | 77.3  | 47.6 |
| Not 90% covered by the crops made of them  | 0.1   | 13.9  | 10.9 |
| Miss after all passes                      | 5.4   | 19.4  | 15.3 |
| Miss in the first 6 passes                 | 55.4  | 66.8  | 65.6 |

The finder does not box most flat-colour art as such; squared and shared crops catch much of it by
standing next to something it did box. This is what the colour-cardinality rule below forbids
shipping: the 30% single-colour test in `regions.rs` is such a rule, with no variance or linework
term. The art is procedural, so the size of the effect on real drawings is not known.
`datasets run` does not print the first two rows: they are the 90% coverage of the finder's boxes
and crops in `screen_boxes`' `.gate` and predictions files.

What the labels cannot measure: video (no set labels a playing video as a picture), CSS and page
background images, pictures an app does not expose to accessibility, content inside web views and
frames, and WebUI by site, since its repack carries no address.

### Measured

[`tools/screens`](../../../tools/screens/README.md), 480 screens per seed at capture resolution.
Constants were chosen on seed 1; seeds 3 and 4 were generated afterwards. _Resolved_: at least 90%
of the picture is in a crop that does not shrink it below 96 px at the model input, or in several for
a picture too long for one. A picture already under 96 px on screen only counts as resolved by
being enlarged, which adds no detail, so it is reported apart and not claimed as readable. 448 px is
the input of the model intended to ship, assumed to keep the same floor. The fixed-tile columns come
from `screen_boxes --fixed-tiles`.

| Seed 4                                         | Fixed tiles, 224 | Gated, 224   | Fixed tiles, 448 | Gated, 448   |
| ---------------------------------------------- | ---------------- | ------------ | ---------------- | ------------ |
| Passes per changed screen: median, mean        | 3, 2.9           | 3, 6.5       | 3, 2.9           | 3, 3.6       |
| Passes per changed screen: p95, max            | 4, 4             | 23, 175      | 4, 4             | 11, 50       |
| Resolved, 96 px and up (1965 pictures)         | 2.5%             | 93.8%        | 16.3%            | 92.0%        |
| Under 96 px, enlarged to it (1506)             | 0%               | 19.2%        | 0%               | 21.8%        |
| Resolved by short side: under 64, under 160 px | 0%, 0%           | 11.5%, 59.3% | 0%, 1.0%         | 10.6%, 59.5% |
| Resolved by short side: under 384, larger      | 2.8%, 12.7%      | 98.9%, 99.5% | 20.3%, 64.5%     | 99.6%, 99.5% |

| Gated                       | Seed 1, 224 | Seed 1, 448 | Seed 3, 224 | Seed 3, 448 |
| --------------------------- | ----------- | ----------- | ----------- | ----------- |
| Mean, max passes            | 6.9, 164    | 3.8, 38     | 6.9, 104    | 3.8, 36     |
| Resolved, 96 px and up      | 94.1%       | 96.8%       | 89.8%       | 94.1%       |
| Under 96 px, enlarged to it | 24.3%       | 19.8%       | 16.8%       | 16.1%       |

An unchanged screen costs no pass between whole-frame passes. A changed one costs more than the
fixed tiles; the [pass budget](#the-freepik-model) spreads that over several scans. Passes are bounded by the screen's
area: where the small crops in one cell of the model input's size would need more than one pass, the
cell is scored once. On a 2880x1800 screen of equal boxes, at any size tried, that is at most 252
passes at 224 and 60 at 448. The price is small pictures on crowded screens, which are then seen as
they are or slightly shrunk, not enlarged.

Weakest: galleries of small thumbnails and windows over a picture wallpaper. A dim picture used as a
page background can be missed altogether.

Crop and cell size follow the model input. The finder and flat constants are in frame pixels and do
not. The 96 px floor was measured on the current checkpoint at 224 and has to be measured again for
another model, as do the thresholds.

Assumptions not yet observed: that a motionless screen on the target machine really stops delivering
new frames (a blinking cursor or clock changes a region, not the whole frame), and that classic
detection finds pictures on real screens often enough. Step 4 tests the second on synthetic screens
only.

### Assumption audit

| Claim                                                                           | Falsifier                                              | Observed                                                         | Verdict                                         |
| ------------------------------------------------------------------------------- | ------------------------------------------------------ | ---------------------------------------------------------------- | ----------------------------------------------- |
| The daemon hands over frames at the display's pixel size                        | read `ScreenCapture.swift`                             | `configuration.width = mode.pixelWidth`                          | holds                                           |
| Every daemon frame reaches `check_raw`                                          | `grep check_raw packages/image-sandbox-ffi/src/lib.rs` | `classify_frame` calls it                                        | holds                                           |
| No new frame arrives while the display is unchanged                             | `grep SCFrameStatusIdle` in the SDK's `SCStream.h`     | "new frame was not generated because the display did not change" | holds in the header; not observed running       |
| Hashing every pixel of a 3024x1964 RGB frame is small beside the 500 ms cadence | release build, `RandomState` hasher over 17.8 MB       | 7 ms (Apple silicon dev machine)                                 | holds                                           |
| Classic detection finds pictures and little else                                | [`tools/screens`](../../../tools/screens/README.md)    | measured by the recall step                                      | synthetic screens only; unverified on real ones |

## Preprocessing cost

Resizing was about half of the macOS daemon's busy CPU. The step is pending until a running daemon
is measured with this change alone.

- **Cheaper preprocessing.** `fast_image_resize` resizes with the same bicubic filter, one axis at a
  time, straight from the borrowed framebuffer, and the Core ML input is Float16.
  <!-- step: image-sandbox.fast-resize -->
- **Pixel input.** The Core ML model takes a 448x448 image, and Core ML reorders a `32BGRA` pixel
  buffer to RGB for it. The division by 255, the mean and the std are in the graph, so the CPU
  copies pixels and builds no tensor. A model with a tensor input is refused at load, so a model
  has to be exported again with `machine-learning/bench/export.py`, which records the input kind in
  `model.json`; `bundle.sh` refuses an export without it. The ONNX path still builds the tensor. The
  resize stays on the CPU. The step is pending until a running daemon is measured with and without
  this change alone.
  <!-- step: image-sandbox.pixel-input -->

### Assumption audit, pixel input

The Neural Engine rows are tests in `packages/image-sandbox/src/coreml.rs`, run on synthetic
pictures on an M5, macOS 27.2.1.

| Claim | Falsifier | Observed | Verdict |
| ----- | --------- | -------- | ------- |
| A `32BGRA` buffer reaches an RGB image input as R, G, B | the preamble alone, output compared with the tensor path | largest difference 0.0044; half of one 8-bit step is 0.007 | holds |
| The fourth byte of the buffer is ignored | the same output for three alpha patterns | identical | holds |
| `ImageType` takes a std for each channel | its `scale` is one number | one number | **false**: the statistics are in the graph |
| Core ML runs the preamble on the Neural Engine | `MLComputePlan` on the preamble alone | on the CPU, alone or before one 3-channel convolution | **false** for a bare preamble; holds in the model and in the probe as exported |
| The whole model runs on the Neural Engine | `MLComputePlan` | 551 operations on the Neural Engine, none elsewhere | holds |
| The model scores as the tensor-input export does | logits of both on six pictures | largest difference 0.004 | holds on synthetic pictures; no real content compared |
| A pixel buffer row may be padded | a 451 px wide buffer | stride larger than the row | holds; rows are copied one at a time |
| An export with a tensor input can be told apart at load | its input has no image constraint | refused | holds |
| A new pixel buffer each pass is cheap | process CPU time of a prediction, 100 ms apart | an IOSurface-backed one cost about 0.6 ms more than a plain or a reused one | **false** with IOSurface; the buffer is plain |

Process CPU time for one 448 px tile from borrowed BGRA rows through the prediction, release build,
passes 100 ms apart: median 2.8 to 2.9 ms with the Float16 tensor input, 1.5 ms with the pixel
input.

A running daemon on an M5 over a drawn scrolling feed, one 60 s run each, this change and the cheaper
resize together against the code before both. Both runs had 4.0 frames, 8.0 passes and 1.3 scans a
second.

| Process, share of one core | Before | After |
| -------------------------- | ------ | ----- |
| Daemon                     | 20.3%  | 12.1% |
| WindowServer               | 19.7%  | 17.0% |
| `replayd`                  | 0.5%   | 0.5%  |

Neither change was measured alone in the daemon. Scores on real content were not compared.

Reference documents: [coremltools image inputs](https://apple.github.io/coremltools/docs-guides/source/image-inputs.html),
[CVPixelBuffer](https://developer.apple.com/documentation/corevideo/cvpixelbuffer-q2e),
[MLImageConstraint](https://developer.apple.com/documentation/coreml/mlimageconstraint).

Release build on an M5, one BGRA crop of a 2880x1800 frame to its tensors, median of 15, before and
after. Levels are the difference from the previous tensors, out of 255, on the tiled parity fixture
and on noise.

| Crop      | Before ms | After ms | Largest level difference |
| --------- | --------- | -------- | ------------------------ |
| 2880x1800 | 46        | 4.1      | 1                        |
| 1440x900  | 14.6      | 2.1      | 1                        |
| 900x600   | 7.9       | 1.3      | 1                        |
| 600x600   | 5.1       | 0.8      | 1                        |
| 448x448   | 0.38      | 0.29     | 0                        |
| 300x200   | 3.9       | 1.0      | 2                        |

Offline replay of a drawn scrolling feed with
[`tools/screen_replay`](../../../tools/screen_replay/run.py) on an M5, three rounds of 120 scans,
this change against the previous code, with the same passes and reuse counts:

| Measure        | Before | After |
| -------------- | ------ | ----- |
| CPU ms a scan  | 115.8  | 45.4  |
| CPU ms a pass  | 19.3   | 7.6   |

Every scan leaves tiles pending, so most scores are null and the replay does not show that the scores
agree. Scores on real content were not compared.

### Assumption audit, preprocessing cost

| Claim | Falsifier | Observed | Verdict |
| ----- | --------- | -------- | ------- |
| `fast_image_resize` 6.2.0 CatmullRom, one axis per call, stays within 2 levels of the `image` crate and of Pillow 13.0.0, shrinking and enlarging | noise, checkerboards and both parity fixtures through all three | at most 2 of 255 against either; `tests/tile_parity.rs` passes unchanged | holds |
| A four-byte pixel resizes as a three-byte one does when alpha is ignored | the same images as `U8x3` and `U8x4` | identical | holds |
| A crop reads no pixel outside itself | read `resizer.rs` | a crop box filters over the whole source, so the rectangle is given as its own view; unit test against the copied crop | holds with that view |
| `MLMultiArray` can be created as Float16 and gives the logits Core ML's Float32 conversion gives | 8 inputs through the compiled model as Float32, as ties-to-even Float16 and as truncated Float16 | first two bit-identical in all 8, truncated differs in all 8 | holds on an M5, macOS 27.2 |

Reference documents: [fast_image_resize](https://docs.rs/fast_image_resize/6.2.0),
[MLMultiArray](https://developer.apple.com/documentation/coreml/mlmultiarray).

## What this does not cover

- Video frame handling — that is `packages/video-watchdog` (Phase 5 of the network pipeline).
- Screen-capture _scheduling and response_ — the cadence, dedup and overlay decisions live in the
  daemon's `ScanLoop`/`ImageScanner`. The _pixels-to-score_ half is this crate's `check_raw`, and
  the plan for it is [The screen path](#the-screen-path) above.
- Training or updating the ONNX model — that is `machine-learning/models/web-image-v1/` (see [architecture.md](../../architecture/overview.md)).
- Hash database population — data curation and hash ingestion are out-of-repo operations; this package only reads an already-populated `hashes.sqlite`.
- Serving the 1×1 transparent pixel response to the browser — that is the responsibility of `packages/mitm-proxy`, which calls `ImageSandbox::check` and acts on the returned verdict.
