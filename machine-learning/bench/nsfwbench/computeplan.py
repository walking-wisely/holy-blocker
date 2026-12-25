from pathlib import Path

import coremltools as ct
from coremltools.models.compute_plan import MLComputePlan

DEVICES = {"MLCPUComputeDevice": "cpu", "MLGPUComputeDevice": "gpu", "MLNeuralEngineComputeDevice": "ne"}


def _device(device) -> str:
    name = type(device).__name__
    return DEVICES.get(name, name)


def _operations(block):
    for op in block.operations:
        yield op
        for nested in op.blocks:
            yield from _operations(nested)


def compute_plan(package: Path, compute_units: str) -> list[dict]:
    model = ct.models.MLModel(str(package), compute_units=ct.ComputeUnit.CPU_ONLY)
    plan = MLComputePlan.load_from_path(
        model.get_compiled_model_path(), compute_units=ct.ComputeUnit[compute_units]
    )
    rows = []
    for op in _operations(plan.model_structure.program.functions["main"].block):
        usage = plan.get_compute_device_usage_for_mlprogram_operation(op)
        cost = plan.get_estimated_cost_for_mlprogram_operation(op)
        rows.append({
            "op": op.operator_name,
            "outputs": [o.name for o in op.outputs],
            "preferred": usage and _device(usage.preferred_compute_device),
            "supported": usage and [_device(d) for d in usage.supported_compute_devices],
            "cost_weight": cost and cost.weight,
        })
    return rows
