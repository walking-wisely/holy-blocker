import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import art, photos
from .datasets.cli import register as register_datasets
from .evaluate import evaluate

OUTPUT = Path.home() / ".holy-blocker" / "screens"


def inside_repository(path: Path) -> bool:
    return any((parent / ".git").exists() for parent in (path, *path.parents))


def load_truths(directory: Path) -> dict:
    ids = json.loads((directory / "manifest.json").read_text())["screens"]
    return {i: json.loads((directory / f"{i}.json").read_text()) for i in ids}


def generate(args) -> int:
    from .plan import screen_specs
    from .render import render

    prefix = "" if args.art == "photo" else f"{args.art}-"
    out = (args.out or OUTPUT / f"{prefix}seed-{args.seed}").resolve()
    if inside_repository(out):
        print(f"refusing to write inside a repository: {out}", file=sys.stderr)
        return 2
    entries = photos.load_list()
    if args.art == "photo":
        source = photos.CACHE
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda e: photos.fetch(e, source), entries))
        names = [e["file_name"] for e in entries]
    else:
        # As many as the photos, so that a seed lays out the same screens.
        source = photos.CACHE.with_name(args.art)
        names = art.write(args.art, source, len(entries))
    specs = screen_specs(args.seed, args.count)
    failures = render(specs, args.seed, source, names, out)
    (out / "manifest.json").write_text(
        json.dumps({"seed": args.seed, "art": args.art, "screens": [s["id"] for s in specs]})
        + "\n"
    )
    truths = load_truths(out)
    pictures = [p for t in truths.values() for p in t["pictures"] if not p["ignore"]]
    summary = {
        "out": str(out),
        "screens": len(truths),
        "picture_free_screens": sum("no_pictures" in t["tags"] for t in truths.values()),
        "pictures": len(pictures),
        "picture_tags": dict(sorted(Counter(t for p in pictures for t in p["tags"]).items())),
        "mask_failures": len(failures),
    }
    print(json.dumps(summary, indent=2))
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


def overlay(args) -> int:
    from .overlay import draw

    truths = load_truths(args.screens)
    predicted = json.loads(args.predictions.read_text()) if args.predictions else {}
    target = args.screens / "overlays"
    target.mkdir(exist_ok=True)
    for screen_id in args.ids or truths:
        draw(
            args.screens / f"{screen_id}.png",
            truths[screen_id],
            target / f"{screen_id}.png",
            predicted.get(screen_id, ()),
        )
    print(target)
    return 0


def score(args) -> int:
    report = evaluate(
        load_truths(args.screens),
        json.loads(args.predictions.read_text()),
        input_size=args.input_size,
    )
    print(json.dumps(report, indent=2))
    return 0


def build_list(args) -> int:
    pool = photos.build_list(args.annotations, args.count, args.seed)
    print(f"{args.count} of {pool} eligible photos written to {photos.LIST_PATH}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="holy-screens")
    commands = parser.add_subparsers(required=True)

    command = commands.add_parser("generate", help="render a labelled screen set")
    command.add_argument("--seed", type=int, default=1)
    command.add_argument("--count", type=int, default=480)
    command.add_argument("--out", type=Path)
    command.add_argument("--art", choices=["photo", "drawn", "cel"], default="photo")
    command.set_defaults(run=generate)

    command = commands.add_parser("overlay", help="draw boxes over generated screens")
    command.add_argument("screens", type=Path)
    command.add_argument("ids", nargs="*")
    command.add_argument("--predictions", type=Path)
    command.set_defaults(run=overlay)

    command = commands.add_parser("evaluate", help="score predicted boxes")
    command.add_argument("screens", type=Path)
    command.add_argument("predictions", type=Path)
    command.add_argument("--input-size", type=int, default=224, help="model input, for `resolved`")
    command.set_defaults(run=score)

    command = commands.add_parser("build-list", help="rebuild the committed photo list")
    command.add_argument("annotations", type=Path)
    command.add_argument("--count", type=int, default=320)
    command.add_argument("--seed", type=int, default=1)
    command.set_defaults(run=build_list)

    register_datasets(commands)

    args = parser.parse_args()
    raise SystemExit(args.run(args))
