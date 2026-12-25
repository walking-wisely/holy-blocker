"""Turns battery counters and powermetrics text into energy figures."""

import re
from statistics import mean

CONDITIONS = {
    "idle": None,
    "gpu": ("fp16-fused", "CPU_AND_GPU"),
    "ne": ("fp16-fused", "CPU_AND_NE"),
    "ne-rewrite": ("fp16-ane", "CPU_AND_NE"),
}
RAILS = ("CPU", "GPU", "ANE", "Combined")
# The CPU rail swings by more than a scan costs, which made combined minus idle negative.
ACCELERATOR_RAILS = ("GPU", "ANE")
HEADER = "*** Sampled system activity"


class OnCharger(RuntimeError):
    pass


def battery_counters(battery: dict) -> tuple[int, int]:
    """From `ioreg -a -c AppleSmartBattery`; the rest of that record identifies the hardware."""
    if battery["ExternalConnected"]:
        raise OnCharger("unplug the charger and start again")
    telemetry = battery["PowerTelemetryData"]
    return telemetry["SystemLoadAccumulatorCount"], telemetry["AccumulatedSystemLoad"]


def battery_watts(samples: list) -> float:
    """samples are [time, count, total]; total accumulates milliwatts once per count."""
    (_, count0, total0), (_, count1, total1) = samples[0], samples[-1]
    return (total1 - total0) / (count1 - count0) / 1000


def parse_powermetrics(text: str) -> list[dict]:
    samples = []
    for block in text.split(HEADER)[1:]:
        sample = {}
        for rail in RAILS:
            found = re.findall(rf"^{rail} Power.*?: (\d+) mW", block, re.MULTILINE)
            if found:
                sample[rail] = int(found[0])
        samples.append(sample)
    return samples


def complete_window(samples: list, start: int, n: int) -> list | None:
    """n samples begun after `start` of them existed, once the last is fully written."""
    first = start + 1
    return samples[first : first + n] if len(samples) >= first + n + 1 else None


def mean_watts(samples: list[dict]) -> dict:
    if not samples:
        raise ValueError("no powermetrics samples")
    missing = [rail for rail in RAILS if any(rail not in s for s in samples)]
    if missing:
        raise ValueError(f"powermetrics samples without {', '.join(missing)} power")
    return {rail: mean(s[rail] for s in samples) / 1000 for rail in RAILS}


def _summarize(runs: list[dict], watts) -> dict:
    idle = {r["repeat"]: watts(r) for r in runs if r["condition"] == "idle"}
    found = {}
    for condition in dict.fromkeys([*CONDITIONS, *(r["condition"] for r in runs)]):
        own = [r for r in runs if r["condition"] == condition]
        if not own:
            continue
        values = [watts(r) for r in own]
        row = found[condition] = {
            "repeats": len(own), "watts": mean(values), "min": min(values), "max": max(values),
        }
        if condition != "idle":
            row["scan_rate"] = sum(r["scans"] for r in own) / sum(r["seconds"] for r in own)
        if condition == "idle":
            continue
        paired = [r for r in own if r["repeat"] in idle]
        row["paired"] = len(paired)
        if not paired:
            continue
        extra = [watts(r) - idle[r["repeat"]] for r in paired]
        row["extra"] = {"mean": mean(extra), "min": min(extra), "max": max(extra)}
        rate = sum(r["scans"] for r in paired) / sum(r["seconds"] for r in paired)
        if rate:
            row["joules_per_scan"] = mean(extra) / rate
    return found


def summarize_battery(runs: list[dict]) -> dict:
    return _summarize(runs, lambda r: r["watts"])


def summarize_power(runs: list[dict]) -> dict:
    found = _summarize(runs, lambda r: sum(r["mean_w"][rail] for rail in ACCELERATOR_RAILS))
    for condition, row in found.items():
        own = [r["mean_w"] for r in runs if r["condition"] == condition]
        row["rails"] = {rail: mean(w[rail] for w in own) for rail in RAILS}
    return found
