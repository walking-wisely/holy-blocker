# Bench run 20261225T163657Z-da414f2

Generated from the raw JSON files in this folder.

- code: `da414f25e20b303aebd08c2d5860151b3a871d10`
- bench source sha256: `fec02d42057978ce11a2f711c6d62addf3daecb4d48e6c3e0301439772fd3ccb`
- versions: torch 2.7.0, coremltools 9.0, numpy 2.5.5, Python 3.13.15, uv 0.12.5
- machine: Apple M5, macOS 27.2.1 (26B131), Xcode 27.3 (27C47)
- power: Battery Power, low power mode False
- model: Freepik/nsfw_image_detector @ `15b85477e4fd2000db76ae9aae0f89a72f95e2e3`
- arguments: `all --variant fp16-fused --cache-dir .cache/numpy-2.5.5 --seed-from .cache/hf/15b85477e4fd2000db76ae9aae0f89a72f95e2e3`

## Conversion

| variant | status | max prob diff | max logit diff | converted in run |
|---|---|---|---|---|
| fp16-fused | failed | - | - | 20261225T163657Z-da414f2 |

Differences are against PyTorch CPU fp32 on one seeded synthetic input, with Core ML on CPU_ONLY. They say nothing about GPU or Neural Engine numerics.

Workarounds applied: none

### fp16-fused error

```
Traceback (most recent call last):
  File "<repo>/machine-learning/bench/nsfwbench/convert.py", line 79, in _convert_one
    converted = ct.convert(
        traced,
    ...<5 lines>...
        compute_units=ct.ComputeUnit.CPU_ONLY,
    )
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/_converters_entry.py", line 646, in convert
    mlmodel = mil_convert(
        model,
    ...<12 lines>...
        states=states,
    )
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/converter.py", line 186, in mil_convert
    return _mil_convert(
        model,
    ...<5 lines>...
        **kwargs,
    )
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/converter.py", line 218, in _mil_convert
    proto, mil_program = mil_convert_to_proto(
                         ~~~~~~~~~~~~~~~~~~~~^
                            model,
                            ^^^^^^
    ...<3 lines>...
                            **kwargs
                            ^^^^^^^^
                         )
                         ^
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/converter.py", line 294, in mil_convert_to_proto
    prog = frontend_converter(model, **kwargs)
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/converter.py", line 106, in __call__
    return load(*args, **kwargs)
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/load.py", line 87, in load
    return _perform_torch_convert(converter, debug)
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/load.py", line 150, in _perform_torch_convert
    prog = converter.convert()
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/converter.py", line 1392, in convert
    convert_nodes(self.context, self.graph, early_exit=not has_states)
    ~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/ops.py", line 118, in convert_nodes
    raise e     # re-raise exception
    ^^^^^^^
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/ops.py", line 113, in convert_nodes
    convert_single_node(context, node)
    ~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/ops.py", line 174, in convert_single_node
    add_op(context, node)
    ~~~~~~^^^^^^^^^^^^^^^
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/ops.py", line 3066, in _int
    _cast(context, node, int, "int32")
    ~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "<repo>/machine-learning/bench/.venv/lib/python3.13/site-packages/coremltools/converters/mil/frontend/torch/ops.py", line 3048, in _cast
    res = mb.const(val=dtype(x.val), name=node.name)
                       ~~~~~^^^^^^^
TypeError: only 0-dimensional arrays can be converted to Python scalars
```
