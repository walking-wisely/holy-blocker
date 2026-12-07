"""Coverage grids and field checks for the flow documents under `docs/flows/`.

A directory holding `NN-*.md` phase files is a flow. Each `##` heading in a phase
file is a step, and each `##` heading in `hops.md` is a hop.

    python -m tools.plan.flowdoc scaffold docs/flows/<flow>/<os>
    python -m tools.plan.flowdoc check
    python -m tools.plan.flowdoc queue
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from tools.plan.doclint import _lines_outside_fences

ROOT = Path(__file__).resolve().parents[2]

FAILURE_CLASSES = (
    "fails",
    "slow-or-hangs",
    "runs-twice",
    "out-of-order",
    "crashes-midway",
    "dependency-down",
    "bad-input",
    "gap-between-steps",
    "fails-open-silently",
    "os-revokes-or-kills",
    "user-bypasses",
)
STRIDE = (
    "spoofing",
    "tampering",
    "repudiation",
    "information-disclosure",
    "denial-of-service",
    "elevation-of-privilege",
)
PAGES = ("README.md", "states.md", "hops.md", "assumptions.md", "data.md", "security.md")
PARENT_SECTIONS = ("Invariants", "Attackers")
HANDLING = ("handled", "partially handled", "not handled")
EVIDENCE = ("observed", "code-read", "untested")
VERDICTS = ("undecided", "fix", "accept", "later")
FINDING_VALUES = {
    "Class": FAILURE_CLASSES,
    "Stride": STRIDE,
    "Fails": ("open", "closed", "neither"),
    "Handling": HANDLING,
    "Evidence": EVIDENCE,
    "Verdict": VERDICTS,
}
FAILURE_FIELDS = ("Class", "Fails", "Handling", "Evidence", "Detection")
SECURITY_FIELDS = ("Step", "Stride", "Attacker", "Handling", "Evidence", "Detection")
PRIVACY_FIELDS = ("Step", "Handling", "Evidence", "Detection")
ASSUMPTION_STATUS = ("verified", "unverified", "does not hold")
ASSUMPTION_FIELDS = ("Status", "Basis", "Breaks")

_PHASE_NAME = re.compile(r"^\d\d-.+\.md$")
_HEADING = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_FIELD = re.compile(r"^- ([A-Za-z]+):\s*(.*?)\s*$")
_NOT_APPLICABLE = re.compile(r"^n/a:\s*\S.{7,}$")


@dataclass
class Block:
    page: Path
    section: str
    name: str
    fields: dict[str, str] = field(default_factory=dict)


def _sections(path: Path) -> list[str]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    matches = (_HEADING.match(line) for _, line in _lines_outside_fences(text))
    return [m.group(2) for m in matches if m and m.group(1) == "##"]


def _blocks(path: Path) -> list[Block]:
    """The `###` blocks of a page, each with its `- Key: value` lines."""
    if not path.exists():
        return []
    blocks: list[Block] = []
    section, current = "", None
    for _, line in _lines_outside_fences(path.read_text(encoding="utf-8")):
        heading = _HEADING.match(line)
        if heading and heading.group(1) == "##":
            section, current = heading.group(2), None
        elif heading:
            current = Block(path, section, heading.group(2))
            blocks.append(current)
        elif current and (entry := _FIELD.match(line)):
            current.fields[entry.group(1)] = entry.group(2)
    return blocks


def _covers(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return []
    front = lines[1 : lines.index("---", 1)]
    return [line.strip()[2:].strip() for line in front if line.strip().startswith("- ")]


def _phases(flow: Path) -> list[Path]:
    return sorted(p for p in flow.glob("*.md") if _PHASE_NAME.match(p.name))


def flows(root: Path) -> list[Path]:
    base = Path(root) / "docs" / "flows"
    return sorted({p.parent for p in base.rglob("*.md") if _PHASE_NAME.match(p.name)})


def _grids(flow: Path) -> list[tuple[str, list[str], tuple[str, ...]]]:
    """Every grid a flow owes: file name, row names, column names."""
    owed = []
    for phase in _phases(flow):
        steps = _sections(phase)
        owed.append((f"{phase.stem}.failure.toml", steps, FAILURE_CLASSES))
        owed.append((f"{phase.stem}.security.toml", steps, STRIDE))
    hops = _sections(flow / "hops.md")
    if hops:
        owed.append(("hops.security.toml", hops, STRIDE))
    return owed


def _toml_value(value: object) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def scaffold(flow: Path) -> None:
    """Write the grids, keeping every cell already filled."""
    grid_dir = Path(flow) / "grid"
    grid_dir.mkdir(exist_ok=True)
    for name, rows, columns in _grids(Path(flow)):
        path = grid_dir / name
        old = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        out = []
        for row in rows:
            out.append(f"[{_toml_value(row)}]")
            cells = old.get(row, {})
            out.extend(f"{column} = {_toml_value(cells.get(column, ''))}" for column in columns)
            out.append("")
        path.write_text("\n".join(out), encoding="utf-8")


def _check_grid(path: Path, rows: list[str], columns: tuple[str, ...], findings: set[str]):
    if not path.exists():
        yield f"{path}: missing; run `flowdoc scaffold`"
        return
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        yield f"{path}: {error}"
        return
    for row in table:
        if row not in rows:
            yield f"{path}: [{row}]: no such step or hop"
    for row in rows:
        if row not in table:
            yield f"{path}: [{row}]: row missing"
            continue
        for column in columns:
            if column not in table[row]:
                yield f"{path}: [{row}] {column}: column missing"
                continue
            value = table[row][column]
            names = value if isinstance(value, list) else [value]
            if not names or not all(isinstance(n, str) and n for n in names):
                yield f"{path}: [{row}] {column}: empty"
                continue
            for name in names:
                if name.startswith("n/a"):
                    if not _NOT_APPLICABLE.match(name):
                        yield f"{path}: [{row}] {column}: write `n/a: <reason>`"
                elif name not in findings:
                    yield f"{path}: [{row}] {column}: no finding named `{name}`"


def _check_fields(block: Block, required: tuple[str, ...], allowed: dict[str, tuple[str, ...]]):
    where = f"{block.page}: {block.name}"
    for key in required:
        if not block.fields.get(key):
            yield f"{where}: no {key}"
    for key, values in allowed.items():
        value = block.fields.get(key)
        if value and value not in values:
            yield f"{where}: {key} `{value}` is not one of {', '.join(values)}"


def _findings(flow: Path) -> list[tuple[Block, tuple[str, ...]]]:
    found = [(b, FAILURE_FIELDS) for phase in _phases(flow) for b in _blocks(phase)]
    for page, required in (("security.md", SECURITY_FIELDS), ("data.md", PRIVACY_FIELDS)):
        found += [(b, required) for b in _blocks(flow / page) if b.section == "Findings"]
    return found


def _check_flow(root: Path, flow: Path):
    for page in PAGES:
        if not (flow / page).exists():
            yield f"{flow}: no {page}"
    headings = _sections(flow / "README.md") + _sections(flow.parent / "README.md")
    for section in PARENT_SECTIONS:
        if section not in headings:
            yield f"{flow}: no `## {section}` here or in the parent README.md"

    for phase in _phases(flow):
        covered = _covers(phase)
        if not covered:
            yield f"{phase}: no covers list in front matter"
        for path in covered:
            if not (root / path).exists():
                yield f"{phase}: covers `{path}`, which does not exist"

    steps = {s for phase in _phases(flow) for s in _sections(phase)}
    places = steps | set(_sections(flow / "hops.md"))
    names: set[str] = set()
    for block, required in _findings(flow):
        if block.name in names:
            yield f"{block.page}: {block.name}: finding name used twice"
        names.add(block.name)
        yield from _check_fields(block, required, FINDING_VALUES)
        where = f"{block.page}: {block.name}"
        if block.fields.get("Handling") != "handled" and not block.fields.get("Verdict"):
            yield f"{where}: no Verdict"
        if block.fields.get("Verdict") == "accept" and not block.fields.get("Reason"):
            yield f"{where}: accept needs a Reason"
        step = block.fields.get("Step")
        if step and step not in places:
            yield f"{where}: Step `{step}` is not a step or hop of this flow"

    for block in _blocks(flow / "assumptions.md"):
        status = {"Status": ASSUMPTION_STATUS}
        yield from _check_fields(block, ASSUMPTION_FIELDS, status)
        if block.fields.get("Status") != "unverified" and not block.fields.get("Environment"):
            yield f"{block.page}: {block.name}: no Environment it was checked on"

    for name, rows, columns in _grids(flow):
        yield from _check_grid(flow / "grid" / name, rows, columns, names)


def check(root: Path) -> list[str]:
    return [problem for flow in flows(root) for problem in _check_flow(Path(root), flow)]


def queue(root: Path) -> list[str]:
    return [
        f"{block.page.relative_to(root).as_posix()}: {block.name}"
        for flow in flows(root)
        for block, _ in _findings(flow)
        if block.fields.get("Verdict") == "undecided"
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flowdoc")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scaffold").add_argument("flow", type=Path)
    commands.add_parser("check")
    commands.add_parser("queue")
    args = parser.parse_args(argv)

    if args.command == "scaffold":
        if not _phases(args.flow):
            print(f"{args.flow}: no NN-*.md phase files", file=sys.stderr)
            return 1
        scaffold(args.flow)
        return 0
    if args.command == "queue":
        print("\n".join(queue(ROOT)) or "nothing awaits a verdict")
        return 0
    problems = check(ROOT)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"flowdoc: {len(flows(ROOT))} flows, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
