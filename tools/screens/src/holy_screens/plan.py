"""Which screens a seed produces. A spec does not depend on the requested count."""

import random

from .layouts import DESKTOP_SIZES, LAYOUTS, PHONE_LAYOUTS, PHONE_SIZES

PICTURE_FREE_EVERY = 5


def screen_specs(seed: int, count: int) -> list[dict]:
    names = list(LAYOUTS)
    specs = []
    for index in range(count):
        layout = names[index % len(names)]
        round_ = index // len(names)
        rng = random.Random(f"{seed}:{index}:spec")
        sizes = DESKTOP_SIZES
        if layout in PHONE_LAYOUTS and rng.random() < 0.25:
            sizes = PHONE_SIZES
        width, height = rng.choice(sizes)
        specs.append(
            {
                "id": f"{index:05}-{layout}",
                "index": index,
                "layout": layout,
                "theme": ("light", "dark")[round_ % 2],
                "scale": (1, 2)[round_ // 2 % 2],
                "width": width,
                "height": height,
                "no_pictures": layout == "flat"
                or round_ % PICTURE_FREE_EVERY == PICTURE_FREE_EVERY - 1,
            }
        )
    return specs
