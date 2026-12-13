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


DATA = "# Data\n\n| Data | Stored |\n|---|---|\n| settings | disk |\n"

ASSUMPTIONS = """# Assumptions

## Assumptions

### Tool keeps its format

- Status: unverified
- Basis: documentation
- Breaks: scanned
"""

HOP_FINDING = """
### Nobody guarantees the listener

- Handling: not handled
- Evidence: code-read
- Detection: none
- Verdict: undecided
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
        self.write("docs/flows/web/macos/data.md", DATA)
        self.write("docs/flows/web/macos/assumptions.md", ASSUMPTIONS)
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
        self.set_cell(
            "01-start.failure.toml", "crashes-midway", '"Overwrites a good snapshot"'
        )
        self.set_cell("01-start.security.toml", "tampering", '"Snapshot is writable"')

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

    def test_cell_may_name_several_findings(self):
        self.fill()
        self.set_cell(
            "01-start.failure.toml",
            "fails",
            '["Overwrites a good snapshot", "Snapshot is writable"]',
        )
        self.assertEqual(self.problems(), [])

    def test_cell_naming_a_finding_of_another_row(self):
        self.fill()
        self.set_cell("hops.security.toml", "spoofing", '"Snapshot is writable"')
        self.assert_problem("Daemon to proxy", "Snapshot is writable", "another")

    def test_finding_no_cell_names(self):
        self.fill()
        self.set_cell("01-start.security.toml", "tampering", '"n/a: nothing to change here"')
        self.assert_problem("Snapshot is writable", "no cell")

    def test_reason_that_admits_not_looking(self):
        self.fill()
        self.set_cell("01-start.failure.toml", "fails", '"n/a: not looked at yet"')
        self.assert_problem("fails", "reason")

    def test_embargoed_cell(self):
        self.fill()
        self.set_cell("01-start.security.toml", "spoofing", '"embargoed: advisory draft one"')
        self.assertEqual(self.problems(), [])

    def test_unknown_column(self):
        self.fill()
        path = self.flow / "grid/01-start.failure.toml"
        path.write_text(path.read_text() + 'slow_or_hangs = "x"\n')
        self.assert_problem("slow_or_hangs", "unknown")

    def test_orphan_grid(self):
        self.fill()
        self.write("docs/flows/web/macos/grid/09-old.failure.toml", "")
        self.assert_problem("09-old.failure.toml", "no phase")

    def test_row_that_is_not_a_table(self):
        self.fill()
        self.write("docs/flows/web/macos/grid/01-start.failure.toml", '"Write snapshot" = 1\n')
        self.assert_problem("Write snapshot", "table")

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


class ScaffoldRefusesTest(FlowCase):
    def snapshot(self):
        return {p.name: p.read_text() for p in (self.flow / "grid").glob("*.toml")}

    def assert_refused(self):
        before = self.snapshot()
        with self.assertRaises(flowdoc.ScaffoldError):
            flowdoc.scaffold(self.flow)
        self.assertEqual(self.snapshot(), before)

    def test_renamed_step(self):
        self.fill()
        self.write(
            "docs/flows/web/macos/01-start.md",
            PHASE.replace("## Write snapshot", "## Renamed"),
        )
        self.assert_refused()

    def test_mistyped_column(self):
        self.fill()
        path = self.flow / "grid/01-start.failure.toml"
        path.write_text(path.read_text().replace("slow-or-hangs", "slow_or_hangs"))
        self.assert_refused()

    def test_renamed_phase_file(self):
        self.fill()
        (self.flow / "01-start.md").rename(self.flow / "02-start.md")
        self.assert_refused()

    def test_duplicate_step_name(self):
        self.write("docs/flows/web/macos/02-again.md", PHASE.split("### ")[0])
        with self.assertRaises(flowdoc.ScaffoldError):
            flowdoc.scaffold(self.flow)

    def test_broken_grid(self):
        self.fill()
        self.write("docs/flows/web/macos/grid/01-start.failure.toml", "not toml [")
        self.assert_refused()


class NothingSkippedTest(FlowCase):
    def append(self, page, text):
        path = self.flow / page
        path.write_text(path.read_text() + text)

    def test_hop_finding_is_read_and_queued(self):
        self.fill()
        self.append("hops.md", HOP_FINDING)
        self.assertEqual(self.problems(), [])
        self.assertIn(
            "docs/flows/web/macos/hops.md: Nobody guarantees the listener",
            flowdoc.queue(self.root),
        )

    def test_finding_in_states(self):
        self.fill()
        self.append("states.md", "\n### Lost finding\n")
        self.assert_problem("states.md", "Lost finding")

    def test_finding_outside_the_findings_section(self):
        self.fill()
        self.append("security.md", "\n## Breaker routes\n\n### Lost route\n")
        self.assert_problem("Lost route")

    def test_deeper_heading(self):
        self.fill()
        self.append("01-start.md", "\n#### Too deep\n")
        self.assert_problem("Too deep")

    def test_repeated_field(self):
        self.fill()
        self.append("01-start.md", "- Handling: handled\n")
        self.assert_problem("Handling", "twice")

    def test_phase_without_steps(self):
        self.fill()
        self.write("docs/flows/web/macos/02-stop.md", "---\ncovers:\n  - src/thing.py\n---\n")
        self.assert_problem("02-stop.md", "no steps")

    def test_flow_without_hops(self):
        self.fill()
        self.write("docs/flows/web/macos/hops.md", "# Hops\n")
        self.assert_problem("hops.md", "no hops")

    def test_flow_without_assumptions(self):
        self.fill()
        self.write("docs/flows/web/macos/assumptions.md", "# Assumptions\n")
        self.assert_problem("assumptions.md", "no assumptions")

    def test_data_without_a_table(self):
        self.fill()
        self.write("docs/flows/web/macos/data.md", "# Data\n")
        self.assert_problem("data.md", "table")

    def test_misnamed_phase_file(self):
        self.fill()
        self.write("docs/flows/web/macos/3-teardown.md", "## Forgotten\n")
        self.assert_problem("3-teardown.md")

    def test_folder_with_only_misnamed_phases(self):
        self.write("docs/flows/web/android/start.md", "## Forgotten\n")
        self.assert_problem("android", "start.md")

    def test_unclosed_fence(self):
        self.fill()
        self.append("01-start.md", "\n```\n## Hidden step\n")
        self.assert_problem("01-start.md", "fence")

    def test_chains_are_allowed(self):
        self.fill()
        self.append("assumptions.md", "\n## Chains\n\n- scanned <- routed\n")
        self.assertEqual(self.problems(), [])


class SharedPageTest(FlowCase):
    def test_needs_only_its_readme(self):
        self.fill()
        self.write(
            "docs/flows/shared/list/README.md",
            "# List\n\n## Guarantees\n\n## Requires from callers\n",
        )
        self.assertEqual(self.problems(), [])

    def test_readme_must_say_what_it_requires(self):
        self.fill()
        self.write("docs/flows/shared/list/README.md", "# List\n\n## Guarantees\n")
        self.assert_problem("shared", "Requires from callers")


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
            "Handling: handled\n- Evidence: code-read\n- Detection: none\n- Test: none",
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
    def test_a_broken_assumption_needs_a_verdict_and_is_queued(self):
        self.assumption(
            "- Status: does not hold\n- Basis: ran it\n- Breaks: scanned\n- Environment: mac-26\n"
        )
        self.assert_problem("Verdict")
        self.assumption(
            "- Status: does not hold\n- Basis: ran it\n- Breaks: scanned\n"
            "- Environment: mac-26\n- Verdict: undecided\n"
        )
        self.assertIn(
            "docs/flows/web/macos/assumptions.md: Tool keeps its format",
            flowdoc.queue(self.root),
        )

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


class TestReferenceTest(FlowCase):
    def handled(self, test):
        line = f"- Test: {test}\n" if test else ""
        page = self.flow / "01-start.md"
        page.write_text(page.read_text().replace("not handled\n", f"handled\n{line}"))
        return [p for p in flowdoc.check(self.root) if "Test" in p]

    def test_handled_needs_a_test_line(self):
        self.assertIn("no Test", self.handled(None)[0])

    def test_none_is_an_answer(self):
        self.assertEqual(self.handled("none"), [])

    def test_name_must_be_in_the_file(self):
        (self.root / "src/thing.py").write_text("def test_other(): pass\n")
        self.assertIn("is not defined", self.handled("src/thing.py::test_snapshot")[0])

    def test_a_mention_is_not_a_test(self):
        (self.root / "src/thing.py").write_text("# test_snapshot\n")
        self.assertIn("is not defined", self.handled("src/thing.py::test_snapshot")[0])

    def test_file_must_be_in_the_repository(self):
        self.assertIn("this repository", self.handled("/etc/hosts::localhost")[0])

    def test_binary_file_is_reported_not_raised(self):
        (self.root / "src/thing.py").write_bytes(b"\x89PNG\xff")
        self.assertIn("is not defined", self.handled("src/thing.py::x")[0])

    def test_existing_test_passes(self):
        (self.root / "src/thing.py").write_text("def test_snapshot(): pass\n")
        self.assertEqual(self.handled("src/thing.py::test_snapshot"), [])


class PendingPageTest(FlowCase):
    def pend(self, page):
        readme = self.flow / "README.md"
        readme.write_text(readme.read_text() + f"\n## Not analysed yet\n\n- `{page}`\n")
        return flowdoc.check(self.root)

    def test_listed_page_may_have_empty_cells(self):
        flowdoc.scaffold(self.flow)
        before = [p for p in flowdoc.check(self.root) if "01-start" in p and p.endswith("empty")]
        after = [p for p in self.pend("01-start.md") if "01-start" in p and p.endswith("empty")]
        self.assertTrue(before)
        self.assertEqual(after, [])

    def test_page_owing_nothing_must_be_unlisted(self):
        self.fill()
        self.assertTrue(any("owes no cell" in p for p in self.pend("01-start.md")))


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
