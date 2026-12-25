import json, time, warnings, collections
from pathlib import Path
import numpy as np, torch, coremltools as ct
from torch import nn
from coremltools.models.compute_plan import MLComputePlan
warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent

class Attn(nn.Module):
    def forward(self, q, k, v):
        a = (q * 0.125) @ k.transpose(-2, -1)
        x = a.softmax(-1) @ v
        return x.sum(dim=[0, 1, 2, 3])

rows = []
for n in (129, 257, 385, 513, 641, 769, 897, 1025, 1281):
    for heads in (1, 12):
        shape = (1, heads, n, 64)
        x = tuple(torch.randn(shape, generator=torch.Generator().manual_seed(i)) for i in range(3))
        traced = torch.jit.trace(Attn().eval(), x, check_trace=False)
        model = ct.convert(traced, inputs=[ct.TensorType(name=s, shape=shape, dtype=np.float16) for s in "qkv"],
                           convert_to="mlprogram", compute_precision=ct.precision.FLOAT16,
                           minimum_deployment_target=ct.target.macOS15, compute_units=ct.ComputeUnit.CPU_ONLY)
        model.save(str(HERE / f"sweep_{n}_{heads}.mlpackage"))
        feed = {s: t.numpy().astype(np.float16) for s, t in zip("qkv", x)}
        row = {"n": n, "heads": heads, "table_mb": heads * n * n * 2 / 1e6}
        for units in ("CPU_AND_NE", "CPU_AND_GPU"):
            m = ct.models.MLModel(str(HERE / f"sweep_{n}_{heads}.mlpackage"), compute_units=getattr(ct.ComputeUnit, units))
            plan = MLComputePlan.load_from_path(m.get_compiled_model_path(), getattr(ct.ComputeUnit, units))
            c = collections.Counter()
            for op in plan.model_structure.program.functions["main"].block.operations:
                d = plan.get_compute_device_usage_for_mlprogram_operation(op)
                if d: c[type(d.preferred_compute_device).__name__[2:-13]] += 1
            for _ in range(5): m.predict(feed)
            t = []
            for _ in range(30):
                a = time.perf_counter(); m.predict(feed); t.append((time.perf_counter() - a) * 1000)
            row[units] = float(np.median(t)); row[units + "_on"] = "+".join(c)
        rows.append(row)
        work = heads * n * n / 1e6
        print(f"n={n:5} heads={heads:2} table={row['table_mb']:6.1f}MB  NE {row['CPU_AND_NE']:7.2f} ms ({row['CPU_AND_NE']/work:6.2f} per M, {row['CPU_AND_NE_on']})  GPU {row['CPU_AND_GPU']:6.2f} ({row['CPU_AND_GPU_on']})", flush=True)
json.dump(rows, open(HERE / "sweep.json", "w"), indent=1)
