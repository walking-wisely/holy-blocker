"""DRAM traffic from the bandwidth histograms of the private IOReport "PMP / DCS BW" channels."""

import re

TOTAL = "AMCC"
UNIT_CHANNEL = {"CPU_AND_GPU": "AGX", "CPU_AND_NE": "ANE0"}
DIRECTIONS = ("RD", "WR")
CHANNELS = tuple(f"{c} {d}" for c in (*UNIT_CHANNEL.values(), TOTAL) for d in DIRECTIONS)


def estimate(histogram: list | None) -> dict | None:
    # No public documentation: the first label being one bucket width, not zero, is why each
    # label is read as the upper edge of its bucket.
    matches = [(re.fullmatch(r"\s*(\d+)GB/s", label), count) for label, count in histogram or []]
    if not matches or not all(m for m, _ in matches):
        return None
    edges = [int(m.group(1)) for m, _ in matches]
    counts = [count for _, count in matches]
    total = sum(counts)
    if not total:
        return {"low_gbs": 0.0, "high_gbs": float(edges[0]), "top_share": 0.0, "samples": 0}
    high = sum(e * c for e, c in zip(edges, counts)) / total
    low = sum(e * c for e, c in zip([0, *edges], counts)) / total
    return {"low_gbs": low, "high_gbs": high, "top_share": counts[-1] / total, "samples": total}


def traffic_per_predict(histograms: dict, channel: str, seconds: float, predicts: int) -> dict | None:
    found = estimate(histograms.get(channel))
    if found is None:
        return None
    reference = estimate(histograms.get(f"{TOTAL} {channel.split()[-1]}"))
    expected = reference["samples"] if reference else 0
    coverage = min(1.0, found["samples"] / expected) if expected else None
    mb = 1000 * seconds / predicts
    return {
        # ANE0 was observed to record no samples while the Neural Engine is idle.
        "low_mb": found["low_gbs"] * (coverage or 0.0) * mb,
        "high_mb": found["high_gbs"] * mb,
        "top_share": found["top_share"],
        "coverage": coverage,
    }
