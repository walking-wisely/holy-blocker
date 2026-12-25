import json, sys, time, warnings, collections
from pathlib import Path
import numpy as np, torch, coremltools as ct
from torch import nn
from coremltools.models.compute_plan import MLComputePlan
warnings.filterwarnings("ignore")
B = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(B))
HERE = Path(__file__).resolve().parent
from nsfwbench.convert import load_torch
m0 = load_torch(B / ".cache", "fused"); b = m0.blocks[0]
print("shapes:", {n: tuple(p.shape) for n, p in b.named_parameters() if p.dim() == 2})
N, H = 1025, 12

def rnd(*s, seed=0):
    return torch.randn(s, generator=torch.Generator().manual_seed(seed))

class F(nn.Module):
    def __init__(self, fn): super().__init__(); self.fn = fn
    def forward(self, *a): return self.fn(*a).sum(dim=[0, 1, 2, 3])

def run(name, fn, inputs):
    pkg = str(HERE / f"step_{name}.mlpackage")
    traced = torch.jit.trace(F(fn).eval(), inputs, check_trace=False)
    ct.convert(traced, inputs=[ct.TensorType(name=f"i{j}", shape=t.shape, dtype=np.float16) for j, t in enumerate(inputs)],
               convert_to="mlprogram", compute_precision=ct.precision.FLOAT16,
               minimum_deployment_target=ct.target.macOS15, compute_units=ct.ComputeUnit.CPU_ONLY).save(pkg)
    feed = {f"i{j}": t.numpy().astype(np.float16) for j, t in enumerate(inputs)}
    row = {}
    for u in ("CPU_AND_NE", "CPU_AND_GPU"):
        m = ct.models.MLModel(pkg, compute_units=getattr(ct.ComputeUnit, u))
        plan = MLComputePlan.load_from_path(m.get_compiled_model_path(), getattr(ct.ComputeUnit, u))
        c = collections.Counter()
        for op in plan.model_structure.program.functions["main"].block.operations:
            d = plan.get_compute_device_usage_for_mlprogram_operation(op)
            if d: c[type(d.preferred_compute_device).__name__[2:-13]] += 1
        for _ in range(5): m.predict(feed)
        t = []
        for _ in range(60):
            a = time.perf_counter(); m.predict(feed); t.append((time.perf_counter() - a) * 1000)
        row[u] = float(np.median(t)); row[u + "_on"] = dict(c)
    print(f"{name:26} NE {row['CPU_AND_NE']:6.2f} {row['CPU_AND_NE_on']}  GPU {row['CPU_AND_GPU']:6.2f} {row['CPU_AND_GPU_on']}", flush=True)
    return row

out = {}
for d in (16, 64, 256):
    q, k = rnd(1, H, N, d), rnd(1, H, N, d, seed=1)
    out[f"in_only_d{d}"] = run(f"in_only_d{d}", lambda q, k: q + k, (q, k))
    out[f"qk_d{d}"] = run(f"qk_d{d}", lambda q, k: q @ k.transpose(-2, -1), (q, k))
q, k, v = rnd(1, H, N, 64) * 0.35, rnd(1, H, N, 64, seed=1) * 0.35, rnd(1, H, N, 64, seed=2)
out["qk_softmax"] = run("qk_softmax", lambda q, k: (q @ k.transpose(-2, -1)).softmax(-1), (q, k))
out["qk_exp"] = run("qk_exp", lambda q, k: (q @ k.transpose(-2, -1)).exp(), (q, k))
out["full_current"] = run("full_current", lambda q, k, v: (q @ k.transpose(-2, -1)).softmax(-1) @ v, (q, k, v))

# Apple ml-ane-transformers layout: (B, channels, 1, sequence), softmax over the channel axis, one head at a time
def ane(*args):
    qs, ks, vs = args[:H], args[H:2 * H], args[2 * H:]
    res = []
    for qh, kh, vh in zip(qs, ks, vs):
        w = torch.einsum("bchq,bkhc->bkhq", qh, kh).softmax(1)
        res.append(torch.einsum("bkhq,bchk->bchq", w, vh))
    return torch.cat(res, dim=1)
qs = [q[:, h].transpose(1, 2).unsqueeze(2).contiguous() for h in range(H)]
ks = [k[:, h].unsqueeze(2).contiguous() for h in range(H)]
vs = [v[:, h].transpose(1, 2).unsqueeze(2).contiguous() for h in range(H)]
ref = (q @ k.transpose(-2, -1)).softmax(-1) @ v
got = ane(*qs, *ks, *vs)
assert torch.allclose(got[:, :64, 0].transpose(1, 2), ref[:, 0], atol=1e-4)
def packed(q, k, v):
    return ane(*[q[:, h:h+1].squeeze(1).transpose(1, 2).unsqueeze(2) for h in range(H)],
               *[k[:, h:h+1].squeeze(1).unsqueeze(2) for h in range(H)],
               *[v[:, h:h+1].squeeze(1).transpose(1, 2).unsqueeze(2) for h in range(H)])
out["full_apple_layout"] = run("full_apple_layout", packed, (q, k, v))
json.dump(out, open(HERE / "steps.json", "w"), indent=1)
