import time, json, warnings, collections, statistics
from pathlib import Path
import numpy as np, torch, coremltools as ct
from torch import nn
from coremltools.models.compute_plan import MLComputePlan
from ioreport import *
from ioreport import Reader, KEY
warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
scount = sig(io, "IOReportStateGetCount", C.c_int32, P)
sname = sig(io, "IOReportStateGetNameForIndex", P, P, C.c_int32)
sres = sig(io, "IOReportStateGetResidency", C.c_int64, P, C.c_int32)
N, H, D = 1025, 12, 64

def mat(q, k, v):
    return (q @ k.transpose(-2, -1)).softmax(-1) @ v
def apple(q, k, v):
    w = torch.einsum("bchq,bkhc->bkhq", q, k).softmax(1)
    return torch.einsum("bkhq,bchk->bchq", w, v)
def to_apple(q, k, v):
    return q.transpose(1, 2).unsqueeze(2), k.unsqueeze(2), v.transpose(1, 2).unsqueeze(2)

class Current(nn.Module):
    def __init__(s, split): super().__init__(); s.split = split
    def forward(s, q, k, v):
        if not s.split:
            return mat(q, k, v)
        return torch.cat([mat(q[:, h:h+1], k[:, h:h+1], v[:, h:h+1]) for h in range(H)], dim=1)

class Apple(nn.Module):
    def __init__(s, split): super().__init__(); s.split = split
    def forward(s, q, k, v):
        q, k, v = q.reshape(H, N, D), k.reshape(H, N, D), v.reshape(H, N, D)
        q, k, v = q.transpose(1, 2).unsqueeze(2), k.unsqueeze(2), v.transpose(1, 2).unsqueeze(2)
        if not s.split:
            out = apple(q, k, v)
        else:
            out = torch.cat([apple(q[h:h+1], k[h:h+1], v[h:h+1]) for h in range(H)], dim=0)
        return out.squeeze(2).transpose(1, 2).reshape(1, H, N, D)

class Copy(nn.Module):
    def forward(s, q, k, v): return q + k + v

def rnd(seed): return torch.randn((1, H, N, D), generator=torch.Generator().manual_seed(seed))
x = (rnd(0) * 0.35, rnd(1) * 0.35, rnd(2))
ref = mat(*x)
variants = {"copy only": Copy(), "current, together": Current(False), "current, per head": Current(True),
            "apple, together": Apple(False), "apple, per head": Apple(True)}
feed = {n: t.numpy().astype(np.float16) for n, t in zip("qkv", x)}
models, meta = {}, {}
for name, module in variants.items():
    pkg = str(HERE / f"grid_{name.replace(', ', '_').replace(' ', '_')}.mlpackage")
    with torch.no_grad():
        if name != "copy only":
            assert torch.allclose(module(*x), ref, atol=1e-5), name
        traced = torch.jit.trace(module.eval(), x, check_trace=False)
    ct.convert(traced, inputs=[ct.TensorType(name=n, shape=t.shape, dtype=np.float16) for n, t in zip("qkv", x)],
               outputs=[ct.TensorType(name="o", dtype=np.float16)], convert_to="mlprogram",
               compute_precision=ct.precision.FLOAT16, minimum_deployment_target=ct.target.macOS15,
               compute_units=ct.ComputeUnit.CPU_ONLY).save(pkg)
    m = ct.models.MLModel(pkg, compute_units=ct.ComputeUnit.CPU_AND_NE)
    plan = MLComputePlan.load_from_path(m.get_compiled_model_path(), ct.ComputeUnit.CPU_AND_NE)
    c = collections.Counter()
    for op in plan.model_structure.program.functions["main"].block.operations:
        d = plan.get_compute_device_usage_for_mlprogram_operation(op)
        if d: c[type(d.preferred_compute_device).__name__[2:-13]] += 1
    err = None
    if name != "copy only":
        got = np.asarray(m.predict(feed)["o"], np.float32)
        err = float(np.abs(got - ref.numpy()).max())
    models[name], meta[name] = m, (dict(c), err)

reader = Reader()
def traffic(a, b):
    arr = dget(delta(a, b, None), KEY); out = {}
    for i in range(alen(arr)):
        c = aat(arr, i); n = s(cname(c))
        if s(group(c)) == "PMP" and s(subgroup(c)) == "DCS BW" and n in ("ANE0 RD", "ANE0 WR"):
            st = [(int(s(sname(c, k)).split("GB")[0]), sres(c, k)) for k in range(scount(c))]
            tot = sum(t for _, t in st)
            out[n] = sum(g * t for g, t in st) / tot if tot else 0.0
    return out

runs = collections.defaultdict(list)
names = list(variants)
for rep in range(3):
    for name in names[rep:] + names[:rep]:
        m = models[name]
        for _ in range(5): m.predict(feed)
        time.sleep(1)
        a = reader.snap(); t0 = time.perf_counter(); lat = []
        while time.perf_counter() - t0 < 8:
            s0 = time.perf_counter(); m.predict(feed); lat.append(time.perf_counter() - s0)
        sec = time.perf_counter() - t0; b = reader.snap()
        bw = traffic(a, b)
        runs[name].append({"ms": statistics.median(lat) * 1000,
                           "rd_mb": bw.get("ANE0 RD", 0) * sec / len(lat) * 1000,
                           "wr_mb": bw.get("ANE0 WR", 0) * sec / len(lat) * 1000})
json.dump({"runs": runs, "meta": meta}, open(HERE / "grid.json", "w"), indent=1)
for name in names:
    r = runs[name]
    med = lambda k: statistics.median(x[k] for x in r)
    print(f"{name:20} {med('ms'):6.2f} ms ({min(x['ms'] for x in r):.2f}..{max(x['ms'] for x in r):.2f})  read {med('rd_mb'):6.0f} MB  write {med('wr_mb'):6.0f} MB  placed {meta[name][0]}  max err {meta[name][1]}")
