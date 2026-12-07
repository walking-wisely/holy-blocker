import tempfile
import tomllib
import unittest
from pathlib import Path

from tools.plan import flowdoc

PHASE = """---
covers:
  - src/thing.py
---

# Start

## Write snapshot

- Comes after: start

### Overwrites a good snapshot

- Class: crashes-midway
- Fails: closed
- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided
"""

HOPS = """# Hops

## Daemon to proxy
"""


def security_finding(**overrides):
    fields = {
        "Step": "Write snapshot",
        "Stride": "tampering",
        "Attacker": "another program",
        "Handling": "not handled",
        "Evidence": "untested",
        "Detection": "none",
        "Verdict": "undecided",
    }
    fields.update(overrides)
    body = "\n".join(f"- {key}: {value}" for key, value in fields.items() if value is not None)
    return f"# Security\n\n## Findings\n\n### Snapshot is writable\n\n{body}\n"


class FlowCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flow = self.root / "docs" / "flows" / "web" / "macos"
        self.write("src/thing.py", "")
        self.write("docs/flows/web/README.md", "# Web\n\n## Invariants\n\n## Attackers\n")
        self.write("docs/flows/web/macos/README.md", "# Web on macOS\n")
        self.write("docs/flows/web/macos/01-start.md", PHASE)
        self.write("docs/flows/web/macos/hops.md", HOPS)
        self.write("docs/flows/web/macos/states.md", "# States\n")
        self.write("docs/flows/web/macos/data.md", "# Data\n")
        self.write("docs/flows/web/macos/assumptions.md", "# Assumptions\n")
        self.write("docs/flows/web/macos/security.md", security_finding())

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def fill(self):
        flowdoc.scaffold(self.flow)
        for grid in sorted((self.flow / "grid").glob("*.toml")):
            text = grid.read_text(encoding="utf-8")
            grid.write_text(
                text.replace('= ""', '= "n/a: nothing is written here"'), encoding="utf-8"
            )

    def set_cell(self, grid, key, value):
        path = self.flow / "grid" / grid
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{key} ="))
        lines[index] = f"{key} = {value}"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def problems(self):
        return flowdoc.check(self.root)

    def assert_problem(self, *needles):
        problems = self.problems()
        self.assertTrue(
            any(all(needle in problem for needle in needles) for problem in problems),
            f"no problem mentions {needles}: {problems}",
        )


class ScaffoldTest(FlowCase):
    def test_makes_a_row_per_step_and_hop(self):
        flowdoc.scaffold(self.flow)
        failure = tomllib.loads((self.flow / "grid/01-start.failure.toml").read_text())
        self.assertEqual(list(failure), ["Write snapshot"])
        self.assertEqual(set(failure["Write snapshot"]), set(flowdoc.FAILURE_CLASSES))
        security = tomllib.loads((self.flow / "grid/01-start.security.toml").read_text())
        self.assertEqual(set(security["Write snapshot"]), set(flowdoc.STRIDE))
        hops = tomllib.loads((self.flow / "grid/hops.security.toml").read_text())
        self.assertEqual(list(hops), ["Daemon to proxy"])

    def test_keeps_filled_cells_and_adds_new_steps(self):
        self.fill()
        self.write("docs/flows/web/macos/01-start.md", PHASE + "\n## Set proxy\n")
        flowdoc.scaffold(self.flow)
        failure = tomllib.loads((self.flow / "grid/01-start.failure.toml").read_text())
        self.assertEqual(failure["Write snapshot"]["fails"], "n/a: nothing is written here")
        self.assertEqual(failure["Set proxy"]["fails"], "")

    def test_ignores_headings_inside_code_fences(self):
        self.write("docs/flows/web/macos/01-start.md", PHASE + "\n```\n## Not a step\n```\n")
        flowdoc.scaffold(self.flow)
        failure = tomllib.loads((self.flow / "grid/01-start.failure.toml").read_text())
        self.assertEqual(list(failure), ["Write snapshot"])


class CheckGridTest(FlowCase):
    def test_a_filled_flow_passes(self):
        self.fill()
        self.assertEqual(self.problems(), [])

    def test_a_tree_with_no_flows_passes(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(flowdoc.check(Path(empty)), [])

    def test_missing_grid(self):
        self.assert_problem("01-start.failure.toml", "missing")

    def test_empty_cell(self):
        self.fill()
        self.set_cell("01-start.failure.toml", "fails", '""')
        self.assert_problem("Write snapshot", "fails", "empty")

    def test_bare_not_applicable(self):
        self.fill()
        self.set_cell("01-start.failure.toml", "fails", '"n/a"')
        self.assert_problem("Write snapshot", "fails")

    def test_cell_may_name_findings(self):
        self.fill()
        self.set_cell(
            "01-start.failure.toml",
            "crashes-midway",
            '["Overwrites a good snapshot", "Snapshot is writable"]',
        )
        self.assertEqual(self.problems(), [])

    def test_cell_naming_no_such_finding(self):
        self.fill()
        self.set_cell("01-start.failure.toml", "fails", '"Made up"')
        self.assert_problem("Made up")

    def test_step_added_after_the_grid(self):
        self.fill()
        self.write("docs/flows/web/macos/01-start.md", PHASE + "\n## Set proxy\n")
        self.assert_problem("Set proxy", "missing")

    def test_row_for_a_step_that_does_not_exist(self):
        self.fill()
        self.write(
            "docs/flows/web/macos/01-start.md",
            PHASE.replace("## Write snapshot", "## Renamed"),
        )
        self.assert_problem("Write snapshot", "no such")

    def test_missing_column(self):
        self.fill()
        path = self.flow / "grid/01-start.security.toml"
        kept = [line for line in path.read_text().splitlines() if not line.startswith("spoofing")]
        path.write_text("\n".join(kept) + "\n")
        self.assert_problem("spoofing", "missing")

    def test_unparseable_grid(self):
        self.fill()
        (self.flow / "grid/01-start.failure.toml").write_text("not toml [")
        self.assert_problem("01-start.failure.toml")


class CheckPagesTest(FlowCase):
    def test_missing_page(self):
        self.fill()
        (self.flow / "data.md").unlink()
        self.assert_problem("data.md")

    def test_invariants_may_come_from_the_parent(self):
        self.fill()
        self.write("docs/flows/web/README.md", "# Web\n")
        self.assert_problem("Invariants")

    def test_covers_path_must_exist(self):
        self.fill()
        (self.root / "src/thing.py").unlink()
        self.assert_problem("src/thing.py")

    def test_phase_must_declare_covers(self):
        self.fill()
        self.write("docs/flows/web/macos/01-start.md", PHASE.split("---\n", 2)[2])
        self.assert_problem("01-start.md", "covers")


class CheckFindingTest(FlowCase):
    def edit_phase(self, old, new):
        self.fill()
        self.write("docs/flows/web/macos/01-start.md", PHASE.replace(old, new))

    def test_missing_field(self):
        self.edit_phase("- Detection: none\n", "")
        self.assert_problem("Overwrites a good snapshot", "Detection")

    def test_unknown_value(self):
        self.edit_phase("Handling: not handled", "Handling: mostly")
        self.assert_problem("Handling", "mostly")

    def test_unhandled_needs_a_verdict(self):
        self.edit_phase("- Verdict: undecided\n", "")
        self.assert_problem("Verdict")

    def test_handled_needs_no_verdict(self):
        self.edit_phase(
            "Handling: not handled\n- Evidence: code-read\n- Detection: none\n- Verdict: undecided",
            "Handling: handled\n- Evidence: code-read\n- Detection: none",
        )
        self.assertEqual(self.problems(), [])

    def test_accept_needs_a_reason(self):
        self.edit_phase("Verdict: undecided", "Verdict: accept")
        self.assert_problem("Reason")

    def test_security_finding_must_name_a_real_step(self):
        self.fill()
        self.write("docs/flows/web/macos/security.md", security_finding(Step="Nowhere"))
        self.assert_problem("Nowhere")

    def test_duplicate_finding_names(self):
        self.fill()
        self.write(
            "docs/flows/web/macos/security.md",
            security_finding().replace("Snapshot is writable", "Overwrites a good snapshot"),
        )
        self.assert_problem("Overwrites a good snapshot", "twice")


class PrivacyFindingTest(FlowCase):
    def test_reaches_the_queue_and_needs_its_fields(self):
        self.fill()
        self.write(
            "docs/flows/web/macos/data.md",
            "# Data\n\n## Findings\n\n### Names reach a log\n\n"
            "- Step: Write snapshot\n- Handling: not handled\n- Evidence: code-read\n"
            "- Verdict: undecided\n",
        )
        self.assert_problem("Names reach a log", "Detection")
        self.assertIn("docs/flows/web/macos/data.md: Names reach a log", flowdoc.queue(self.root))


class CheckAssumptionTest(FlowCase):
    def assumption(self, body):
        self.fill()
        self.write(
            "docs/flows/web/macos/assumptions.md",
            f"# Assumptions\n\n## Assumptions\n\n### Tool keeps its format\n\n{body}",
        )

    def test_verified_needs_an_environment(self):
        self.assumption("- Status: verified\n- Basis: ran it\n- Breaks: scanned\n")
        self.assert_problem("Environment")

    def test_unverified_needs_none(self):
        self.assumption("- Status: unverified\n- Basis: docs\n- Breaks: scanned\n")
        self.assertEqual(self.problems(), [])


class QueueTest(FlowCase):
    def test_lists_only_undecided(self):
        self.write(
            "docs/flows/web/macos/security.md", security_finding(Verdict="fix")
        )
        self.assertEqual(
            flowdoc.queue(self.root),
            ["docs/flows/web/macos/01-start.md: Overwrites a good snapshot"],
        )


if __name__ == "__main__":
    unittest.main()
