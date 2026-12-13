"""Coverage grids and field checks for the flow documents under `docs/flows/`.

`docs/flows/<flow>/<os>/` is a flow. Each `##` heading in an `NN-*.md` phase file
is a step, and each `##` heading in `hops.md` is a hop.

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

from tools.plan.doclint import _FENCE, _lines_outside_fences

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
SHARED = "shared"
PENDING = "Not analysed yet"
SHARED_SECTIONS = ("Guarantees", "Requires from callers")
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
HOP_FIELDS = ("Handling", "Evidence", "Detection")
ASSUMPTION_STATUS = ("verified", "unverified", "does not hold")
ASSUMPTION_VALUES = {"Status": ASSUMPTION_STATUS, "Verdict": VERDICTS}
ASSUMPTION_FIELDS = ("Status", "Basis", "Breaks")

_PHASE_NAME = re.compile(r"^\d\d-.+\.md$")
_HEADING = re.compile(r"^(#{2,6})\s+(.+?)\s*$")
_FIELD = re.compile(r"^- ([A-Za-z]+):\s*(.*?)\s*$")
_REASONED = re.compile(r"^(n/a|embargoed):\s*\S.{7,}$")
_NOT_A_REASON = re.compile(r"not (looked|checked|applicable|analy[sz]ed|reviewed)|\btodo\b", re.I)


class ScaffoldError(Exception):
    pass


@dataclass
class Block:
    page: Path
    section: str
    name: str
    fields: dict[str, str] = field(default_factory=dict)
    repeated: list[str] = field(default_factory=list)


def _headings(path: Path) -> list[tuple[int, str]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    matches = (_HEADING.match(line) for _, line in _lines_outside_fences(text))
    return [(len(m.group(1)), m.group(2)) for m in matches if m]


def _sections(path: Path) -> list[str]:
    return [name for level, name in _headings(path) if level == 2]


def _blocks(path: Path) -> list[Block]:
    """The `###` blocks of a page, each with its `- Key: value` lines."""
    if not path.exists():
        return []
    blocks: list[Block] = []
    section, current = "", None
    for _, line in _lines_outside_fences(path.read_text(encoding="utf-8")):
        heading = _HEADING.match(line)
        if heading and len(heading.group(1)) == 2:
            section, current = heading.group(2), None
        elif heading and len(heading.group(1)) == 3:
            current = Block(path, section, heading.group(2))
            blocks.append(current)
        elif heading:
            current = None
        elif current and (entry := _FIELD.match(line)):
            if entry.group(1) in current.fields:
                current.repeated.append(entry.group(1))
            current.fields[entry.group(1)] = entry.group(2)
    return blocks


def _unclosed_fence(path: Path) -> bool:
    opener = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        fence = _FENCE.match(line)
        if not fence:
            continue
        marker, rest = fence.group(1), fence.group(2)
        if not opener:
            if not (marker[0] == "`" and "`" in rest):
                opener = marker
        elif marker[0] == opener[0] and len(marker) >= len(opener) and not rest.strip():
            opener = ""
    return bool(opener)


def _covers(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return []
    front = lines[1 : lines.index("---", 1)]
    return [line.strip()[2:].strip() for line in front if line.strip().startswith("- ")]


def _phases(flow: Path) -> list[Path]:
    return sorted(p for p in flow.glob("*.md") if _PHASE_NAME.match(p.name))


def _is_shared(flow: Path) -> bool:
    return flow.parent.name == SHARED


def flows(root: Path) -> list[Path]:
    base = Path(root) / "docs" / "flows"
    return sorted(p for p in base.glob("*/*") if p.is_dir())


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


def _places(flow: Path) -> list[str]:
    return [s for page in (*_phases(flow), flow / "hops.md") for s in _sections(page)]


def _repeated(names: list[str]) -> list[str]:
    return sorted({name for name in names if names.count(name) > 1})


def _toml_value(value: object) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def scaffold(flow: Path) -> None:
    """Write the grids, keeping every filled cell, or write nothing."""
    flow = Path(flow)
    grid_dir = flow / "grid"
    if repeated := _repeated(_places(flow)):
        raise ScaffoldError(f"step or hop name used twice: {', '.join(repeated)}")
    owed = {name: (rows, columns) for name, rows, columns in _grids(flow)}
    old: dict[str, dict] = {}
    for path in sorted(grid_dir.glob("*.toml")):
        try:
            old[path.name] = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as error:
            raise ScaffoldError(f"{path}: {error}") from error
        rows, columns = owed.get(path.name, ([], ()))
        for row, cells in old[path.name].items():
            filled = cells if isinstance(cells, dict) else {"": cells}
            for column, value in filled.items():
                if value and (row not in rows or column not in columns):
                    raise ScaffoldError(
                        f"{path}: [{row}] {column} is filled and has nowhere to go; "
                        "move or delete it by hand"
                    )
    grid_dir.mkdir(exist_ok=True)
    for name, (rows, columns) in owed.items():
        out = []
        for row in rows:
            out.append(f"[{_toml_value(row)}]")
            cells = old.get(name, {}).get(row, {})
            out.extend(f"{column} = {_toml_value(cells.get(column, ''))}" for column in columns)
            out.append("")
        (grid_dir / name).write_text("\n".join(out), encoding="utf-8")


def _place(block: Block) -> str:
    return block.fields.get("Step") or block.section


def _pending(flow: Path) -> list[str]:
    """The pages listed under `## Not analysed yet`, whose grid cells may be empty."""
    readme = flow / "README.md"
    if not readme.exists():
        return []
    listed, inside = [], False
    for _, line in _lines_outside_fences(readme.read_text(encoding="utf-8")):
        if line.startswith("## "):
            inside = line[3:].strip() == PENDING
        elif inside and line.startswith("- "):
            listed.append(line[2:].strip().strip("`"))
    return listed


def _check_grid(
    path: Path,
    rows: list[str],
    columns: tuple[str, ...],
    findings: dict[str, str],
    named: set[tuple[str, str, str]],
):
    if not path.exists():
        yield f"{path}: missing; run `flowdoc scaffold`"
        return
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        yield f"{path}: {error}"
        return
    kind = path.name.split(".")[-2]
    for row in table:
        if row not in rows:
            yield f"{path}: [{row}]: no such step or hop"
    for row in rows:
        if row not in table:
            yield f"{path}: [{row}]: row missing"
            continue
        if not isinstance(table[row], dict):
            yield f"{path}: [{row}]: not a table"
            continue
        for column in table[row]:
            if column not in columns:
                yield f"{path}: [{row}] {column}: unknown column"
        for column in columns:
            if column not in table[row]:
                yield f"{path}: [{row}] {column}: column missing"
                continue
            value = table[row][column]
            if value == "" or value == []:
                yield f"{path}: [{row}] {column}: empty"
                continue
            names = value if isinstance(value, list) else [value]
            if not all(isinstance(n, str) and n for n in names):
                yield f"{path}: [{row}] {column}: not a finding name or a list of them"
                continue
            for name in names:
                if name.startswith(("n/a", "embargoed")):
                    if not _REASONED.match(name) or _NOT_A_REASON.search(name):
                        yield f"{path}: [{row}] {column}: `{name}` gives no reason"
                elif name not in findings:
                    yield f"{path}: [{row}] {column}: no finding named `{name}`"
                elif findings[name] != row:
                    yield f"{path}: [{row}] {column}: `{name}` belongs to another step or hop"
                else:
                    named.add((kind, row, name))


def _check_fields(block: Block, required: tuple[str, ...], allowed: dict[str, tuple[str, ...]]):
    where = f"{block.page}: {block.name}"
    for key in block.repeated:
        yield f"{where}: {key} given twice"
    for key in required:
        if not block.fields.get(key):
            yield f"{where}: no {key}"
    for key, values in allowed.items():
        value = block.fields.get(key)
        if value and value not in values:
            yield f"{where}: {key} `{value}` is not one of {', '.join(values)}"
    if block.fields.get("Verdict") == "accept" and not block.fields.get("Reason"):
        yield f"{where}: accept needs a Reason"


def _check_test(root: Path, block: Block):
    where = f"{block.page}: {block.name}"
    test = block.fields.get("Test")
    if not test:
        if block.fields.get("Handling") in ("handled", "partially handled"):
            yield f"{where}: no Test (`path::name`, or `none`)"
        return
    if test in ("none", "unchecked"):
        return
    path, separator, name = test.strip("`").partition("::")
    target = (root / path).resolve()
    if (
        not separator
        or not name
        or not target.is_relative_to(Path(root).resolve())
        or not target.is_file()
    ):
        yield f"{where}: Test `{test}` is not `path::name` in a file of this repository"
        return
    definition = rf"\b(def|fn|fun|func)\s+`?{re.escape(name)}(?!\w)"
    if not re.search(definition, target.read_text(encoding="utf-8", errors="replace")):
        yield f"{where}: Test `{name}` is not defined in {path}"


def _findings(flow: Path) -> list[tuple[Block, tuple[str, ...]]]:
    found = [(b, FAILURE_FIELDS) for phase in _phases(flow) for b in _blocks(phase)]
    found += [(b, HOP_FIELDS) for b in _blocks(flow / "hops.md")]
    for page, required in (("security.md", SECURITY_FIELDS), ("data.md", PRIVACY_FIELDS)):
        found += [(b, required) for b in _blocks(flow / page) if b.section == "Findings"]
    return found


def _check_headings(flow: Path):
    """Headings and files that would otherwise be read by nothing."""
    for page in sorted(flow.glob("*.md")):
        if page.name not in PAGES and not _PHASE_NAME.match(page.name):
            yield f"{flow}: {page.name} is neither a flow page nor an NN-name.md phase"
            continue
        if _unclosed_fence(page):
            yield f"{page}: unclosed code fence hides what follows"
        for level, name in _headings(page):
            if level > 3:
                yield f"{page}: `{name}` is deeper than `###` and is not read"
    for block in _blocks(flow / "states.md"):
        yield f"{block.page}: `{block.name}`: findings do not go here"
    for page in ("security.md", "data.md"):
        for block in _blocks(flow / page):
            if block.section != "Findings":
                yield f"{block.page}: `{block.name}` is outside `## Findings`"


def _check_flow(root: Path, flow: Path):
    readme = _sections(flow / "README.md")
    if _is_shared(flow):
        for section in SHARED_SECTIONS:
            if section not in readme:
                yield f"{flow}: README.md has no `## {section}`"
        if not _phases(flow):
            yield from _check_headings(flow)
            return
    else:
        for page in PAGES:
            if not (flow / page).exists():
                yield f"{flow}: no {page}"
        headings = readme + _sections(flow.parent / "README.md")
        for section in PARENT_SECTIONS:
            if section not in headings:
                yield f"{flow}: no `## {section}` here or in the parent README.md"
        if not _phases(flow):
            yield f"{flow}: no NN-name.md phase files"
        if not _sections(flow / "hops.md"):
            yield f"{flow / 'hops.md'}: no hops"
        if not _blocks(flow / "assumptions.md"):
            yield f"{flow / 'assumptions.md'}: no assumptions"
        data = flow / "data.md"
        rows = data.read_text(encoding="utf-8").splitlines() if data.exists() else []
        if sum(line.startswith("|") for line in rows) < 3:
            yield f"{data}: no data table"

    yield from _check_headings(flow)
    for phase in _phases(flow):
        if not _sections(phase):
            yield f"{phase}: no steps"
        covered = _covers(phase)
        if not covered:
            yield f"{phase}: no covers list in front matter"
        for path in covered:
            if not (root / path).exists():
                yield f"{phase}: covers `{path}`, which does not exist"

    places = _places(flow)
    for name in _repeated(places):
        yield f"{flow}: step or hop name `{name}` used twice"
    findings: dict[str, str] = {}
    for block, required in _findings(flow):
        if block.name in findings:
            yield f"{block.page}: {block.name}: finding name used twice"
        findings[block.name] = _place(block)
        yield from _check_fields(block, required, FINDING_VALUES)
        yield from _check_test(root, block)
        where = f"{block.page}: {block.name}"
        if block.fields.get("Handling") != "handled" and not block.fields.get("Verdict"):
            yield f"{where}: no Verdict"
        step = block.fields.get("Step")
        if step and step not in places:
            yield f"{where}: Step `{step}` is not a step or hop of this flow"

    for block in _blocks(flow / "assumptions.md"):
        yield from _check_fields(block, ASSUMPTION_FIELDS, ASSUMPTION_VALUES)
        status = block.fields.get("Status")
        if status != "unverified" and not block.fields.get("Environment"):
            yield f"{block.page}: {block.name}: no Environment it was checked on"
        if status == "does not hold" and not block.fields.get("Verdict"):
            yield f"{block.page}: {block.name}: no Verdict"

    named: set[tuple[str, str, str]] = set()
    owed = _grids(flow)
    pending = _pending(flow)
    unfinished = set()
    for name, rows, columns in owed:
        page = f"{name.rsplit('.', 2)[0]}.md"
        for problem in _check_grid(flow / "grid" / name, rows, columns, findings, named):
            if page in pending and problem.endswith(": empty"):
                unfinished.add(page)
            else:
                yield problem
    for page in pending:
        if page not in unfinished:
            yield f"{flow / 'README.md'}: `{page}` is listed as not analysed but owes no cell"
    for path in sorted((flow / "grid").glob("*.toml")):
        if path.name not in {name for name, _, _ in owed}:
            yield f"{path}: no phase or hops page owes this grid"
    needing_a_cell = [(b, "failure") for phase in _phases(flow) for b in _blocks(phase)]
    needing_a_cell += [
        (b, "security") for b in _blocks(flow / "security.md") if b.section == "Findings"
    ]
    for block, kind in needing_a_cell:
        if (kind, _place(block), block.name) not in named:
            yield f"{block.page}: {block.name}: no cell of the {kind} grid names it"


def check(root: Path) -> list[str]:
    return [problem for flow in flows(root) for problem in _check_flow(Path(root), flow)]


def queue(root: Path) -> list[str]:
    waiting = []
    for flow in flows(root):
        blocks = [block for block, _ in _findings(flow)] + _blocks(flow / "assumptions.md")
        waiting += [
            f"{block.page.relative_to(root).as_posix()}: {block.name}"
            for block in blocks
            if block.fields.get("Verdict") == "undecided"
        ]
    return waiting


def coverage(root: Path) -> list[str]:
    return [
        "\t".join((
            block.fields.get("Handling", "?"),
            block.fields.get("Test", "-"),
            f"{block.page.relative_to(root).as_posix()}: {block.name}",
        ))
        for flow in flows(root)
        for block, _ in _findings(flow)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flowdoc")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scaffold").add_argument("flow", type=Path)
    commands.add_parser("check")
    commands.add_parser("queue")
    commands.add_parser("coverage")
    args = parser.parse_args(argv)

    if args.command == "scaffold":
        if not _phases(args.flow):
            print(f"{args.flow}: no NN-*.md phase files", file=sys.stderr)
            return 1
        try:
            scaffold(args.flow)
        except ScaffoldError as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if args.command == "queue":
        print("\n".join(queue(ROOT)) or "nothing awaits a verdict")
        return 0
    if args.command == "coverage":
        print("\n".join(coverage(ROOT)) or "no findings")
        return 0
    problems = check(ROOT)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"flowdoc: {len(flows(ROOT))} flows, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
