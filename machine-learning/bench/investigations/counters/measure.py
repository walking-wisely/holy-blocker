import time, json, re, collections
from pathlib import Path
import numpy as np, coremltools as ct
from ioreport import *
from ioreport import Reader, KEY
scount = sig(io, "IOReportStateGetCount", C.c_int32, P)
sname = sig(io, "IOReportStateGetNameForIndex", P, P, C.c_int32)
sres = sig(io, "IOReportStateGetResidency", C.c_int64, P, C.c_int32)
HERE = Path(__file__).resolve().parent
MODEL = str(HERE.parents[1] / ".cache/models/fp16-fused.mlpackage")
r = Reader()
def read(a, b):
    arr = dget(delta(a, b, None), KEY); energy, hist = {}, {}
    for i in range(alen(arr)):
        c = aat(arr, i); g, sg, n = s(group(c)), s(subgroup(c)), s(cname(c))
        if g == "Energy Model" and n in ("ANE", "GPU Energy", "CPU Energy", "DRAM"):
            energy[n] = value(c, 0) * {"mJ": 1e-3, "uJ": 1e-6, "nJ": 1e-9}[s(unit(c)).strip()]
        if g == "PMP" and sg == "DCS BW" and n in ("ANE0 RD", "ANE0 WR", "AGX RD", "AGX WR"):
            hist[n] = [(s(sname(c, k)), sres(c, k)) for k in range(scount(c))]
    return energy, hist
def phase(fn, seconds):
    a = r.snap(); t0 = time.time(); n = 0
    while time.time() - t0 < seconds:
        n += fn()
    b = r.snap(); return n, time.time() - t0, *read(a, b)
x = np.random.default_rng(0).standard_normal((1, 3, 448, 448)).astype(np.float32)
out = {}
def idle():
    time.sleep(0.2); return 0
out["idle"] = phase(idle, 15)
for u in ("CPU_AND_GPU", "CPU_AND_NE"):
    m = ct.models.MLModel(MODEL, compute_units=getattr(ct.ComputeUnit, u))
    feed = {m.get_spec().description.input[0].name: x}
    for _ in range(3): m.predict(feed)
    def go():
        m.predict(feed); return 1
    out[u] = phase(go, 15)
json.dump(out, open(HERE / "measure.json", "w"))
for k, (n, sec, energy, hist) in out.items():
    print(f"{k}: {n} scans in {sec:.1f}s; watts " + ", ".join(f"{a} {v / sec:.2f}" for a, v in energy.items()))
print("state names:", [a for a, _ in out["idle"][3].get("ANE0 RD", [])])
for k, (n, sec, energy, hist) in out.items():
    for ch, st in hist.items():
        total = sum(t for _, t in st) or 1
        print(k, ch, {a: f"{100 * t / total:.0f}%" for a, t in st if t * 100 > total})
