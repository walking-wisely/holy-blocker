# Android benchmark run

Chip: AOSP ranchu, Android 16.

**Emulator.** This run shows that the models load, which operations the delegate takes and how much memory the process holds. No timing is recorded.

| Variant | Backend | Verdict | Nodes on accelerator | Footprint MB | Peak RSS MB | Output check |
| --- | --- | --- | --- | --- | --- | --- |
| fp32-fused | cpu | cpu | - | 761.9 | 800.6 | 4.5e-09 |
| fp32-fused | gpu-fp16 | partial | 91 / 1213 | 890.2 | 928.9 | failed |
| fp32-fused | gpu-fp32 | partial | 91 / 1213 | 966.4 | 1004.4 | 7.1e-09 |
| fp16-fused | cpu | cpu | - | 660.5 | 698.9 | 1.2e-06 |
| fp16-fused | gpu-fp16 | partial | 91 / 1299 | 727.8 | 765.6 | failed |
| fp16-fused | gpu-fp32 | partial | 91 / 1299 | 803.5 | 842.0 | 1.2e-06 |
| fp32-perhead | cpu | cpu | - | 731.4 | 769.1 | 5.5e-09 |
| fp32-perhead | gpu-fp16 | partial | 332 / 4105 | 834.8 | 873.1 | failed |
| fp32-perhead | gpu-fp32 | partial | 332 / 4105 | 871.9 | 909.8 | 3.5e-09 |
| fp16-perhead | cpu | cpu | - | 712.8 | 750.7 | 1.2e-06 |
| fp16-perhead | gpu-fp16 | partial | 332 / 4191 | 673.0 | 710.9 | failed |
| fp16-perhead | gpu-fp32 | partial | 332 / 4191 | 709.1 | 747.4 | 1.2e-06 |
| fp32-rank4 | cpu | cpu | - | 731.6 | 769.5 | 4.5e-09 |
| fp32-rank4 | gpu-fp16 | full | 1069 / 1069 | 939.2 | 977.7 | failed |
| fp32-rank4 | gpu-fp32 | full | 1069 / 1069 | 1186.6 | 1224.8 | 7.1e-09 |
| fp16-rank4 | cpu | cpu | - | 568.6 | 606.5 | 1.2e-06 |
| fp16-rank4 | gpu-fp16 | full | 1156 / 1156 | 776.5 | 814.3 | failed |
| fp16-rank4 | gpu-fp32 | full | 1156 / 1156 | 1024.1 | 1061.8 | 1.2e-06 |

## Refused by the delegate

| Variant | Backend | Op | Reason | Log lines |
| --- | --- | --- | --- | --- |
| fp32-fused | gpu-fp16 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp32-fused | gpu-fp16 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp32-fused | gpu-fp32 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp32-fused | gpu-fp32 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp16-fused | gpu-fp16 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp16-fused | gpu-fp16 | DEQUANTIZE | - | 1 |
| fp16-fused | gpu-fp16 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp16-fused | gpu-fp32 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp16-fused | gpu-fp32 | DEQUANTIZE | - | 1 |
| fp16-fused | gpu-fp32 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp32-perhead | gpu-fp16 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp32-perhead | gpu-fp16 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp32-perhead | gpu-fp32 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp32-perhead | gpu-fp32 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp16-perhead | gpu-fp16 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp16-perhead | gpu-fp16 | DEQUANTIZE | - | 1 |
| fp16-perhead | gpu-fp16 | RESHAPE | Tensor dimensions must be less than 5. | 72 |
| fp16-perhead | gpu-fp32 | CONCATENATION | Tensor dimensions must be less than 5. | 24 |
| fp16-perhead | gpu-fp32 | DEQUANTIZE | - | 1 |
| fp16-perhead | gpu-fp32 | RESHAPE | Tensor dimensions must be less than 5. | 72 |

## Failures

- fp32-fused gpu-fp16 output check: non-finite output: [nan, nan, nan, nan]
- fp16-fused gpu-fp16 output check: non-finite output: [nan, nan, nan, nan]
- fp32-perhead gpu-fp16 output check: non-finite output: [nan, nan, nan, nan]
- fp16-perhead gpu-fp16 output check: non-finite output: [nan, nan, nan, nan]
- fp32-rank4 gpu-fp16 output check: non-finite output: [nan, nan, nan, nan]
- fp16-rank4 gpu-fp16 output check: non-finite output: [nan, nan, nan, nan]

## Skipped

- npu: LiteRT ships no NPU runtime for this chip vendor
