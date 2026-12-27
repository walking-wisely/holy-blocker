import argparse
import json
import sys
from pathlib import Path

from .download import FILES, ROOT, download

RUNS = ROOT.parent / "runs" / "latest"
AUDIT = ROOT.parent / "audit"


def _download(args) -> int:
    download(args.datasets, args.root)
    return 0


def _prepare(args) -> int:
    from .prepare import prepare

    for dataset in args.datasets:
        print(json.dumps(prepare(dataset, args.root)))
    return 0


def _run(args) -> int:
    from .run import markdown, run

    result = run(args.out, args.jobs, args.root, minutes=args.minutes)
    for side in result:
        print(f"\n## {side}\n\n{markdown(result, side)}")
    return 0


def _audit_sample(args) -> int:
    from .run import audit_sample

    try:
        audit_sample(
            args.run_dir, args.out, args.root, overwrite_answers=args.overwrite_answers
        )
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(args.out)
    return 0


def _audit_score(args) -> int:
    from .run import audit_score

    print(json.dumps(audit_score(args.run_dir, args.out, args.root), indent=2))
    return 0


def _name(value: str) -> str:
    """`choices` would refuse the default list on some Python versions."""
    if value not in {f.dataset for f in FILES}:
        raise argparse.ArgumentTypeError(f"unknown dataset {value!r}")
    return value


def register(commands) -> None:
    parser = commands.add_parser("datasets", help="measure the finder on public GUI datasets")
    parser.add_argument("--root", type=Path, default=ROOT)
    steps = parser.add_subparsers(required=True)
    names = sorted({f.dataset for f in FILES})

    command = steps.add_parser("download", help="fetch the pinned files")
    command.add_argument("datasets", nargs="*", default=names, type=_name)
    command.set_defaults(run=_download)

    command = steps.add_parser("prepare", help="write screenshots and truth files")
    command.add_argument("datasets", nargs="*", default=names, type=_name)
    command.set_defaults(run=_prepare)

    command = steps.add_parser("run", help="run the finder on every prepared set")
    command.add_argument("--out", type=Path, default=RUNS)
    command.add_argument("--jobs", type=int, default=6)
    command.add_argument("--minutes", type=float, help="start no new shard after this; 0 only reports")
    command.set_defaults(run=_run)

    for name, handler in (("audit-sample", _audit_sample), ("audit-score", _audit_score)):
        command = steps.add_parser(name)
        command.add_argument("--run", dest="run_dir", type=Path, default=RUNS)
        command.add_argument("--out", type=Path, default=AUDIT)
        command.set_defaults(run=handler)
        if name == "audit-sample":
            command.add_argument("--overwrite-answers", action="store_true")
