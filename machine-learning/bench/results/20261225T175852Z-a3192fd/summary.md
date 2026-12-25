# Bench run 20261225T175852Z-a3192fd

Generated from the raw JSON files in this folder.

- code: `a3192fd9b82e1406b544895fac64c6e148d336f6`
- bench source sha256: `9b1bd5679f8e75ba98225e92fb0fb2a79663f3e051bc17e8de24d90aef94ef08`
- versions: torch 2.7.0, coremltools 9.0, numpy 2.3.5, Python 3.13.15, uv 0.12.5
- machine: Apple M5, macOS 27.2.1 (26B131), Xcode 27.3 (27C47)
- power: Battery Power, low power mode False
- model: Freepik/nsfw_image_detector @ `15b85477e4fd2000db76ae9aae0f89a72f95e2e3`
- arguments: `all`

## Conversion

| variant | status | max prob diff | max logit diff | converted in run |
|---|---|---|---|---|
| fp16-ane | converted | 3.44e-04 | 6.37e-02 | 20261225T175852Z-a3192fd |
| fp16-decomposed | converted | 5.42e-04 | 1.11e-01 | 20261225T175852Z-a3192fd |
| fp16-fused | converted | 5.42e-04 | 1.11e-01 | 20261225T175852Z-a3192fd |
| fp32-decomposed | converted | 4.42e-09 | 1.31e-06 | 20261225T175852Z-a3192fd |
| fp32-fused | converted | 4.42e-09 | 1.31e-06 | 20261225T175852Z-a3192fd |

Differences are against PyTorch CPU fp32 on one seeded synthetic input, with Core ML on CPU_ONLY. They say nothing about GPU or Neural Engine numerics.

Workarounds applied: 

- numpy 2.3.5 is locked below 2.4: with 2.5.5 coremltools 9.0 fails on an int op with 'only 0-dimensional arrays can be converted to Python scalars'

## MIL operations (constants omitted)

| op | fp16-ane | fp16-decomposed | fp16-fused | fp32-decomposed | fp32-fused |
|---|---|---|---|---|---|
| add | 49 | 49 | 49 | 49 | 49 |
| concat | 37 | 25 | 25 | 25 | 25 |
| conv | 1 | 1 | 1 | 1 | 1 |
| einsum | 288 | 0 | 0 | 0 | 0 |
| expand_dims | 432 | 0 | 0 | 0 | 0 |
| layer_norm | 37 | 37 | 37 | 37 | 37 |
| linear | 85 | 85 | 85 | 85 | 85 |
| matmul | 0 | 24 | 0 | 24 | 0 |
| mul | 228 | 96 | 84 | 96 | 84 |
| reduce_mean | 1 | 1 | 1 | 1 | 1 |
| reshape | 61 | 73 | 73 | 73 | 73 |
| scaled_dot_product_attention | 0 | 0 | 12 | 0 | 12 |
| silu | 12 | 12 | 12 | 12 | 12 |
| slice_by_index | 529 | 97 | 97 | 97 | 97 |
| softmax | 144 | 12 | 0 | 12 | 0 |
| squeeze | 12 | 0 | 0 | 0 | 0 |
| stack | 24 | 24 | 24 | 24 | 24 |
| transpose | 337 | 49 | 49 | 49 | 49 |

## Operation placement

`MLComputePlan` is a prediction of where Core ML would run each operation, not an observation of what ran. Cost is its estimated relative weight, not a time. The table counts every non-constant operation.

Cost weights are not comparable between fused and decomposed variants: `scaled_dot_product_attention` is weighted 0.55% to 2.87% across these plans, and the same attention written as `matmul` and `softmax` 18.64% to 50.57%. The fused weight appears to under-count the work.

| variant | compute units | non-constant ops | preferred on accelerator | off, but supported | off, unsupported | no prediction | unattributed |
|---|---|---|---|---|---|---|---|
| fp16-ane | CPU_AND_GPU | 2277 | 2277 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-ane | CPU_AND_NE | 2277 | 2277 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-decomposed | CPU_AND_GPU | 585 | 585 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-decomposed | CPU_AND_NE | 585 | 585 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-fused | CPU_AND_GPU | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp16-fused | CPU_AND_NE | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp32-decomposed | CPU_AND_GPU | 585 | 585 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp32-decomposed | CPU_AND_NE | 585 | 0 (0.00%) | 0 (0.00%) | 585 (99.99%) | 0 (0.00%) | 0 |
| fp32-fused | CPU_AND_GPU | 549 | 549 (100.00%) | 0 (0.00%) | 0 (0.00%) | 0 (0.00%) | 0 |
| fp32-fused | CPU_AND_NE | 549 | 0 (0.00%) | 0 (0.00%) | 549 (99.99%) | 0 (0.00%) | 0 |

### fp16-ane, CPU_AND_GPU: off the GPU

No operation with a prediction is off it.

### fp16-ane, CPU_AND_NE: off the Neural Engine

No operation with a prediction is off it.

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

## Latency and DRAM traffic

3 repeats of 8 s per row, in rotated order, each after loading the model, 5 warm-up predicts and a 1 s pause. Compute units are the ones requested from Core ML, not an observation of where operations ran. Differences are against PyTorch CPU fp32 on the seeded synthetic input, on the compute units of the row.

| variant | compute units | predicts | median ms | repeat medians ms | max prob diff | unit read MB | unit write MB | all read MB | all write MB | top bucket | coverage |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fp32-fused | CPU_AND_GPU | 273 | 88.08 | 87.82 to 88.42 | 1.66e-08 | 749 to 1111 | 671 to 1032 | 993 to 1344 | 752 to 1104 | 0.00% | 98.63% |
| fp32-fused | CPU_AND_NE | 125 | 193.87 | 193.20 to 194.53 | 1.70e-08 | 0 to 194 | 0 to 194 | 3049 to 3825 | 1894 to 2676 | 0.00% | 0.00% |
| fp16-fused | CPU_AND_GPU | 981 | 24.33 | 24.18 to 24.70 | 1.08e-05 | 229 to 330 | 227 to 328 | 293 to 391 | 252 to 350 | 0.00% | 98.58% |
| fp16-fused | CPU_AND_NE | 317 | 75.90 | 75.69 to 76.26 | 2.33e-05 | 1090 to 1166+ | 920 to 996+ | 1360 to 1664 | 1080 to 1384 | 26.23% | 99.99% |
| fp32-decomposed | CPU_AND_GPU | 275 | 87.70 | 87.35 to 88.21 | 1.66e-08 | 700 to 1060 | 660 to 1019 | 939 to 1290 | 746 to 1097 | 0.00% | 98.66% |
| fp32-decomposed | CPU_AND_NE | 131 | 185.49 | 184.97 to 185.73 | 1.70e-08 | 0 to 186 | 0 to 186 | 2427 to 3172 | 1391 to 2136 | 0.00% | 0.00% |
| fp16-decomposed | CPU_AND_GPU | 990 | 24.18 | 24.16 to 24.20 | 1.08e-05 | 211 to 311 | 209 to 309 | 269 to 367 | 232 to 329 | 0.00% | 98.50% |
| fp16-decomposed | CPU_AND_NE | 310 | 77.55 | 77.48 to 77.61 | 1.23e-05 | 1174 to 1252+ | 904 to 981+ | 1351 to 1662 | 993 to 1304 | 22.86% | 99.99% |
| fp16-ane | CPU_AND_GPU | 608 | 39.41 | 39.34 to 39.52 | 1.05e-05 | 215 to 376 | 273 to 435 | 329 to 487 | 340 to 498 | 0.00% | 98.51% |
| fp16-ane | CPU_AND_NE | 411 | 58.51 | 58.38 to 58.68 | 2.70e-05 | 155 to 214 | 33 to 92 | 229 to 463 | 30 to 264 | 0.00% | 100.00% |

Traffic is MB (1e6 bytes) per predict, and an estimate. It comes from sampled bandwidth histograms of the private libIOReport library, not from byte counters: each range spans the bucket edges, and `+` means samples fell in the top bucket, so the upper figure can be too low. `unit` is the GPU (`AGX`) or Neural Engine (`ANE0`) channel, `all` the memory controller (`AMCC`). Both include other processes using them. The `ANE0` buckets stop at 32 GB/s, so compare compute units on `AMCC`. `coverage` is the fewest samples a channel had relative to `AMCC`, `unknown` if either is missing. The lower figure counts missing samples as idle, the upper one does not; a channel with none counts as 0 to one bucket width. `-` means the channel is absent.
