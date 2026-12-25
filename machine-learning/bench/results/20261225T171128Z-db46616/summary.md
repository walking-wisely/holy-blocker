# Bench run 20261225T171128Z-db46616

Generated from the raw JSON files in this folder.

- code: `db4661664c64cdde4ac2dd6ceafa92eefe9fd8bd`
- bench source sha256: `e40d5c60067cad70e02b92b085aae7fc296dc9d9bc8c1c5faf54a9ab1a3a43e1`
- versions: torch 2.7.0, coremltools 9.0, numpy 2.3.5, Python 3.13.15, uv 0.12.5
- machine: Apple M5, macOS 27.2.1 (26B131), Xcode 27.3 (27C47)
- power: Battery Power, low power mode False
- model: Freepik/nsfw_image_detector @ `15b85477e4fd2000db76ae9aae0f89a72f95e2e3`
- arguments: `all --variant fp16-ane --variant fp16-fused`

## Conversion

| variant | status | max prob diff | max logit diff | converted in run |
|---|---|---|---|---|
| fp16-ane | converted | 3.44e-04 | 6.37e-02 | 20261225T171128Z-db46616 |
| fp16-fused | converted | 5.42e-04 | 1.11e-01 | 20261225T171128Z-db46616 |

Differences are against PyTorch CPU fp32 on one seeded synthetic input, with Core ML on CPU_ONLY. They say nothing about GPU or Neural Engine numerics.

Workarounds applied: 

- numpy 2.3.5 is locked below 2.4: with 2.5.5 coremltools 9.0 fails on an int op with 'only 0-dimensional arrays can be converted to Python scalars'

## MIL operations (constants omitted)

| op | fp16-ane | fp16-fused |
|---|---|---|
| add | 49 | 49 |
| concat | 37 | 25 |
| conv | 1 | 1 |
| einsum | 288 | 0 |
| expand_dims | 432 | 0 |
| layer_norm | 37 | 37 |
| linear | 85 | 85 |
| mul | 228 | 84 |
| reduce_mean | 1 | 1 |
| reshape | 61 | 73 |
| scaled_dot_product_attention | 0 | 12 |
| silu | 12 | 12 |
| slice_by_index | 529 | 97 |
| softmax | 144 | 0 |
| squeeze | 12 | 0 |
| stack | 24 | 24 |
| transpose | 337 | 49 |

## Operation placement

`MLComputePlan` is a prediction of where Core ML would run each operation, not an observation of what ran. Cost is its estimated relative weight, not a time. The table counts every non-constant operation.

| variant | compute units | non-constant ops | preferred on accelerator | off, but supported | off, unsupported | no prediction | unattributed |
|---|---|---|---|---|---|---|---|
| fp16-ane | CPU_AND_GPU | 2277 | 2277 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-ane | CPU_AND_NE | 2277 | 2277 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-fused | CPU_AND_GPU | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-fused | CPU_AND_NE | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |

### fp16-ane, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp16-ane, CPU_AND_NE: off the Neural Engine

No operation with a prediction is off it.

### fp16-fused, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp16-fused, CPU_AND_NE: off the Neural Engine

No operation with a prediction is off it.
