# Image classifier research (December 2026)

Desk research toward replacing the ViT-base classifier with a much lighter one. No model was
run. Every quality figure comes from a published source and most come from someone with a
stake in the result. This is input to a decision, not the decision.

## Findings

1. No neutral study compares the current open models head to head.
2. No model is at once light, three-tier, good on drawings, permissively licensed and proven.
3. How the screen is cut into images can matter more than the model. One screen monitor
   raised explicit screenshots rated high-risk from 8% to 61% by finding each picture and
   scoring it separately
   ([virtue-initiative PR 807](https://github.com/virtue-initiative/virtue-initiative/pull/807),
   338 screenshots, self-run, combined with other rules).
4. Figures from different test sets disagree widely. Falconsai catches 80% of explicit photos
   on one vendor's set and 97% on a Reddit-scraped set quoted by another.
5. Recall cannot be checked in-house (see [image-corpus-custody](../../decisions/image-corpus-custody.md)),
   so a choice can only be tested locally for speed, memory and false positives.

## Candidates

| Model | Architecture, fp32 size | Classes | Licence | Main doubt |
|---|---|---|---|---|
| [Celarvel-NSFW-Filter-1.1](https://huggingface.co/Celarvel/Celarvel-NSFW-Filter-1.1) | MobileNetV4, 32 MB (fp16 16 MB) | safe, borderline, NSFW per 32 px cell | Apache-2.0 | Published 2026-12-24; over-blocks |
| [viddexa mini](https://huggingface.co/viddexa/nsfw-detection-2-mini) / [nano](https://huggingface.co/viddexa/nsfw-detection-2-nano) | EfficientNet-B4 71 MB / B0 16 MB | safe, drawing, sexy, hentai, porn | Apache-2.0 | Only in-distribution LSPD figures |
| [NSFW Filter v6](https://huggingface.co/nsfw-filter/explicit-image-classifier) | ViT-tiny 384 px, 22 MB | explicit or not | PolyForm Noncommercial; $3,000 for companies | No suggestive tier; weeks old |
| [Freepik](https://huggingface.co/Freepik/nsfw_image_detector) | EVA-02-base 448 px, 173 MB | neutral, low, medium, high | MIT | About 6x the current compute per inference |
| [Marqo](https://huggingface.co/Marqo/nsfw-image-detection-384) | ViT-tiny 384 px, 22 MB | binary | Apache-2.0 | Blocks most ordinary anime art in one vendor test |
| [GantMan](https://github.com/GantMan/nsfw_model) | MobileNetV2, about 20 MB | drawings, hentai, neutral, porn, sexy | MIT | Old; weakest recall of the small options |

Ruled out: NudeNet (AGPL-3.0, low recall), Bumble Private Detector (large, narrow target),
AdamCodd, SigLIP2 fine-tunes and the current Falconsai (heavy), ShieldGemma 2 and LlavaGuard
(gigabytes, seconds per image), Apple SensitiveContentAnalysis (below).

### Celarvel 1.1, author's own test

Trained on photos, drawings and rendered screens. The author states the thresholds were tuned
on this test set, which holds 80 explicit and 17 suggestive photos. "Earlier" is the better of
Falconsai and NudeNet 320n.

| Set | Blocked | Earlier |
|---|---|---|
| Explicit photos on screens | 90% | 57% |
| Suggestive photos on screens | 78% | 37% |
| Drawn explicit on screens | 97% | 58% |
| Safe people on screens | 6% | 23% |

On single images from deepghs/nsfw_detect it blocks 17% of neutral photos, against 0.6% for
Falconsai.

### NSFW Filter v6 test

Run by the v6 author on 24,362 images; an AI judge labelled the photos and nobody checked them.

| Model | Explicit photos caught | Random safe photos blocked | Safe people blocked |
|---|---|---|---|
| Freepik, medium or high | 97.5% | 0.28% | 4.1% |
| v6 | 96.7% | 0.13% | 1.0% |
| Marqo | 87.5% | 0.59% | 3.4% |
| NSFWJS (GantMan) | 85.9% | 1.81% | 4.0% |
| Falconsai | 79.8% | 0.48% | 1.1% |
| NudeNet 640m | 64.7% | 0.17% | 1.3% |

v6 sees the whole image at 384 px and can miss a small explicit area.

## Independent evidence

- [UnsafeBench](https://arxiv.org/abs/2405.03486): covers NudeNet's old classifier and CLIP-based
  filters, none of the small candidates above.
- [Riccio et al. 2024](https://arxiv.org/abs/2409.17156): OpenNSFW2 and NudeNet reach about 95%
  recall on recent porn and flag 8-48% of nude art.
- [Leu et al., FAccT 2024](https://facctconference.org/static/papers24/facct24-78.pdf): the
  classifiers audited flag women far more often than men.
- [ICASSPW 2023](https://arxiv.org/abs/2312.16338): MobileNetV3-large matched larger backbones
  on LSPD, so a small network is not by itself a quality limit.
- [KidsNanny 2026](https://arxiv.org/abs/2603.16181), a competitor's paper: F1 on the sexual
  set of UnsafeBench is Freepik 81, NudeNet 76, AdamCodd 74, Falconsai 56.

## Android

TensorRT runs only on NVIDIA GPUs
([support matrix](https://docs.nvidia.com/deeplearning/tensorrt/support-matrix)); the Android
target is LiteRT, formerly TensorFlow Lite.

- Only GantMan ships an author-made `.tflite`. Freepik and Marqo have unvalidated community
  files. Celarvel, viddexa and v6 have none.
- Plain convolutional networks should convert most easily. ViTs need per-device delegate checks.
- [litert-torch](https://github.com/google-ai-edge/litert-torch) lists Linux only; from ONNX
  the route is [onnx2tf](https://github.com/PINTO0309/onnx2tf).
- Int8 can cost a lot of accuracy and needs calibration images; fp16 needs none.

## Mac

- None of the leading candidates has a Core ML package. coremltools converts from PyTorch, not
  ONNX.
- ONNX Runtime's [CoreML provider](https://onnxruntime.ai/docs/execution-providers/CoreML-ExecutionProvider.html)
  does not list HardSwish or QuantizeLinear, so some graphs may split across CPU and accelerator.
- An [open ONNX Runtime PR](https://github.com/microsoft/onnxruntime/pull/34592) describes a
  native memory leak with some attention graphs; a long-running ViT needs a soak test.
- Apple's [SensitiveContentAnalysis](https://developer.apple.com/documentation/sensitivecontentanalysis)
  needs a paid-account entitlement, is not listed for Developer ID distribution, and is off
  unless the user enables the system warning.

## Proposed next step

Run Celarvel 1.1, NSFW Filter v6 and viddexa nano and mini on the Mac beside the current model.
Measure time per frame, memory and false positives on ordinary screens. Celarvel is the first
to try: its three classes match the safe, sexy and explicit tiers and it was built for whole
screens. v6 is the comparison for explicit-only quality, subject to its licence.
