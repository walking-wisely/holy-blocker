import json
from collections import Counter
from pathlib import Path

from .config import COMPUTE_UNITS
from .opsum import summarize_plan

DEVICE_NAMES = {"gpu": "GPU", "ne": "Neural Engine"}


def _read(run_dir: Path, pattern: str) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(run_dir.glob(pattern))]


def _table(header: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(str(c) for c in row) + " |" for row in rows] + [""]


def _pct(weight: float) -> str:
    return f"{100 * weight:.2f}%"


def _versions(manifest: dict) -> str:
    packages = manifest["packages"]
    listed = [f"{n} {packages.get(n, '-')}" for n in ("torch", "coremltools", "numpy")]
    return ", ".join([*listed, f"Python {manifest.get('python', '-')}", f"uv {manifest.get('uv') or '-'}"])


def _attention_cost_note(plans: list[dict]) -> list[str]:
    spread = {}
    for label, kinds in (
        ("fused", {"scaled_dot_product_attention"}),
        ("decomposed", {"matmul", "softmax"}),
    ):
        shares = [
            sum(o["cost_weight"] or 0 for o in p["operations"] if o["op"].rsplit(".", 1)[-1] in kinds)
            for p in plans
            if p["variant"].endswith(label)
        ]
        if shares:
            spread[label] = f"{_pct(min(shares))} to {_pct(max(shares))}"
    if len(spread) < 2:
        return []
    return [
        "Cost weights are not comparable between fused and decomposed variants: "
        f"`scaled_dot_product_attention` is weighted {spread['fused']} across these plans, and the "
        f"same attention written as `matmul` and `softmax` {spread['decomposed']}. The fused weight "
        "appears to under-count the work.",
        "",
    ]


def _header(manifest: dict) -> list[str]:
    git, model = manifest["git"], manifest["model"]
    return [
        f"# Bench run {manifest['run_id']}",
        "",
        "Generated from the raw JSON files in this folder.",
        "",
        f"- code: `{git['commit']}`{' (dirty tree)' if git['dirty'] else ''}",
        f"- bench source sha256: `{manifest.get('source_sha256', '-')}`",
        f"- versions: {_versions(manifest)}",
        f"- machine: {manifest['chip']}, macOS {manifest['macos']['version']} "
        f"({manifest['macos']['build']}), {manifest['xcode']}",
        f"- power: {manifest['power']['source']}, low power mode {manifest['power']['low_power_mode']}",
        f"- model: {model['id']} @ `{model['revision']}`",
        f"- arguments: `{' '.join(manifest['arguments'])}`",
        "",
    ]


def _conversion(records: list[dict]) -> list[str]:
    rows, errors = [], []
    for r in records:
        parity = r.get("parity") or {}
        rows.append([
            r["variant"],
            r["status"],
            f"{parity['max_abs_prob_diff']:.2e}" if parity else "-",
            f"{parity['max_abs_logit_diff']:.2e}" if parity else "-",
            r.get("converted_in_run", "-"),
        ])
        if r["status"] != "converted":
            errors += [f"### {r['variant']} error", "", "```", r["error"].strip(), "```", ""]
    lines = ["## Conversion", ""]
    lines += _table(["variant", "status", "max prob diff", "max logit diff", "converted in run"], rows)
    lines += [
        "Differences are against PyTorch CPU fp32 on one seeded synthetic input, with Core ML on "
        "CPU_ONLY. They say nothing about GPU or Neural Engine numerics.",
        "",
    ]
    workarounds = sorted({w for r in records for w in r["workarounds"]})
    lines += ["Workarounds applied: " + ("none" if not workarounds else ""), ""]
    lines += [f"- {w}" for w in workarounds] + ([""] if workarounds else [])
    lines += errors
    converted = [r for r in records if r["status"] == "converted"]
    if converted:
        counts = {r["variant"]: Counter(o["op"] for o in r["mil_ops"] if o["op"] != "const") for r in converted}
        lines += ["## MIL operations (constants omitted)", ""]
        lines += _table(
            ["op", *counts],
            [[op, *(c.get(op, 0) for c in counts.values())] for op in sorted(set().union(*counts.values()))],
        )
    return lines


def _placement(records: list[dict], plans: list[dict]) -> list[str]:
    mil = {r["variant"]: r.get("mil_ops", []) for r in records}
    summaries = [
        (p["variant"], p["compute_units"], summarize_plan(p["operations"], mil.get(p["variant"], []), COMPUTE_UNITS[p["compute_units"]]))
        for p in plans
    ]
    lines = [
        "## Operation placement",
        "",
        "`MLComputePlan` is a prediction of where Core ML would run each operation, not an "
        "observation of what ran. Cost is its estimated relative weight, not a time. The table "
        "counts every non-constant operation.",
        "",
    ]
    lines += _attention_cost_note(plans)
    lines += _table(
        ["variant", "compute units", "non-constant ops", "preferred on accelerator", "off, but supported",
         "off, unsupported", "no prediction", "unattributed"],
        [
            [variant, units, s["operations"]]
            + [f"{s[k]['count']} ({_pct(s[k]['cost_weight'])})" for k in
               ("on_target", "off_target_supported", "off_target_unsupported", "no_prediction")]
            + [s["unattributed"]]
            for variant, units, s in summaries
        ],
    )
    for variant, units, s in summaries:
        lines += [f"### {variant}, {units}: off the {DEVICE_NAMES[COMPUTE_UNITS[units]]}", ""]
        if not s["off_target_by_type_and_part"]:
            lines += ["No operation with a prediction is off it.", ""]
            continue
        lines += _table(
            ["op", "model part", "support", "count", "cost weight"],
            [[g["op"], g["part"], g["status"], g["count"], _pct(g["cost_weight"])]
             for g in s["off_target_by_type_and_part"]],
        )
    return lines


def render(run_dir: Path) -> str:
    manifest = json.loads((run_dir / "manifest.json").read_text())
    records, plans = _read(run_dir, "convert-*.json"), _read(run_dir, "plan-*.json")
    lines = _header(manifest)
    if records:
        lines += _conversion(records)
    if plans:
        lines += _placement(records, plans)
    return "\n".join(lines).rstrip() + "\n"
