# Image classifier: cost of one scan, and what to try next

Model: `Freepik/nsfw_image_detector` (EVA-02 Base, 448 px, 1025 tokens, width 768, 12 layers,
about 107 GMACs). Measured on one machine: Apple M5, 24 GB, macOS 27.2.1, on battery. Nothing here
has been checked on another chip, and no accuracy figure exists, because no explicit imagery is held
([decision](../../decisions/image-corpus-custody.md)).

The bench that produces these numbers is in `machine-learning/bench/`. Figures marked
_investigation_ came from one-off scripts, kept in `machine-learning/bench/investigations/` and not
rerun since they were moved there.

The macOS daemon does not run this model. It tiles at 224 px with another one, so these figures
describe the candidate, not what ships today.

## Priority

Run the classifier less often before making each run cheaper. See
[Fewer invocations](#fewer-invocations).

## Time per scan

Median of three repeats, from [one bench run](../../../machine-learning/bench/results/20261225T175852Z-a3192fd/summary.md):

| Variant | GPU | Neural Engine |
| --- | --- | --- |
| `fp16-fused` | 24.3 ms | 75.9 ms |
| `fp16-ane` (attention per head, channels first) | 39.4 ms | 58.5 ms |

At fp32 the Neural Engine does not support the operations, per Core ML's compute plan.

Outputs differ from PyTorch fp32 by at most 3e-5 in probability on one synthetic input. PyTorch on
MPS took 26.7 ms at fp16 (_investigation_).

## Energy per scan

One `powermetrics` run at 1 scan/s, GPU plus Neural Engine power minus idle, three rotated rounds
([raw values](../../../machine-learning/bench/results/20261225T171904Z-power-pre-port/)):

| Case | Power above idle | Energy per scan |
| --- | --- | --- |
| GPU, `fp16-fused` | 0.41 W | 0.41 J |
| Neural Engine, `fp16-fused` | 0.22 W | 0.22 J |
| Neural Engine, `fp16-ane` | 0.21 W | 0.21 J |

- Combined chip power could not be used: other processes moved the CPU rail between 1.7 and 4.5 W,
  and subtracting idle gave negative energy.
- The rails exclude DRAM. In the [bench run](../../../machine-learning/bench/results/20261225T175852Z-a3192fd/summary.md), one scan moved about 2.4 to 3.0 GB through the
  memory controller for `fp16-fused` on the Neural Engine, 0.5 to 0.7 GB for the same variant on the
  GPU, and 0.3 to 0.7 GB for `fp16-ane` on the Neural Engine (reads plus writes, sampled, includes
  other processes). So the whole-machine advantage of `fp16-fused` on the Neural Engine is likely
  smaller than the table shows. The `battery` stage, which reads whole-machine power, has not been
  run yet.
- On the rails the rewrite cannot be told apart from `fp16-fused` on the Neural Engine, although it
  is 23% faster. Time is a poor proxy for energy here.

## Where the Neural Engine spends its time

Per 12 blocks, each part converted on its own (_investigation_):

| Part | Neural Engine | GPU |
| --- | --- | --- |
| Attention arithmetic | 40.1 ms | 3.9 ms |
| MLP (SwiGLU) | 16.6 ms | 11.0 ms |
| Rotary position embedding | 10.4 ms | 3.0 ms |
| Patch embedding | 6.1 ms | 0.6 ms |
| q, k, v and output projections | 5.7 ms | 7.1 ms |

Attention steps of one block on the Neural Engine (_investigation_):

| Layout and grouping | Time | Memory traffic |
| --- | --- | --- |
| Original, all heads together | 4.25 ms | 147 MB |
| Original, one head at a time | 4.88 ms | 13 MB |
| Apple's, all heads together | 3.73 ms | 113 MB |
| Apple's, one head at a time | 2.89 ms | 8 MB |

One head at a time keeps the score tables in on-chip memory, but that alone did not make it faster,
so memory traffic is not the only limit. The cause of the remaining gap is unknown.
S. H. Bryngelson, ["Apple Neural Engine: Architecture, Programming, and
Performance"](https://arxiv.org/abs/2606.22283) is the most detailed public source found on how the
chip handles memory.

## Android

No phone has been measured. The bench is in `machine-learning/bench/android/`. Figures come from a
[conversion run](../../../machine-learning/bench/results/20261225T191611Z-c5b0ab3-android-convert/summary.md),
a [Mac CPU comparison](../../../machine-learning/bench/results/20261225T191640Z-c5b0ab3-android-host/summary.md)
and an
[emulator run](../../../machine-learning/bench/results/20261225T192535Z-f8396c5-android-emulator/summary.md),
which records no timing.

- The model converts to LiteRT at fp32 (346 MB) and with fp16 weights (175 MB). Probabilities differ
  from PyTorch fp32 by at most 1.2e-6 on one synthetic input.
- As converted, the GPU delegate takes 91 of about 1200 operations. RoPE's rotation builds rank-5
  tensors, which the delegate refuses. Attention one head at a time does not change that.
- Writing the rotation as a constant matrix product (`rank4`) removes every rank-5 tensor, and the
  delegate takes the whole graph.
- At fp16 GPU precision the output is NaN, for every variant, while fp32 precision matches PyTorch.
  This is on the emulator's OpenGL delegate; whether a phone's OpenCL delegate does the same is
  unknown, and it decides whether the faster precision is usable.
- The cause on the emulator is overflow in LayerNorm, which the converter writes as separate
  operators. The first one to fail is inside block 0's MLP: a deviation of 485 squares to 235,000,
  above float16's largest value of 65,504. A LayerNorm that divides each row by its largest
  deviation before squaring (`fp16trace.py fix`, `rank4` only) stays on the delegate in full, and
  its probabilities at fp16 GPU precision differ from PyTorch fp32 by at most 2.1e-5 on four
  synthetic inputs. Its latency has not been measured.
- On the Mac's CPU with 4 threads, LiteRT took 1.1 times as long as PyTorch for the model as
  published. `rank4` took 0.81 times as long as that published-model conversion, and the per-head
  rewrite 1.14 times as long. None of this predicts a phone.

## Fewer invocations

Today the macOS daemon calls its image classifier every 500 ms whether or not the screen changed
(`ScanLoopConfig.imageInterval`); its frame fingerprint gates only text recognition. A scan can also
be several tiles, each one model pass.

Candidates, cheapest first:

1. **Skip unchanged frames**, and within a changed frame, unchanged tiles.
2. **Skip flat tiles**: large backgrounds with little pixel variation.
3. **Skip text and OS chrome**: tiles that are walls of text or system interface.
4. **Find picture regions first** and classify only those, with classic computer vision
   (rectangles, edges) or a small detector such as a fine-tuned YOLO. Screen captures with
   rectangles of benign pictures can be generated synthetically to train it.

Questions to settle before building:

- Every skip is a way to miss content. Each gate needs a measured miss rate on synthetic
  composites: small pictures, pictures behind text, dark or low-contrast pictures, full-screen
  video.
- The gate must cost much less than the pass it saves. A detector is another model running on every
  changed frame, so measure 1 to 3 before training one.
- Text rectangles look like picture rectangles to a geometric detector.
- A skipped tile must keep its last verdict, not reset to allow.
- Ultralytics YOLO is AGPL-3.0; check the licence before depending on it.
- The macOS accessibility tree may already give image and text regions for some applications.

## Cheaper inference, later

Ranked by expected energy value; all gains are guesses.

1. Measure energy per part (attention, rotary embedding, MLP, patch embedding), not only time.
2. Simplify the rotary embedding: reorder q and k projection weights so pairs become two halves.
   Outputs stay the same.
3. Patch embedding as a pixel unshuffle plus a 1x1 convolution. Outputs stay the same.
4. Linear layers as 1x1 convolutions, the part of
   [Apple's layout](https://machinelearning.apple.com/research/neural-engine-transformers) not yet
   applied.
5. 8-bit weights. Outputs change slightly.
6. A smaller input such as 336 px. The largest cut in work, but it needs an accuracy evaluation.

Also open: the size of computation that stays on-chip on M1 to M4, Linux and Windows runtimes, and
every Android timing and energy figure.
