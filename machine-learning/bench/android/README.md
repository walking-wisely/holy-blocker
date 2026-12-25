# Android bench for Freepik/nsfw_image_detector

Converts the model pinned by the [Core ML bench](../README.md) to LiteRT (`.tflite`) with
litert-torch, then runs Google's `benchmark_model` and `run_model` on an Android device and records
which operations the accelerator takes, latency, memory and whether the output still matches
PyTorch.

Needs an Apple Silicon Mac, [uv](https://docs.astral.sh/uv/), `adb`, an `arm64-v8a` device and about
3 GB of free disk. LiteRT binaries (2.5.0) are pinned by bucket generation and sha256 in
`androidbench/pins.py`, Python packages in `uv.lock`, weights by the Core ML bench.

## Reproduce

From this directory:

```sh
uv sync --locked
uv run --locked pytest                        # no model, network or device
uv run --locked python android.py fetch       # weights and LiteRT binaries into .cache/
uv run --locked python android.py convert     # .tflite files, parity, op list
uv run --locked python android.py host        # PyTorch CPU against LiteRT CPU on this Mac
uv run --locked python android.py run --serial <serial or ip:port>
uv run --locked python android.py summarize ../results/<run id>
```

`--serial` is required so that no device is picked by accident, and is never written to a results
file. `--variant` (repeatable) picks models, `--backend` picks `cpu`, `gpu-fp16`, `gpu-fp32` or
`npu`; the default is all of both. `run` copies everything into its own folder under
`/data/local/tmp` and removes it afterwards. It installs no app.

## Variants

`{fp32,fp16}-{fused,perhead,rank4}`. fp16 is the fp32 file with its weights cast to float16.

| Name      | Model                                                                                  |
| --------- | -------------------------------------------------------------------------------------- |
| `fused`   | as published                                                                           |
| `perhead` | attention one head at a time, channels first (`../nsfwbench/ane_attention.py`)         |
| `rank4`   | as published, with RoPE's pairwise swap written as a constant matrix product           |

`fused` and `perhead` keep timm's RoPE, which builds rank-5 tensors. The GPU delegate refuses those
operations.

## NPU

| Chip vendor   | What `npu` does                                                                                |
| ------------- | ---------------------------------------------------------------------------------------------- |
| Qualcomm      | compiles on the device; needs `--vendor-libs` with the QNN libraries, else skipped             |
| MediaTek      | compiles on the device with the libraries the phone has, plus any in `--vendor-libs`           |
| Google Tensor | skipped: LiteRT takes only models compiled ahead of time for it, which this bench does not do  |
| Others        | skipped: LiteRT has no NPU runtime for them                                                    |

The Qualcomm libraries come from Qualcomm's QAIRT SDK under Qualcomm's licence, so this bench does
not download them. The list of files is in Google's
[fetch_qualcomm_library.sh](https://github.com/google-ai-edge/litert-samples/tree/main/samples/litert/image_segmentation/kotlin_npu/android/litert_npu_runtime_libraries):
`libQnnSystem.so`, `libQnnHtp.so`, and the `Stub` and `Skel` pair for the chip's HTP version, all
from SDK 2.50. No NPU path has been run on hardware.

## Reading the results

- **Verdict** is `full`, `partial` or `cpu-only` from LiteRT's partition report. A delegate that
  does not start leaves the model on the CPU without failing, so read the node count next to the
  time.
- **Output check** runs one synthetic input on the same backend and compares probabilities with
  PyTorch fp32. It is not an accuracy measurement.
- **Footprint** is `benchmark_model`'s growth in process memory. **Peak RSS** is `VmHWM` of the
  `run_model` process. Neither is known to include GPU or NPU driver memory.
- **Emulator** runs record no timings. They show that a model loads, what the delegate refuses
  and process memory. The emulator's GPU delegate uses OpenGL, a phone's normally OpenCL.
- TensorFlow's `Analyzer(gpu_compatibility=True)` (2.22.1) reported the `fused` model as compatible
  with the GPU delegate, which the LiteRT delegate then refused in part, so it is not used here.
- **`host`** times are Mac CPU times. They show what the format costs against PyTorch on the same
  cores, not what a phone does.

## Float16 trace

`fp16trace.py` looks for the operator where a converted model stops working in float16.

```sh
uv run --locked python fp16trace.py mac                       # emulated float16 on this Mac
uv run --locked python fp16trace.py device --serial <serial> --op 81 --op 82
uv run --locked python fp16trace.py fix                       # convert with the scaled LayerNorm
```

`mac` runs the graph operator by operator beside float32: `ieee`, `ftz` (subnormals flushed to
zero), `ftz-sums` (sums also rounded every four terms) and `naive-softmax` (no maximum
subtracted). `device` cuts the model after each `--op` and runs the piece on the device.

The published graph overflows in the LayerNorm inside block 0's SwiGLU MLP (operator 82 of
`fp32-rank4`): a deviation of 485 is squared. The emulator's GPU delegate returns NaN there, and
it reaches the output. `androidbench/scaled_norm.py` divides each row by its largest
deviation first; `fix` writes `fp32-rank4-scalednorm.tflite` into the cache, and `--model` traces
it. No timing or phone run of that model exists.

## Phone settings

- Developer options on, then USB debugging. Accept the computer's key on the phone.
- Without a cable (Android 11 and later): Developer options, Wireless debugging, "Pair device with
  pairing code", then `adb pair <ip:port>` and `adb connect <ip:port>`
  ([adb docs](https://developer.android.com/tools/adb)). Pairing and connecting use different ports.
- Battery saver and any vendor "performance" or "game" mode off. Screen on, with the timeout at its
  longest. Nothing else running.
- For repeatable times, leave the phone unplugged and resting at room temperature. Each run records
  battery level, temperature, power source and thermal status before and after.

No root, unlocked bootloader or app install is needed.

## Battery energy over wireless adb

Not implemented, and none of it has been tried. A cable charges the phone and hides the drain, so
connect over Wi-Fi and unplug.

1. **Battery counters** with Perfetto's `android.power` data source
   ([docs](https://perfetto.dev/docs/data-sources/battery-counters)): poll
   `BATTERY_COUNTER_CURRENT` and `BATTERY_COUNTER_VOLTAGE`, integrate their product over a window of
   scans paced at a fixed rate, and subtract an idle window. Google says the counters are available
   on most Pixel phones; other phones may report them coarsely or not at all. The same source can
   read on-device power rails (`collect_power_rails`), which most production phones do not expose.
2. **Charge counter** from `adb shell dumpsys battery`, before and after a long window. Coarser, so
   it needs windows of many minutes.

The Wi-Fi link and the screen draw power too, which is why the idle window has to be measured in the
same state.

## What a run holds

`../results/<UTC time>-<commit>-android-<kind>/`:

| File                    | Content                                                                  |
| ----------------------- | ------------------------------------------------------------------------ |
| `manifest.json`         | commit and dirty flag, Mac, packages, model and binary hashes, arguments; for a device: chip, Android version, memory, ABI |
| `convert.json`          | per variant: status or error, size, sha256, parity, operations, those touching rank 5 or more |
| `host.json`             | per model: median, fastest and slowest predict on the Mac                |
| `runs.json`             | per variant and backend: flags, verdict, node counts, refused operations, timings, memory, output check, battery and thermal state |
| `logs/`                 | `benchmark_model` output, scrubbed; timing lines removed on an emulator  |
| `summary.md`            | generated from the JSON above                                            |

Weights, `.tflite` files and downloads stay in `.cache/`.

## Quantized variants

Not built. Weight-only int8 is one recipe call in `litert_quantizer` (`dynamic_wi8_afp32`) added as a
third precision in `androidbench/convert.py`. It changes outputs, so it needs an accuracy evaluation
before adoption, and whether each delegate takes the resulting operations is unknown. Static int8
also needs calibration images, which have to be chosen under the image corpus rules.
