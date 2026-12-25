import time

import numpy as np


def rotated_order(items, repeats: int) -> list[list]:
    items = list(items)
    starts = [r * len(items) // repeats for r in range(repeats)]
    return [items[s:] + items[:s] for s in starts]


def max_prob_diff(logits, reference_probs) -> float:
    logits = np.asarray(logits, np.float64).ravel()
    probs = np.exp(logits - logits.max())
    return float(np.abs(probs / probs.sum() - np.asarray(reference_probs)).max())


def measure(
    predicts: dict, *, repeats: int, seconds: float, warmup: int, reader,
    clock=time.perf_counter, sleep=time.sleep, settle: float = 1.0,
) -> dict:
    """Time each predict callable for `seconds` per repeat, with the counters read around the window."""
    windows = {key: [] for key in predicts}
    for repeat, order in enumerate(rotated_order(predicts, repeats)):
        for key in order:
            predict = predicts[key]
            for _ in range(warmup):
                predict()
            sleep(settle)
            before = reader and reader.snap()
            samples = []
            started = last = clock()
            while last - started < seconds:
                predict()
                now = clock()
                samples.append(now - last)
                last = now
            histograms = reader.histograms(before, reader.snap()) if reader else {}
            windows[key].append(
                {"repeat": repeat, "seconds": last - started, "samples_s": samples, "histograms": histograms}
            )
    return windows
