"""Render screens in headless Chromium and check the truth against what was painted."""

import io
import json
import random
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

from .layouts import LAYOUTS, PHOTO_ORIGIN, Ctx, stylesheet
from .truth import build_truth

# Share of a picture's visible rectangle that must be painted by it in the mask pass.
# A circle fills 0.785 of its bounding square.
MIN_PAINTED = {"circle": 0.7, "rounded": 0.85}
DEFAULT_MIN_PAINTED = 0.97

MEASURE = """
() => {
  const rectOf = (r) => [r.left, r.top, r.right - r.left, r.bottom - r.top];
  const chain = (el) => {
    const out = [];
    for (; el; el = el.parentElement) if (el.dataset.layer) out.unshift(Number(el.dataset.layer));
    return out;
  };
  const clip = (el) => {
    const r = el.getBoundingClientRect();
    let [l, t, rt, b] = [r.left, r.top, r.right, r.bottom];
    for (let p = el; ; ) {
      if (getComputedStyle(p).position === "fixed") break;
      p = p.parentElement;
      if (!p || p === document.body) break;
      if (getComputedStyle(p).overflow === "visible") continue;
      const q = p.getBoundingClientRect();
      const x = q.left + p.clientLeft, y = q.top + p.clientTop;
      l = Math.max(l, x); t = Math.max(t, y);
      rt = Math.min(rt, x + p.clientWidth); b = Math.min(b, y + p.clientHeight);
    }
    l = Math.max(l, 0); t = Math.max(t, 0);
    rt = Math.min(rt, innerWidth); b = Math.min(b, innerHeight);
    return [l, t, Math.max(0, rt - l), Math.max(0, b - t)];
  };
  const radius = (el) => parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
  return {
    items: [...document.querySelectorAll("[data-gt]")].map((el) => ({
      kind: el.dataset.gt,
      tags: (el.dataset.tags || "").split(","),
      chain: chain(el),
      box: clip(el),
      full: rectOf(el.getBoundingClientRect()),
    })),
    layers: [...document.querySelectorAll("[data-layer]")].map((el) => ({
      chain: chain(el),
      box: clip(el),
      radius: radius(el),
    })),
  };
}
"""


def screen_html(spec: dict, seed: int, photos: list[str]) -> str:
    rng = random.Random(f"{seed}:{spec['index']}:content")
    ctx = Ctx(rng, spec["width"], spec["height"], photos, spec["no_pictures"])
    body = LAYOUTS[spec["layout"]](ctx)
    css = stylesheet(rng, spec["layout"], spec["theme"])
    return f"<!doctype html><meta charset=utf-8><style>{css}</style><body>{body}</body>"


def render(specs: list[dict], seed: int, photo_dir: Path, photos: list[str], out: Path):
    """Write `<id>.png` and `<id>.json` per spec; return the mask-pass failures."""
    failures = []
    out.mkdir(parents=True, exist_ok=True)

    def serve(route):
        url = route.request.url
        name = url.removeprefix(PHOTO_ORIGIN)
        if url.startswith(PHOTO_ORIGIN) and name in photos:
            kind = "image/png" if name.endswith(".png") else "image/jpeg"
            route.fulfill(path=photo_dir / name, content_type=kind)
        else:
            route.abort()

    with sync_playwright() as play:
        browser = play.chromium.launch(
            args=[
                "--force-color-profile=srgb",
                "--disable-gpu",
                "--num-raster-threads=1",
                "--disable-partial-raster",
            ]
        )
        for spec in specs:
            page = browser.new_page(
                viewport={"width": spec["width"], "height": spec["height"]},
                device_scale_factor=spec["scale"],
                java_script_enabled=True,
            )
            page.route("**/*", serve)
            page.set_content(screen_html(spec, seed, photos), wait_until="load")
            page.evaluate("() => document.fonts.ready.then(() => null)")
            truth = build_truth(
                page.evaluate(MEASURE), spec["width"], spec["height"], spec["scale"]
            )
            truth = {k: spec[k] for k in ("id", "layout", "theme", "scale")} | truth
            page.screenshot(path=out / f"{spec['id']}.png")
            page.evaluate("() => document.documentElement.classList.add('mask')")
            mask = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
            failures += [f"{spec['id']}: {m}" for m in check_mask(truth, np.asarray(mask))]
            (out / f"{spec['id']}.json").write_text(json.dumps(truth, separators=(",", ":")))
            page.close()
        browser.close()
    return failures


def check_mask(truth: dict, pixels: np.ndarray) -> list[str]:
    """`pixels` is the screen with every picture painted magenta and overlays hidden."""
    magenta = (pixels[..., 0] == 255) & (pixels[..., 1] == 0) & (pixels[..., 2] == 255)
    outside = magenta.copy()
    problems = []
    for number, picture in enumerate(truth["pictures"]):
        painted = total = 0
        for x, y, w, h in picture["visible"]:
            outside[max(0, y - 2) : y + h + 2, max(0, x - 2) : x + w + 2] = False
            # The outermost pixel may round either way at a fractional edge.
            inner = magenta[y + 1 : y + h - 1, x + 1 : x + w - 1]
            painted += int(inner.sum())
            total += inner.size
        least = min(
            [MIN_PAINTED[t] for t in picture["tags"] if t in MIN_PAINTED] or [DEFAULT_MIN_PAINTED]
        )
        if not picture["ignore"] and painted < least * total:
            problems.append(f"picture {number} {picture['box']} painted {painted / total:.2f}")
    if outside.sum():
        rows, columns = np.nonzero(outside)
        problems.append(
            f"{outside.sum()} picture pixels outside any box, from "
            f"({columns.min()}, {rows.min()}) to ({columns.max()}, {rows.max()})"
        )
    return problems
