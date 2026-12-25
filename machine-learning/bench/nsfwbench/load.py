"""The process being measured: predicts at a fixed rate until a line arrives on stdin."""

import json
import select
import sys
import time


def paced(predict, rate: float, stop, clock=time.monotonic) -> tuple[int, float]:
    """rate 0 means back to back; stop(timeout) waits and says whether to end."""
    start = due = clock()
    scans = 0
    while not stop(max(0.0, due - clock())):
        if predict:
            predict()
            scans += 1
        due = due + 1 / rate if rate else clock()
    return scans, clock() - start


def main(argv) -> None:
    import coremltools as ct
    import numpy as np

    from .config import INPUT_SHAPE

    rate, seed, *model = argv
    predict = None
    if model:
        package, units = model
        loaded = ct.models.MLModel(package, compute_units=ct.ComputeUnit[units])
        feed = {"image": np.random.default_rng(int(seed)).standard_normal(INPUT_SHAPE).astype(np.float32)}
        for _ in range(3):
            loaded.predict(feed)

        def predict():
            loaded.predict(feed)

    print("ready", flush=True)
    scans, seconds = paced(predict, float(rate), lambda timeout: bool(select.select([sys.stdin], [], [], timeout)[0]))
    print(json.dumps({"scans": scans, "seconds": seconds}), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
