from collections import defaultdict

STATUSES = ("on_target", "off_target_supported", "off_target_unsupported", "no_prediction")


def model_part(type_scope: list[str]) -> str:
    """type_scope is the chain of torch module class names coremltools kept for an op."""
    if "PatchEmbed" in type_scope:
        return "patch_embed"
    if "EvaAttention" in type_scope:
        return "attention"
    if "SwiGLU" in type_scope or "Mlp" in type_scope:
        return "mlp"
    return "other"


def _status(op: dict, target: str) -> str:
    if op["preferred"] is None:
        return "no_prediction"
    if op["preferred"] == target:
        return "on_target"
    return "off_target_supported" if target in op["supported"] else "off_target_unsupported"


def summarize_plan(plan_ops: list[dict], mil_ops: list[dict], target: str) -> dict:
    parts = {name: model_part(op["type_scope"]) for op in mil_ops for name in op["outputs"]}
    totals = {s: {"count": 0, "cost_weight": 0.0} for s in STATUSES}
    off = defaultdict(lambda: {"count": 0, "cost_weight": 0.0})
    operations = unattributed = 0
    for op in plan_ops:
        if op["op"].rsplit(".", 1)[-1] == "const":
            continue
        operations += 1
        part = next((parts[n] for n in op["outputs"] if n in parts), None)
        if part is None:
            unattributed += 1
        status, weight = _status(op, target), op["cost_weight"] or 0.0
        buckets = [totals[status]]
        if status.startswith("off_target"):
            buckets.append(off[(op["op"], part or "other", status.removeprefix("off_target_"))])
        for bucket in buckets:
            bucket["count"] += 1
            bucket["cost_weight"] += weight
    for bucket in [*totals.values(), *off.values()]:
        bucket["cost_weight"] = round(bucket["cost_weight"], 6)
    grouped = [{"op": o, "part": p, "status": s, **v} for (o, p, s), v in off.items()]
    grouped.sort(key=lambda g: (-g["cost_weight"], g["op"], g["part"], g["status"]))
    return {
        "operations": operations,
        "unattributed": unattributed,
        **totals,
        "off_target_by_type_and_part": grouped,
    }
