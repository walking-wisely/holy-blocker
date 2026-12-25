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
    loaders: dict, *, repeats: int, seconds: float, warmup: int, reader, document: dict, write,
    clock=time.perf_counter, sleep=time.sleep, settle: float = 1.0,
) -> None:
    """Time each model for `seconds` per repeat, with the counters read around the window.

    A loader returns (predict, result fields). Windows go into `document`, keyed by (variant,
    compute units), and `write` saves it after each one.
    """
    results, failed = {}, set()
    for repeat, order in enumerate(rotated_order(loaders, repeats)):
        for key in order:
            if key in failed:
                continue
            try:
                predict, fields = loaders[key]()
                if key not in results:
                    results[key] = {**fields, "windows": []}
                    document["results"].append(results[key])
                window = _window(predict, seconds, warmup, reader, clock, sleep, settle)
                # The next load must not find this model still resident.
                del predict
                results[key]["windows"].append({"repeat": repeat, **window})
            except Exception as error:
                failed.add(key)
                predict = None
                document["failed"].append(
                    {"variant": key[0], "compute_units": key[1], "error": f"{type(error).__name__}: {error}"}
                )
            write(document)


def _window(predict, seconds, warmup, reader, clock, sleep, settle) -> dict:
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
    return {"seconds": last - started, "samples_s": samples, "histograms": histograms}
