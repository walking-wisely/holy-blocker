"""summary.md, generated from a run folder's JSON."""


def _cell(value, digits=1) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(header) + " |",
        "|" + " --- |" * len(header),
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def render_run(manifest: dict, document: dict) -> str:
    device = manifest["device"]
    emulator = device["emulator"]
    lines = [
        "# Android benchmark run",
        "",
        f"Chip: {device['soc_manufacturer']} {device['soc_model']}, Android {device['android_release']}.",
    ]
    if emulator:
        lines += [
            "",
            "**Emulator.** This run shows that the models load, which operations the delegate takes and how "
            "much memory the process holds. No timing is recorded.",
        ]
    header = ["Variant", "Backend", "Verdict", "Nodes on accelerator", "Footprint MB", "Peak RSS MB", "Output check"]
    if not emulator:
        header += ["Init ms", "Median ms", "Min ms", "Max ms"]
    rows = []
    for run in document["runs"]:
        nodes, timings = run.get("nodes"), run.get("timings", {})
        check = run.get("functional", {})
        diff, peak = check.get("max_abs_prob_diff"), check.get("peak_rss_kb")
        row = [
            run["variant"],
            run["backend"],
            run["verdict"],
            f"{nodes['accelerator']} / {nodes['total']}" if nodes and run["backend"] != "cpu" else "-",
            _cell(run.get("memory", {}).get("overall_mb")),
            _cell(None if peak is None else peak / 1024),
            f"{diff:.1e}" if diff is not None else "failed" if check.get("error") else "-",
        ]
        if not emulator:
            keys = ("init_ms", "inference_median_ms", "inference_min_ms", "inference_max_ms")
            row += [_cell(timings.get(k)) for k in keys]
        rows.append(row)
    lines += ["", *_table(header, rows)]
    refused = [
        [run["variant"], run["backend"], r["op"], r["reason"] or "-", str(r["lines"])]
        for run in document["runs"]
        for r in run.get("unsupported", [])
    ]
    if refused:
        lines += ["", "## Refused by the delegate", ""]
        lines += _table(["Variant", "Backend", "Op", "Reason", "Log lines"], refused)
    errors = [f"- {r['variant']} {r['backend']}: {r['error']}" for r in document["runs"] if r.get("error")]
    errors += [
        f"- {r['variant']} {r['backend']} output check: {r['functional']['error']}"
        for r in document["runs"]
        if r.get("functional", {}).get("error")
    ]
    skipped = [f"- {s['backend']}: {s['reason']}" for s in document["skipped"]]
    if errors:
        lines += ["", "## Failures", "", *errors]
    if skipped:
        lines += ["", "## Skipped", "", *skipped]
    return "\n".join(lines) + "\n"


def render_convert(document: dict) -> str:
    rows, wide = [], []
    for v in document["variants"]:
        if v["status"] != "converted":
            rows.append([v["variant"], v["status"], "-", "-", "-"])
            continue
        rows.append(
            [
                v["variant"],
                v["status"],
                f"{v['bytes'] / 1e6:.0f}",
                str(sum(v["ops"].values())),
                f"{v['parity']['max_abs_prob_diff']:.1e}",
            ]
        )
        wide += [[v["variant"], op, str(n)] for op, n in v["ops_over_rank_4"].items()]
    lines = ["# LiteRT conversion", ""]
    lines += _table(["Variant", "Status", "MB", "Ops", "Max prob diff vs PyTorch fp32"], rows)
    lines += ["", "## Ops touching a tensor of rank 5 or more", ""]
    lines += _table(["Variant", "Op", "Count"], wide) if wide else ["None."]
    return "\n".join(lines) + "\n"


def render_host(manifest: dict, document: dict) -> str:
    rows = [
        [r["name"], _cell(r["median_ms"]), _cell(r["min_ms"]), _cell(r["max_ms"]), str(r["runs"])]
        for r in document["results"]
    ]
    lines = [
        "# Format overhead on the Mac CPU",
        "",
        f"{manifest['chip']}, {document['threads']} threads. These are Mac figures, not phone figures.",
        "",
        *_table(["Model", "Median ms", "Min ms", "Max ms", "Predicts"], rows),
    ]
    return "\n".join(lines) + "\n"
