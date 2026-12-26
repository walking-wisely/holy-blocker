# LiteRT conversion

| Variant | Status | MB | Ops | Max prob diff vs PyTorch fp32 |
| --- | --- | --- | --- | --- |
| fp32-fused | converted | 346 | 1213 | 9.0e-09 |
| fp16-fused | converted | 175 | 1299 | 1.2e-06 |
| fp32-perhead | converted | 347 | 4105 | 7.2e-09 |
| fp16-perhead | converted | 176 | 4191 | 1.2e-06 |
| fp32-rank4 | converted | 346 | 1069 | 9.0e-09 |
| fp16-rank4 | converted | 175 | 1156 | 1.2e-06 |

## Ops touching a tensor of rank 5 or more

| Variant | Op | Count |
| --- | --- | --- |
| fp32-fused | CONCATENATION | 24 |
| fp32-fused | RESHAPE | 72 |
| fp16-fused | CONCATENATION | 24 |
| fp16-fused | RESHAPE | 72 |
| fp32-perhead | CONCATENATION | 24 |
| fp32-perhead | RESHAPE | 72 |
| fp16-perhead | CONCATENATION | 24 |
| fp16-perhead | RESHAPE | 72 |
