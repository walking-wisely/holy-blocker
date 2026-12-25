import sys, time, numpy as np, coremltools as ct
path, units = sys.argv[1], sys.argv[2]
m = ct.models.MLModel(path, compute_units=getattr(ct.ComputeUnit, units))
name = m.get_spec().description.input[0].name
x = {name: np.random.default_rng(0).standard_normal((1, 3, 448, 448)).astype(np.float32)}
m.predict(x)
t = []
for _ in range(50):
    a = time.perf_counter(); m.predict(x); t.append((time.perf_counter() - a) * 1000)
print(units, "median ms", round(float(np.median(t)), 1))
