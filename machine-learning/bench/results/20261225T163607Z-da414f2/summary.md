# Bench run 20261225T163607Z-da414f2

Generated from the raw JSON files in this folder.

- code: `da414f25e20b303aebd08c2d5860151b3a871d10`
- bench source sha256: `fec02d42057978ce11a2f711c6d62addf3daecb4d48e6c3e0301439772fd3ccb`
- versions: torch 2.7.0, coremltools 9.0, numpy 2.3.5, Python 3.13.15, uv 0.12.5
- machine: Apple M5, macOS 27.2.1 (26B131), Xcode 27.3 (27C47)
- power: Battery Power, low power mode False
- model: Freepik/nsfw_image_detector @ `15b85477e4fd2000db76ae9aae0f89a72f95e2e3`
- arguments: `all`

## Conversion

| variant | status | max prob diff | max logit diff | converted in run |
|---|---|---|---|---|
| fp16-decomposed | converted | 5.42e-04 | 1.11e-01 | 20261225T163607Z-da414f2 |
| fp16-fused | converted | 5.42e-04 | 1.11e-01 | 20261225T163607Z-da414f2 |
| fp32-decomposed | converted | 4.42e-09 | 1.31e-06 | 20261225T163607Z-da414f2 |
| fp32-fused | converted | 4.42e-09 | 1.31e-06 | 20261225T163607Z-da414f2 |

Differences are against PyTorch CPU fp32 on one seeded synthetic input, with Core ML on CPU_ONLY. They say nothing about GPU or Neural Engine numerics.

Workarounds applied: 

- numpy 2.3.5 is locked below 2.4: with 2.5.5 coremltools 9.0 fails on an int op with 'only 0-dimensional arrays can be converted to Python scalars'

## MIL operations (constants omitted)

| op | fp16-decomposed | fp16-fused | fp32-decomposed | fp32-fused |
|---|---|---|---|---|
| add | 49 | 49 | 49 | 49 |
| concat | 25 | 25 | 25 | 25 |
| conv | 1 | 1 | 1 | 1 |
| layer_norm | 37 | 37 | 37 | 37 |
| linear | 85 | 85 | 85 | 85 |
| matmul | 24 | 0 | 24 | 0 |
| mul | 96 | 84 | 96 | 84 |
| reduce_mean | 1 | 1 | 1 | 1 |
| reshape | 73 | 73 | 73 | 73 |
| scaled_dot_product_attention | 0 | 12 | 0 | 12 |
| silu | 12 | 12 | 12 | 12 |
| slice_by_index | 97 | 97 | 97 | 97 |
| softmax | 12 | 0 | 12 | 0 |
| stack | 24 | 24 | 24 | 24 |
| transpose | 49 | 49 | 49 | 49 |

## Operation placement

`MLComputePlan` is a prediction of where Core ML would run each operation, not an observation of what ran. Cost is its estimated relative weight, not a time. The table counts every non-constant operation.

Cost weights are not comparable between fused and decomposed variants: `scaled_dot_product_attention` is weighted 0.55% to 2.87% across these plans, and the same attention written as `matmul` and `softmax` 18.64% to 50.57%. The fused weight appears to under-count the work.

| variant | compute units | non-constant ops | preferred on accelerator | off, but supported | off, unsupported | no prediction | unattributed |
|---|---|---|---|---|---|---|---|
| fp16-decomposed | CPU_AND_GPU | 585 | 585 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-decomposed | CPU_AND_NE | 585 | 585 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-fused | CPU_AND_GPU | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-fused | CPU_AND_NE | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp32-decomposed | CPU_AND_GPU | 585 | 585 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp32-decomposed | CPU_AND_NE | 585 | 0 (0.00%) | 0 (0.00%) | 585 (99.99%) | 0 (0.00%) | 0 |
| fp32-fused | CPU_AND_GPU | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp32-fused | CPU_AND_NE | 549 | 0 (0.00%) | 0 (0.00%) | 549 (99.99%) | 0 (0.00%) | 0 |

### fp16-decomposed, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp16-decomposed, CPU_AND_NE: off the Neural Engine

No operation with a prediction is off it.

### fp16-fused, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp16-fused, CPU_AND_NE: off the Neural Engine

No operation with a prediction is off it.

### fp32-decomposed, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp32-decomposed, CPU_AND_NE: off the Neural Engine

| op | model part | support | count | cost weight |
|---|---|---|---|---|
| ios18.linear | mlp | unsupported | 36 | 38.55% |
| ios18.matmul | attention | unsupported | 24 | 26.07% |
| ios18.linear | attention | unsupported | 48 | 16.92% |
| ios18.transpose | attention | unsupported | 48 | 6.31% |
| ios18.softmax | attention | unsupported | 12 | 3.11% |
| ios18.mul | attention | unsupported | 84 | 1.63% |
| ios18.mul | mlp | unsupported | 12 | 1.37% |
| ios18.reshape | attention | unsupported | 72 | 1.17% |
| ios18.slice_by_index | attention | unsupported | 96 | 1.17% |
| ios18.add | other | unsupported | 25 | 0.58% |
| ios18.add | attention | unsupported | 24 | 0.56% |
| ios18.layer_norm | mlp | unsupported | 12 | 0.52% |
| ios18.silu | mlp | unsupported | 12 | 0.52% |
| ios18.concat | attention | unsupported | 24 | 0.51% |
| ios18.layer_norm | other | unsupported | 25 | 0.39% |
| stack | attention | unsupported | 24 | 0.29% |
| ios18.transpose | patch_embed | unsupported | 1 | 0.13% |
| ios18.conv | patch_embed | unsupported | 1 | 0.13% |
| ios18.concat | other | unsupported | 1 | 0.02% |
| ios18.reshape | patch_embed | unsupported | 1 | 0.02% |
| ios18.slice_by_index | other | unsupported | 1 | 0.02% |
| ios18.linear | other | unsupported | 1 | 0.01% |
| ios16.reduce_mean | other | unsupported | 1 | 0.01% |

### fp32-fused, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp32-fused, CPU_AND_NE: off the Neural Engine

| op | model part | support | count | cost weight |
|---|---|---|---|---|
| ios18.linear | mlp | unsupported | 36 | 54.33% |
| ios18.linear | attention | unsupported | 48 | 23.85% |
| ios18.transpose | attention | unsupported | 48 | 8.89% |
| ios18.mul | mlp | unsupported | 12 | 1.93% |
| ios18.mul | attention | unsupported | 72 | 1.93% |
| ios18.reshape | attention | unsupported | 72 | 1.64% |
| ios18.slice_by_index | attention | unsupported | 96 | 1.64% |
| ios18.add | other | unsupported | 25 | 0.82% |
| ios18.add | attention | unsupported | 24 | 0.79% |
| ios18.layer_norm | mlp | unsupported | 12 | 0.73% |
| ios18.silu | mlp | unsupported | 12 | 0.73% |
| ios18.concat | attention | unsupported | 24 | 0.72% |
| ios18.layer_norm | other | unsupported | 25 | 0.55% |
| ios18.scaled_dot_product_attention | attention | unsupported | 12 | 0.55% |
| stack | attention | unsupported | 24 | 0.41% |
| ios18.transpose | patch_embed | unsupported | 1 | 0.18% |
| ios18.conv | patch_embed | unsupported | 1 | 0.18% |
| ios18.concat | other | unsupported | 1 | 0.03% |
| ios18.reshape | patch_embed | unsupported | 1 | 0.02% |
| ios18.slice_by_index | other | unsupported | 1 | 0.02% |
| ios18.linear | other | unsupported | 1 | 0.01% |
| ios16.reduce_mean | other | unsupported | 1 | 0.01% |
