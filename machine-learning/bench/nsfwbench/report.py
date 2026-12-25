import json
from collections import Counter
from pathlib import Path
from statistics import median

from .bandwidth import DIRECTIONS, TOTAL, UNIT_CHANNEL, traffic_per_predict
from .config import COMPUTE_UNITS
from .energy import CONDITIONS, RAILS, summarize_battery, summarize_power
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


def _traffic(result: dict, channel: str) -> tuple[str, list[dict]]:
    found = [
        t
        for w in result["windows"]
        if (t := traffic_per_predict(w["histograms"], channel, w["seconds"], len(w["samples_s"])))
    ]
    if not found:
        return "-", []
    low, high = (median(t[k] for t in found) for k in ("low_mb", "high_mb"))
    open_ended = "+" if any(t["top_share"] for t in found) else ""
    digits = 1 if high < 10 else 0
    return f"{low:.{digits}f} to {high:.{digits}f}{open_ended}", found


def _latency(data: dict) -> list[str]:
    settings, traffic = data["settings"], data["traffic"]
    readable = traffic["status"] == "ok"
    rows = []
    for r in (r for r in data["results"] if r["windows"]):
        per_repeat = [1000 * median(w["samples_s"]) for w in r["windows"]]
        pooled = [s for w in r["windows"] for s in w["samples_s"]]
        row = [
            r["variant"],
            r["compute_units"],
            len(pooled),
            f"{1000 * median(pooled):.2f}",
            f"{min(per_repeat):.2f} to {max(per_repeat):.2f}",
            f"{r['max_abs_prob_diff']:.2e}",
        ]
        if readable:
            found, absent = [], False
            for who in (UNIT_CHANNEL[r["compute_units"]], TOTAL):
                for direction in DIRECTIONS:
                    cell, windows = _traffic(r, f"{who} {direction}")
                    row.append(cell)
                    found += windows
                    absent |= len(windows) < len(r["windows"])
            row.append(_pct(max((t["top_share"] for t in found), default=0)))
            coverage = [t["coverage"] for t in found]
            row.append("unknown" if absent or not coverage or None in coverage else _pct(min(coverage)))
        rows.append(row)
    header = ["variant", "compute units", "predicts", "median ms", "repeat medians ms", "max prob diff"]
    if readable:
        header += ["unit read MB", "unit write MB", "all read MB", "all write MB", "top bucket", "coverage"]
    lines = [
        "## Latency and DRAM traffic",
        "",
        f"{settings['repeats']} repeats of {settings['seconds']:g} s per row, in rotated order, each after "
        f"loading the model, {settings['warmup']} warm-up predicts and a 1 s pause. Compute units are the "
        "ones requested from Core ML, not an observation of where operations ran. Differences are against PyTorch CPU fp32 on the seeded "
        "synthetic input, on the compute units of the row.",
        "",
    ]
    lines += _table(header, rows)
    if readable:
        lines += [
            "Traffic is MB (1e6 bytes) per predict, and an estimate. It comes from sampled bandwidth "
            "histograms of the private libIOReport library, not from byte counters: each range spans the "
            "bucket edges, and `+` means samples fell in the top bucket, so the upper figure can be too "
            "low. `unit` is the GPU (`AGX`) or Neural Engine (`ANE0`) channel, `all` the memory "
            "controller (`AMCC`). Both include other processes using them. The `ANE0` buckets stop at "
            "32 GB/s, so compare compute units on `AMCC`. `coverage` is the fewest samples a channel had "
            "relative to `AMCC`, `unknown` if either is missing. The lower figure counts missing samples as "
            "idle, the upper one does not; a channel with none counts as 0 to one bucket width. `-` means "
            "the channel is absent.",
            "",
        ]
    else:
        lines += [f"DRAM traffic: unavailable ({traffic['reason']}).", ""]
    lines += [f"- {s['variant']} not measured: conversion {s['reason']}" for s in data["skipped"]]
    lines += [f"- failed: {f['variant']}, {f['compute_units']}: {f['error']}" for f in data.get("failed", [])]
    return [*lines, ""]


def _energy_cells(row: dict) -> list[str]:
    extra, joules = row.get("extra"), row.get("joules_per_scan")
    if joules is None:
        cost = "-"
    else:
        cost = f"{joules:.3f} J" if joules > 0 else "invalid: not above idle"
    return [
        f"{extra['mean']:+.3f} ({extra['min']:+.3f} to {extra['max']:+.3f})" if extra else "-",
        cost,
    ]


def _rate_cell(row: dict) -> str:
    return f"{row['scan_rate']:.2f}" if "scan_rate" in row else "-"


def _repeats_cell(row: dict) -> str:
    n, paired = row["repeats"], row.get("paired", row["repeats"])
    return str(n) if paired == n else f"{n} ({paired} with idle)"


def _incomplete(data: dict) -> list[str]:
    done, planned = len(data["runs"]), data["settings"]["repeats"] * len(CONDITIONS)
    if done >= planned:
        return []
    return [f"**Incomplete run:** {done} of {planned} windows. Compare the repeat counts below.", ""]


def _battery(data: dict) -> list[str]:
    settings = data["settings"]
    rows = [
        [name, _repeats_cell(row), _rate_cell(row), f"{row['watts']:.3f}",
         f"{row['min']:.3f} to {row['max']:.3f}", *_energy_cells(row)]
        for name, row in summarize_battery(data["runs"]).items()
    ]
    return [
        "## Battery: whole machine",
        "",
        f"{settings['rate']:g} scans per second requested, screen off, windows of at least "
        f"{settings['seconds']:g} s, from the battery's own load accumulator. Extra power is paired with "
        "the idle run of the same repeat.",
        "",
        *_incomplete(data),
        *_table(["condition", "repeats", "scans/s achieved", "watts", "range", "over idle W", "per scan"], rows),
    ]


def _power(data: dict) -> list[str]:
    settings = data["settings"]
    rows = [
        [name, _repeats_cell(row), _rate_cell(row), *(f"{row['rails'][rail]:.3f}" for rail in RAILS),
         *_energy_cells(row)]
        for name, row in summarize_power(data["runs"]).items()
    ]
    return [
        "## Power rails",
        "",
        f"{settings['rate']:g} scans per second requested, {settings['seconds']:g} s windows, on "
        f"{data['power_source']}. Mean watts as estimated by `powermetrics`. The energy figure is the "
        "GPU and Neural Engine rails minus the idle run of the same repeat. CPU and combined are listed "
        "but not used: CPU noise there is larger than the cost of a scan. The figure therefore leaves "
        "out CPU and DRAM energy.",
        "",
        *_incomplete(data),
        *_table(["condition", "repeats", "scans/s achieved", *(f"{rail} W" for rail in RAILS), "GPU+ANE over idle W", "per scan"], rows),
    ]


def render(run_dir: Path) -> str:
    manifest = json.loads((run_dir / "manifest.json").read_text())
    records, plans = _read(run_dir, "convert-*.json"), _read(run_dir, "plan-*.json")
    lines = _header(manifest)
    if records:
        lines += _conversion(records)
    if plans:
        lines += _placement(records, plans)
    for name, section in (("latency", _latency), ("battery", _battery), ("power", _power)):
        path = run_dir / f"{name}.json"
        if path.is_file():
            lines += section(json.loads(path.read_text()))
    return "\n".join(lines).rstrip() + "\n"
