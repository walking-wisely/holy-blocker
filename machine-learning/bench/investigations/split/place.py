import collections
from pathlib import Path
import coremltools as ct
from coremltools.models.compute_plan import MLComputePlan
HERE = Path(__file__).parent
for p in sorted(HERE.glob("*.mlpackage")):
    holder = ct.models.MLModel(str(p), compute_units=ct.ComputeUnit.CPU_ONLY)
    path = holder.get_compiled_model_path()
    out = []
    for u in ("CPU_AND_NE", "CPU_AND_GPU"):
        plan = MLComputePlan.load_from_path(path, getattr(ct.ComputeUnit, u))
        c = collections.Counter()
        for op in plan.model_structure.program.functions["main"].block.operations:
            d = plan.get_compute_device_usage_for_mlprogram_operation(op)
            if d:
                c[type(d.preferred_compute_device).__name__.removeprefix("ML").removesuffix("ComputeDevice")] += 1
        out.append(f"{u}={dict(c)}")
    print(f"{p.stem:22}", *out)
