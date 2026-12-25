# One-off investigations

Scripts kept for reference. Each answered one question while the Neural Engine attention variant
was being studied. They are unmaintained, untested, and have not been run since their paths were
changed to be relative to the bench, so nothing here is a reproduced result.

Run one from the bench directory, for example `uv run --locked python investigations/split/split.py`,
after `bench.py fetch`. They write their outputs next to themselves. Those outputs are ignored by
git.

| Script                | Question                                                                                  |
| --------------------- | ----------------------------------------------------------------------------------------- |
| `split/split.py`      | What do the parts of one transformer block cost on the Neural Engine and the GPU?          |
| `split/place.py`      | Where does Core ML plan to run each of those converted parts? Run after `split.py`.        |
| `split/prefix.py`     | How does time grow as the stages of a block are added one by one?                          |
| `split/flame.py`      | Draws `flamegraph.svg` from the outputs of `split.py` and `prefix.py`.                     |
| `split/sweep.py`      | How does attention time scale with sequence length, with 1 and 12 heads?                   |
| `split/steps.py`      | Which step of attention (loading q and k, the product, softmax, the v product) is costly?  |
| `counters/grid.py`    | Do the attention layout and per-head splitting change time and Neural Engine traffic?      |
| `counters/measure.py` | Which energy and bandwidth channels does libIOReport report for the whole model?           |
| `trace/run.py`        | The predict loop that was recorded with `xctrace`: `run.py <mlpackage> <compute units>`.   |
| `trace/parse.py`      | What did the Neural Engine and GPU hardware intervals in the exported traces show?         |

`trace/parse.py` reads `<compute units>.ane-hw-intervals.xml` and
`<compute units>.metal-gpu-intervals.xml` from its own folder. The `xctrace` record and export
commands were not saved. `counters/ioreport.py` is the earlier reader the two `counters` scripts
import; the bench uses `nsfwbench/ioreport.py`.

`split/flamegraph.svg` shows one M5 run of `split.py` and `prefix.py`. A block is measured as
slices and multiplied by 12, so the parts do not add up exactly to the whole model.
