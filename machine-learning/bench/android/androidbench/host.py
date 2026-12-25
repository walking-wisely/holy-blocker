"""PyTorch CPU against LiteRT CPU on this Mac, to see what the format itself costs."""

import statistics
import time
from pathlib import Path

import torch

from nsfwbench.torchmodel import load_torch, synthetic_input

from .convert import interpreter, load_converted, predict

TORCH_MODELS = {"torch-fused-fp32": "fused", "torch-perhead-fp32": "ane"}


def compare(cache: Path, variants: list[str], *, seed: int, threads: int, repeats: int, predicts: int) -> dict:
    torch.set_num_threads(threads)
    x = synthetic_input(seed)
    array = x.numpy()

    def torch_loader(attention):
        def load():
            model = load_torch(cache, attention)

            def once():
                with torch.inference_mode():
                    model(x)

            return once

        return load

    def litert_loader(path):
        def load():
            loaded = interpreter(path, threads)
            return lambda: predict(loaded, array)

        return load

    loaders = {name: torch_loader(attention) for name, attention in TORCH_MODELS.items()}
    for variant in variants:
        loaders[f"litert-{variant}"] = litert_loader(load_converted(cache, variant)[1])

    times: dict[str, list[float]] = {name: [] for name in loaders}
    names = list(loaders)
    for round_ in range(repeats):
        # Rotated so that no model always runs first or after the same neighbour.
        for name in names[round_ % len(names):] + names[: round_ % len(names)]:
            once = loaders[name]()
            once()
            for _ in range(predicts):
                started = time.perf_counter()
                once()
                times[name].append((time.perf_counter() - started) * 1000)
            print(f"round {round_ + 1}: {name}", flush=True)
    return {
        "threads": threads,
        "results": [
            {"name": n, "median_ms": statistics.median(v), "min_ms": min(v), "max_ms": max(v), "runs": len(v)}
            for n, v in times.items()
        ],
    }
