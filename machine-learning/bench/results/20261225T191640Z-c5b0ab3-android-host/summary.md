# Format overhead on the Mac CPU

Apple M5, 4 threads. These are Mac figures, not phone figures.

| Model | Median ms | Min ms | Max ms | Predicts |
| --- | --- | --- | --- | --- |
| torch-fused-fp32 | 204.8 | 195.1 | 215.1 | 15 |
| torch-perhead-fp32 | 264.2 | 259.8 | 278.9 | 15 |
| litert-fp32-fused | 227.9 | 223.4 | 239.1 | 15 |
| litert-fp16-fused | 230.1 | 224.1 | 241.4 | 15 |
| litert-fp32-perhead | 260.6 | 255.7 | 269.7 | 15 |
| litert-fp16-perhead | 262.0 | 255.3 | 283.1 | 15 |
| litert-fp32-rank4 | 186.1 | 179.2 | 189.8 | 15 |
| litert-fp16-rank4 | 187.5 | 185.0 | 199.1 | 15 |
