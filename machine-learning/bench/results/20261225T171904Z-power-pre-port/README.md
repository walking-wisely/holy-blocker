# Power rails at one scan per second

Apple M5, macOS 27.2.1, on battery, 1 scan/s requested (1.01 achieved), three rotated repeats of
60 s. `runs.json` was produced by the script that preceded the `power` stage, so there is no
manifest and it cannot be re-summarized with `bench.py summarize`. In it, `units` is the condition:
`gpu` and `ne` are `fp16-fused` on `CPU_AND_GPU` and `CPU_AND_NE`, `ne-rewrite` is `fp16-ane` on
`CPU_AND_NE`. `seconds` is how long the load process ran, including the pause before the window.

Mean watts over the three repeats, as estimated by `powermetrics`:

| condition  | CPU   | GPU   | ANE   | GPU+ANE over idle, W (repeats) | J per scan |
| ---------- | ----- | ----- | ----- | ------------------------------ | ---------- |
| idle       | 2.809 | 0.029 | 0.000 | -                              | -          |
| gpu        | 2.417 | 0.446 | 0.000 | 0.417 (0.408 to 0.424)         | 0.413      |
| ne         | 1.878 | 0.006 | 0.244 | 0.222 (0.177 to 0.244)         | 0.219      |
| ne-rewrite | 1.948 | 0.007 | 0.235 | 0.213 (0.170 to 0.234)         | 0.211      |

The third idle run had other activity (CPU 4.5 W, GPU 0.074 W), which gives the low end of the
`ne` ranges. CPU power is left out of the energy figure: it was higher at idle than with the model
running, so combined power minus idle came out negative for the Neural Engine. The figure therefore
does not include CPU or DRAM energy.
