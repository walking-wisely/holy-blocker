"""uv run --locked python export.py — build data/models/freepik-nsfw from the pinned revision."""

import argparse
from pathlib import Path

from nsfwbench.export import export

HERE = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE.parents[1] / "data/models/freepik-nsfw")
    parser.add_argument("--cache-dir", type=Path, default=HERE / ".cache")
    parser.add_argument("--seed-from", type=Path, help="directory already holding the pinned files")
    args = parser.parse_args()
    record = export(args.cache_dir, args.out, args.seed_from)
    print(f"{args.out}: max probability difference {record['parity']['max_abs_prob_diff']:.5f}")


if __name__ == "__main__":
    main()
