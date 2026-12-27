import json
from dataclasses import dataclass

WORK_FIELDS = ("passes", "reused", "pending", "unfinished", "failures", "action")


@dataclass
class Run:
    scans: list
    total_cpu_us: int
    read_cpu_us: int


def parse(output):
    lines = [json.loads(line) for line in output.splitlines() if line.strip()]
    if not lines or "total_cpu_us" not in lines[-1]:
        raise ValueError("the replay ended before its totals")
    totals = lines.pop()
    return Run(lines, totals["total_cpu_us"], totals["read_cpu_us"])


def summarise(run, interval):
    scans = len(run.scans)
    passes = sum(s["passes"] for s in run.scans)
    cpu_ms = (run.total_cpu_us - run.read_cpu_us) / 1000
    in_call_ms = sum(s["cpu_us"] for s in run.scans) / 1000
    wall_ms = sum(s["wall_us"] for s in run.scans) / 1000
    return {
        "scans": scans,
        "passes": passes,
        "reused": sum(s["reused"] for s in run.scans),
        "pending": sum(s["pending"] for s in run.scans),
        "warned": sum(s["action"] == "warn" for s in run.scans),
        "blocked": sum(s["action"] == "block" for s in run.scans),
        "failures": run.scans[-1]["failures"] if scans else 0,
        "overruns": sum(s["wall_us"] > interval * 1_000_000 for s in run.scans),
        "cpu ms/scan": cpu_ms / scans if scans else None,
        "cpu ms/pass": cpu_ms / passes if passes else None,
        "in-call cpu ms/scan": in_call_ms / scans if scans else None,
        "wall ms/scan": wall_ms / scans if scans else None,
    }


def mean(summaries):
    means = {}
    for name in summaries[0]:
        values = [s[name] for s in summaries if s[name] is not None]
        means[name] = sum(values) / len(values) if values else None
    return means


def compare(first, second):
    """Scans that differ in work or verdict, and the largest difference between their scores."""
    differing = abs(len(first.scans) - len(second.scans))
    largest = 0.0
    for a, b in zip(first.scans, second.scans):
        scored = a["score"] is not None, b["score"] is not None
        if any(a[f] != b[f] for f in WORK_FIELDS) or scored[0] != scored[1]:
            differing += 1
        if all(scored):
            largest = max(largest, abs(a["score"] - b["score"]))
    return differing, largest


def build_spec(spec, default_model):
    """The checkout and model of CHECKOUT or CHECKOUT=MODEL."""
    checkout, named, model = spec.partition("=")
    if not named:
        model = default_model
    if not checkout or not model:
        raise ValueError(f"{spec!r} needs a checkout and a model")
    return checkout, model


def order(round_index, builds):
    indices = list(range(builds))
    return indices if round_index % 2 == 0 else indices[::-1]
