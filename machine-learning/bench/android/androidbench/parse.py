"""Readers for the text LiteRT's benchmark_model and run_model print (v2.5.0)."""

import re

_RESULTS = {
    "init_ms": r"Model initialization:\s+([\d.]+) ms",
    "warmup_first_ms": r"Warmup \(first\):\s+([\d.]+) ms",
    "inference_avg_ms": r"Inference \(avg\):\s+([\d.]+) ms",
    "inference_min_ms": r"Inference \(min\):\s+([\d.]+) ms",
    "inference_max_ms": r"Inference \(max\):\s+([\d.]+) ms",
}
_MEMORY = {
    "init_mb": r"Init footprint:\s+([\d.]+) MB",
    "overall_mb": r"Overall footprint:\s+([\d.]+) MB",
    "peak_mb": r"Peak memory:\s+([\d.]+) MB",
}
_TIMING_LINE = re.compile(
    r"count=\d|Model initialization:|Warmup \(|Inference \(|Throughput:|Initialized session in| took "
)


def _number(pattern: str, text: str) -> float | None:
    found = re.search(pattern, text)
    return float(found.group(1)) if found else None


def _nodes(text: str) -> dict | None:
    totals = re.search(r"PARTITION_REPORT .*delegated_nodes=(\d+) fallback_nodes=(\d+)", text)
    if not totals:
        return None
    partitions = re.findall(r"partition \d+: plan\[\d+\] (\S+) \((\d+) node", text)
    xnnpack = sum(int(n) for name, n in partitions if "XNNPack" in name)
    delegated, fallback = int(totals.group(1)), int(totals.group(2))
    return {
        "accelerator": delegated - xnnpack,
        "xnnpack": xnnpack,
        "fallback": fallback,
        "total": delegated + fallback,
        "delegates": sorted({name for name, _ in partitions}),
    }


def _unsupported(text: str) -> list[dict]:
    refused: dict[tuple[str, str], int] = {}
    inside = False
    for line in text.splitlines():
        if "operations are not supported by" in line:
            inside = True
        elif inside:
            entry = re.match(r"([A-Z][A-Z0-9_]+): ?(.*)", line)
            if not entry or entry.group(1) in ("INFO", "ERROR", "WARNING", "VERBOSE"):
                inside = False
                continue
            # The text after the first sentence names the module, which differs per block.
            reason = re.match(r"[^.]*\.?", entry.group(2)).group(0)
            key = entry.group(1), reason
            refused[key] = refused.get(key, 0) + 1
    return [{"op": op, "reason": reason, "lines": n} for (op, reason), n in sorted(refused.items())]


def parse_benchmark(text: str) -> dict:
    timings = {k: v for k, p in _RESULTS.items() if (v := _number(p, text)) is not None}
    # The last count= line is the measured pass; values are microseconds.
    medians = re.findall(r"count=\d+ .*?median=([\d.e+]+)", text)
    if medians:
        timings["inference_median_ms"] = float(medians[-1]) / 1000
    backend = None
    if "Using OpenGL instead" in text:
        backend = "OpenGL"
    elif re.search(r"OpenCL-based API", text):
        backend = "OpenCL"
    return {
        "completed": "BENCHMARK RESULTS" in text,
        "timings": timings,
        "memory": {k: _number(p, text) for k, p in _MEMORY.items()},
        "nodes": _nodes(text),
        "unsupported": _unsupported(text),
        "gpu_backend": backend,
        "errors": [line for line in text.splitlines() if line.startswith("ERROR")][:20],
    }


def verdict(parsed: dict, backend: str, exit_code: int) -> str:
    if exit_code or not parsed["completed"]:
        return "failed"
    if backend == "cpu":
        return "cpu"
    nodes = parsed["nodes"]
    if nodes is None:
        return "unknown"
    if nodes["accelerator"] <= 0:
        return "cpu-only"
    return "full" if nodes["accelerator"] == nodes["total"] else "partial"


def strip_timings(text: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True) if not _TIMING_LINE.search(line))


def parse_peak_kb(text: str) -> int | None:
    found = re.search(r"VmHWM:\s+(\d+) kB", text)
    return int(found.group(1)) if found else None
