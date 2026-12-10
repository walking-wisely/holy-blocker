# Engineering harness — plan

The repository's own tooling. This plan covers the ledger that makes "what is done,
and what is next" a machine-checkable fact instead of a hand-edited table, the rule
that ties the step loop to it, and the cleanup that follows from both.

The step ledger itself is `tools/plan/ledger.py`; the step loop that reads it is
`.claude/skills/step-loop/SKILL.md`. Step 1 extended the ledger's coverage from the
four packages that had a manifest to every component with a `plan.md`. Steps 2–4 are
the follow-ups it made visible: enforcement, the CLAUDE.md status migration, and the
CLAUDE.md/AGENTS.md divergence.

This harness executes plans; it does not invent them. New plans and features are
conceived by the `plan-inception` skill (`.claude/skills/plan-inception/SKILL.md`),
which audits a plan's claims against the doctrine index and writes back decisions as
ADRs before drafting `plan.md`.

## Assumption audit

Run before implementation, per the repository's assumption-audit rule.

| Claim                                                                                                                                            | Falsifier                                                                                                                                                 | Observed                                                                                                                                                                          | Verdict                                                                                                                                                                                                  |
| ------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The four existing manifests were built on a shared "module N" heading convention that the remaining plans also follow                            | `for p in docs/components/*/plan.md; do grep -ci 'module [0-9]' "$p"; done`                                                                               | all 17 remaining plans report **0** matches; the four manifest-backed plans carry module headings, the rest do not                                                                | **FALSE** — the remaining plans expose steps as `## Implementation order` numbered lists with `**Done.**` / `~~struck~~` markers, not module headings. Extraction must key off each plan's own structure |
| Every component that has a `plan.md` can carry a step marker comment without a heading rewrite                                                   | `grep -c '^## \|^### ' docs/components/*/plan.md`                                                                                                         | every remaining plan has at least 3 `##` sections, including an `## Implementation order` list (android-service excepted: a superseded 51-line stub with no implementation order) | **HOLDS**, except `android-service`, which is handled as a single explicit supersession step                                                                                                             |
| `tools.plan.ledger.validate` accepts a generated manifest iff every step has exactly one matching marker and ids/status/evidence are well-formed | `python -m tools.plan.ledger validate docs/components/domain-blocklist docs/components/text-policy docs/components/net-shield docs/components/mac-daemon` | exit 0, no problems                                                                                                                                                               | **HOLDS**                                                                                                                                                                                                |
| A `done` status can be anchored to `master`                                                                                                      | `git cat-file -e master:packages/image-sandbox` and per-path `git log master -- <path>`                                                                   | paths resolve on `master`; per-path log is available                                                                                                                              | **HOLDS** — `done` means "implementation exists on master"; work living only on a branch is `pending` with the branch named in `evidence`                                                                |
| `gh` is authenticated, so the loop's gate 6 can open a PR                                                                                        | `gh auth status`                                                                                                                                          | logged in to github.com as `ip43-dutov-ivan`, `repo` scope present — but that account has **READ** on `walking-wisely/holy-blocker`, so it cannot create a PR                     | **FALSE for this machine's `gh` account** — push works over SSH as `walking-wisely`; PR creation is blocked until `gh` is re-authed as `walking-wisely`. Not a code problem and not fixable in-repo      |

Two false claims, neither changing the module's purpose. The heading claim changed the
extraction convention; the auth claim is environmental and is recorded so a future
session does not read the loop's gate 6 as broken.

## Step 1 — ledger coverage **Done.**

<!-- step: engineering.ledger-coverage -->

Give every component with a `plan.md` a `steps.toml` and one step marker comment
per step in the plan, so `ledger next` answers for the whole repository and
not four packages. Seven components exist in some form and carry done steps
(`desktop`, `image-sandbox`, `machine-learning`, `mitm-proxy`, `mobile`,
`win-daemon`, and `win-network`, whose scaffold and first modules are on `master`
even though two of its steps are still stubs); five are planned but not created
(`backend`, `classifier-head`, `frontend`, `video-watchdog`, `voice-gate`);
`android-service` is a superseded stub whose single step records that it was
replaced by `apps/mobile`.

A manifest is thin. Status derivation and evidence anchoring are per the ledger's
own contract: `done` means the implementation exists on `master`, `evidence` is one
line naming where it landed, and live observation belongs to
[`../engineering/coverage.md`](../engineering/coverage.md), never here.

A repo-wide test (`tools/plan/tests/test_manifests.py`) discovers every
`docs/components/*/plan.md` and fails if a component has no manifest or if any
manifest does not validate against its plan, so future plans cannot silently opt out.

## Step 2 — loop enforcement **Done.**

<!-- step: engineering.loop-enforcement -->

The loop exists and is voluntary. Nothing makes a session enter it, and nothing
checks that a PR came through its gates. This step makes entry the default and makes
the two gates that leave evidence (`assumption-audit` before, `adversarial-review`
after) machine-checkable, so "the loop ran" is a fact in the PR rather than a memory
in a transcript.

Deliverables, in order. Each is a repo-local change.

### 2.1 A trigger rule

**Landed** as `CLAUDE.md` "Routing — which loop applies", ahead of the rest of step 2. It is a convention until 2.2–2.4 add the check.

Add a short, tree-shaped rule to the working-rhythm section of `CLAUDE.md`, and one
sentence to `.claude/skills/step-loop/SKILL.md` pointing at it:

> If the work matches a step marker comment in a `docs/components/**/steps.toml`,
> do not implement it directly — run `step-loop`. If no step matches but the change
> moves a `docs/engineering/coverage.md` row, add the step first, then run the loop.
> Everything else is loop-lite or exempt.

State the mandatory tiers verbatim, so a session classifies without arguing:

| Tier          | What                                                                                                                                     | Gates                                             | Merge                                            |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- | ------------------------------------------------ |
| Full loop     | any manifest step; any file a coverage.md row cites; security triggers (preload/IPC, TLS/CA, TUN, named pipes, capture/OCR, permissions) | all 5                                             | auto only if `acceptance = "code"`               |
| Loop, PR-only | `acceptance = "observation"`                                                                                                             | all 5                                             | stop at PR; a human confirms against coverage.md |
| Loop-lite     | docs-only, dependency bumps, mechanical refactor, frontend rendering                                                                     | marker + coverage check + the package's own check | normal                                           |
| Exempt        | typo fixes; throwaway spikes that never leave the worktree                                                                               | none                                              | none                                             |

### 2.2 `tools/plan/loop.py check`

A pure function plus CLI over the PR body. Signature is a design choice, not a
constraint; the contract is what must hold:

- Input: the PR body text, the changed-file list, and the repo root.
- If no changed file belongs to a manifest, exit 0 — the rule is not applicable.
  "Belongs to a manifest" needs a mapping the ledger does not have today: add an
  optional `paths = ["packages/domain-blocklist"]` field to the manifest schema in
  `tools/plan/ledger.py` and populate it for all 18 manifests in the same step. This
  is mechanical and is what lets the check answer "does this PR touch governed code?"
  without guessing from directory names.
- Otherwise, fail (exit 1) unless the body: (a) names at least one step id present
  in some manifest, and (b) contains a top-level `## Assumption audit` section and a
  top-level `## Adversarial review` section. Each section may be a one-line
  "N/A — <reason>", but the heading must be present. A missing heading is the
  failure mode this prevents.
- Unit tests first, in `tools/plan/tests/test_loop.py`: no manifest touched → passes;
  manifest touched and body empty → fails on both counts; body names an unknown step
  id → fails; body has the id but one heading missing → fails; body complete → passes.

### 2.3 `tools/plan/loop.py open [step-id]`

Render a PR body from a manifest entry — id, title, acceptance, verify, an empty
audit table, an empty review section — to stdout. This is the mechanism that puts
the artifacts in the PR instead of a transcript; it is what `gh pr create --body-file`
should be fed. Optional in the sense that `check` does not depend on it, but without
it the rule is a tax rather than a convenience.

Built notes: `paths` is a top-level key in each `steps.toml` (empty or absent for components with
no code yet; `tools/plan` and `.claude/skills` belong to the engineering manifest). `check` also
rejects an empty audit or review section, ignores headings inside code fences or HTML comments, and
fails closed on an unreadable body or an undeterminable changed-file list. `open` renders the two
sections as comments, so an unfilled template fails the check. Dependabot PRs are skipped in CI.

### 2.4 CI

Extend the `plan-ledger` job. On `pull_request` events, write
`${{ github.event.pull_request.body }}` to a file, compute the changed files from the
event's base/head SHAs, and run the check. Add the manifest-bearing code roots to the
`plan` path filter (they now come from each manifest's `paths`), or the check never
runs for a code-only PR.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

## Step 3 — CLAUDE.md status is derived

<!-- step: engineering.claude-status-derived -->

`CLAUDE.md`'s "## Current State" table is a second, hand-edited source of truth for
package status, stale by construction. Step 1 made every component's status derivable
from `ledger next` / `render`; this step removes the table.

The rows carry measured narrative that is **not** status and must not be deleted
blindly: at least `"Authority Key Identifier"` (mitm-proxy) and the preprocess
off-by-one (image-sandbox) exist in no `docs/components/**/plan.md`. Procedure, per
row:

1. `grep` every distinctive phrase from the row across `docs/components/**/plan.md`
   and the package's `backlog.md`. For each fact with no hit, append it to that
   package's `plan.md` at the relevant module/section, verbatim and with its
   measurement context. Do not paraphrase — these are measured constants.
2. Once the row's facts live in the plan, replace the row with a pointer:
   ``| `apps/desktop` | see `python -m tools.plan.ledger next docs/components/desktop` |``.
3. After all rows, replace the table with a short "Status is derived" note naming
   `ledger next` and `render`, and linking `../engineering/coverage.md`.
4. Update the `## Documentation` rule that mandates hand-editing the status table.
   Keep: a landed step updates its `plan.md` and its `steps.toml`. Remove the
   status-table instruction.

Guard, added in this step: extend `tools/plan/tests/test_manifests.py` (or a sibling)
to assert `CLAUDE.md` no longer contains the hand-edited table header and does name
`tools.plan.ledger`.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.
The loss risk is real: the reviewer must diff each deleted row against the plans it
was migrated into — a deleted measured fact is invisible to a green test.

## Step 4 — one guidance file, not two **Done.**

<!-- step: engineering.agents-md-dedupe -->

`CLAUDE.md` (77 KB) and `AGENTS.md` (7.8 KB) have diverged. `AGENTS.md` is a stale
subset that still says `packages/net-shield` and `packages/image-sandbox` are
"planned but not yet created"; `CLAUDE.md` carries the current state. Agents are
handed one or both depending on the client, so the two answer the same questions
differently — the exact drift this plan exists to remove, one level up.

The `depends_on` on step 3 was dropped: the pointer holds no status table, so nothing in it
waits on the status migration.

Deliverables:

1. Decide the single canonical file. Recommendation: keep `CLAUDE.md` (the one that
   gets maintained) and reduce `AGENTS.md` to a one-screen pointer at it plus the
   build/test commands, so a client that only reads `AGENTS.md` still finds its way.
2. Reconcile the stale rows the pointer removes rather than keeping two copies.
3. Record the decision in `docs/decisions/` if it is not obvious, per the repo's
   decision-doc convention.

Acceptance: `code`. Verify: a test asserting `AGENTS.md` contains no "planned but not
yet created" list that contradicts a manifest, and that it names `CLAUDE.md`.

## Steps 5–8 — bug tracking and mandatory review gates

These four steps close a gap surfaced in conversation, not in code: `steps.toml`
today only models forward-looking feature work (no way to file a bug distinct from
a planned step), and the two review skills that exist (`holy-blocker-security`,
and the not-yet-created `privacy-review`) are opt-in — triggered by keyword or path
match, never guaranteed to run. For a project whose entire surface _is_ trust
boundaries (MITM proxy + local CA, VPN/TUN, tamper guards, OS permission grants,
screen/AX capture), a gate that only fires when a diff happens to match a trigger
phrase will miss exactly the boundary nobody thought to name.

**Execution note.** Steps 6 and 7 have no dependency on each other and can run in
parallel worktrees/subagents. Step 5 is independent of both. Step 8 depends on all
three and must run last — it wires the other three together and cannot itself be
started until they exist. Run `python -m tools.plan.ledger next docs/engineering`
to find the next unblocked step; do not start a step whose `depends_on` has not
landed.

### Step 5 — bug kind and regression links in the ledger schema **Done.**

<!-- step: engineering.bug-kind-ledger -->

`tools/plan/ledger.py`'s `Step` has no way to represent "a bug was found" as
distinct from "a feature is planned." This step adds that, test-first.

Deliverables, in order:

1. **Tests first**, in `tools/plan/tests/test_ledger.py`:
   - a `Step` built with no `kind` argument defaults to `kind == "feature"`.
   - `ledger.validate` accepts a step with `kind = "bug"`.
   - `ledger.validate` rejects `kind = "vulnerability"` (or any value outside
     `{"feature", "bug"}`) with a problem string containing `"invalid kind"`.
   - a step with `regressed_step = "p.a"` where `"p.a"` exists in the same manifest
     passes validation.
   - a step with `regressed_step = "p.ghost"` where no such id exists in the
     manifest fails validation with a problem string containing
     `"unknown regressed_step"`.
   - a step with `kind = "bug"` and no `regressed_step` is valid — a bug found
     during manual or exploratory testing is not always tied to one prior step.
   - `render()`'s output contains a `Kind` column, and a `kind = "bug"` row is
     visually distinguishable from a `kind = "feature"` row in the rendered text
     (e.g. the literal string `"bug"` appears in that row).

2. **Implementation** in `tools/plan/ledger.py`:
   - Add `VALID_KIND = ("feature", "bug")` and `DEFAULT_KIND = "feature"` next to
     the existing `VALID_STATUS` / `VALID_ACCEPTANCE` constants, with the same
     one-line-per-value doc-comment style already used there.
   - Add `kind: str = DEFAULT_KIND` and `regressed_step: str = ""` fields to the
     `Step` dataclass.
   - `load_manifest`: read `raw.get("kind", DEFAULT_KIND)` and
     `raw.get("regressed_step", "")`.
   - `validate`: append a check that `step.kind in VALID_KIND` (same shape as the
     existing status/acceptance checks), and — mirroring the existing "unknown
     dependency" check for `depends_on` — a check that `step.regressed_step`, if
     non-empty, is one of `ids`.
   - `render`: add a `Kind` column to the table header and one cell per row.

3. **`tools/plan/todos.py`**: read the file before editing it — its current output
   shape is not specified here. Add a count or a distinct marker for `kind = "bug"`
   steps in its report, with a matching test, so a fleet-wide scan surfaces open
   bugs alongside pending feature steps rather than mixing them silently.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

#### Assumption audit

| Claim                                                                                                                                                               | Falsifier                                                                     | Observed                                                                   | Verdict                                                                                                           |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `render`'s current table shape (`\| Step \| Status \| Evidence \|`) is asserted only in `test_ledger.py`'s render test and defined only in `ledger.py:170`          | `grep -rn "Step \| Status" tools/plan/`                                       | matches only `test_ledger.py:64` and `ledger.py:170`                       | **HOLDS** — adding the `Kind` column updates exactly those two sites, no other consumer                           |
| Baseline test suite is green on this substrate commit, so later failures are attributable to this change                                                            | `python -m unittest discover -s tools/plan/tests -t .`                        | 85 tests, OK                                                               | **HOLDS** (run with `python3`; this machine has no `python` binary — verify-string discrepancy, non-load-bearing) |
| `ledger.Step(...)` is constructed with at most 4 positional args (id/title/status/evidence) plus keywords, so two trailing defaulted fields are backward compatible | `grep -n "Step(" tools/plan/tests` and `tools/plan/todos.py`                  | all constructions ≤ 4 positional args; `todos.py` uses keywords throughout | **HOLDS**                                                                                                         |
| `todos.Todo(...)` is constructed only in `test_todos.py`'s `_todo` helper with keyword args; appending a defaulted `kind` field breaks nothing                      | `grep -rn "Todo(" tools/plan/tests/*.py`                                      | single construction site, keyword args only                                | **HOLDS**                                                                                                         |
| No existing `kind` or `regressed_step` key in any steps.toml or tool file, so the new optional keys cannot collide with or re-validate existing data                | `grep -rn "regressed_step\|kind" docs/engineering/steps.toml tools/plan/*.py` | only the `engineering.bug-kind-ledger` step id/name match; no data keys    | **HOLDS**                                                                                                         |
| `gh` can open a PR against `walking-wisely/holy-blocker`                                                                                                            | `gh auth status`                                                              | active account `walking-wisely`, `repo` scope                              | **HOLDS** — the plan's earlier FALSE (old READ-only account) is obsolete; the account was re-authed               |

### Step 6 — review triage policy **Done.**

<!-- step: engineering.review-triage-policy -->

Create `docs/engineering/review-triage.md`. This document answers the question
"after a review finds something, what happens?" — today `step-loop` gate 5 only
says "if the review finds a load-bearing gap, go back to gate 1," which leaves
every non-blocking finding and every judgment call unspecified.

Required sections, in this order:

1. **Severity tiers**, mapped onto `adversarial-review`'s existing consequence
   axis ("a guard that fails open silently outranks a crash"), with one concrete
   example from this repo per tier:
   - **Blocking** — the module's stated purpose is not actually true, a trust
     boundary breaks, a guard fails open. Example: a DNS shield that answers a
     blocked domain with the real address under some code path.
   - **Non-blocking** — a real bug, off the current diff's critical path.
     Example: an off-by-one in a log formatter that doesn't affect a decision.
   - **Judgment call** — the right answer depends on risk tolerance or product
     taste, not on what is true. Example: should a permission-check timeout fail
     open or fail closed.
2. **Fix-attempt cap.** Exactly one fix attempt is made per blocking finding after
   it is first reported, re-verified against the review's own reproduction
   command. If it does not clear on that second attempt, stop — do not attempt a
   third time. State this as a hard number, not a guideline: `MAX_FIX_ATTEMPTS = 1`.
3. **Routing table**: blocking → fix within the cap, then re-review; non-blocking
   → filed as a `kind = "bug"` step in the package's `steps.toml` (set
   `regressed_step` when the finding is a regression against an already-`done`
   step), never fixed inline unless it is a same-file, same-test-suite change to
   the current diff; judgment call → never resolved by the loop, always escalated.
4. **Escalation packet format**, verbatim, for the loop to quote rather than
   compose freehand:
   > N findings. M auto-fixed and reverified. K stopped at the fix-attempt cap.
   > J are judgment calls.
   > [K and J are listed below, one line each: what's contested, and why it can't be resolved without your call.]

   The packet never lists the M that were cleanly fixed and reverified.
5. **A living log**, starting as an empty table with columns
   `| date | finding | routed-as | should-have-been | why |`, appended to by every
   step-loop run that escalates something. This is how the auto-fix/escalate
   boundary tightens from observed outcomes instead of staying a fixed guess.

This document decides what surfaces to the product owner and what doesn't — that
is itself a contract-shaped product decision under step-loop's own gate 3.
**Do not treat this step as done on a green diff.** It must go through gate 3
(a one-page "these are the tiers, this is the cap, approve?") before merge.

### Assumption audit (step 6)

| Claim                                                                                                    | Falsifier                                                       | Observed                                                                                                                                                               | Verdict                                                                                                                                                                          |
| -------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `adversarial-review` really has the consequence axis "a guard that fails open silently outranks a crash" | `grep -n "outranks" .claude/skills/adversarial-review/SKILL.md` | line 93: exact wording present                                                                                                                                         | Held                                                                                                                                                                             |
| `step-loop` gate 5's current wording is "if the review finds a load-bearing gap, go back to gate 1"      | `grep -n "load-bearing gap" .claude/skills/step-loop/SKILL.md`  | line 71: exact wording present; premise of step 6's gap is real                                                                                                        | Held                                                                                                                                                                             |
| A DNS-shield-like component with a fails-open code path exists in the repo                               | grep the mobile DNS path we cite                                | `NetworkGuardService.ask()` (`NetworkGuardService.kt:299`) writes an unvalidated upstream answer into the TUN; matches `coverage.md`'s "forged DNS answer" live defect | Held                                                                                                                                                                             |
| A log formatter exists in the repo to anchor the Non-blocking example                                    | read win-daemon's renderer                                      | `Log()` in `native-modules/win-daemon/src/main.cpp:9`, window-rect line at `:42`                                                                                       | Held                                                                                                                                                                             |
| A real permission-check decision exists to anchor the Judgment-call example                              | grep `PermissionGate.swift`                                     | `.protected`/`.weakened` assessment at `:411`; `content-interception.md` records the open decision                                                                     | Held                                                                                                                                                                             |
| The routing table's `kind = "bug"` / `regressed_step` destination is mechanically supported today        | `grep -n "kind\|regressed_step" tools/plan/ledger.py`           | No such fields — schema support is still step 5 (`engineering.bug-kind-ledger`, `pending`)                                                                             | **Defers-to-named-step** — the routing table names the target state; it becomes mechanically enforceable when step 5 lands. The doc is not load-bearing on it for a human reader |
| `python` vs `python3` for this step's verify                                                             | `which python; python3 --version`                               | `python3` 3.14.7; no `python` binary on the machine                                                                                                                    | Held — verify commands run with `python3`                                                                                                                                        |

Acceptance: `product`. The loop stops at the PR; a human closes it.

### Step 7 — privacy-review skill **Done.**

<!-- step: engineering.privacy-review-skill -->

Create `.claude/skills/privacy-review/SKILL.md`, structured like
`.claude/skills/holy-blocker-security/SKILL.md` (read that file first — same
two-mode shape, same routing discipline):

- **Authoring mode** (scope: a diff) and **Audit mode** (scope: a package,
  findings written to `docs/engineering/privacy-backlog.md`, never fixed during
  an audit — same rule as the security skill's audit mode).
- An explicit scope-discipline paragraph up top: this skill is not legal advice
  and does not certify GDPR compliance. It answers one narrower, mechanical
  question — what personal or sensitive data does this diff create, store, or
  transmit, for how long, and does it ever leave the device (cross-checked
  against CLAUDE.md's no-cloud-calls rule).
- A `references/data-classes.md` file (parallel to the security skill's
  `references/review-triggers.md`) enumerating this project's actual sensitive
  data classes and where they already live — e.g. captured screen frames
  (`ScreenCapture`/`FrameSink` in mac-daemon, `ScreenCaptureService` in mobile),
  extracted AX/OCR text, tamper-log entries (`TamperLog.kt`/`TamperLogStore.kt`),
  classifier scores and verdicts, and which domains a device visited (implied by
  blocklist hits). For each: whether it is special-category data under GDPR
  Art. 9 (a sexual-content classification score about a specific person's screen
  is — this product's core function produces exactly that), its current
  retention (cite the file that sets it, or mark "unmeasured" as its own
  finding), and whether any code path transmits it off-device.
- **Step 1 (route)**: if a diff touches none of the enumerated data classes and
  introduces no new one, say so and stop — same discipline as the security
  skill's "nothing matches" rule.
- **Step 2 (apply)**: for each touched data class, check retention is finite and
  stated, check no new transmission path was added, and check any genuinely new
  kind of stored/logged data was added to `references/data-classes.md` as part
  of the same change, not left implicit.

Same reasoning as step 6: this skill defines what "privacy-sensitive" means for
the product, which is a product-owner call, not a model call.

Acceptance: `product`. The loop stops at the PR; a human closes it.

### Assumption audit

Run 2026-09-19 before writing the skill. All claims settle now; none deferred.

| Claim                                                                                                  | Falsifier                                                                                                            | Observed                                                                                                                                                                                                                                                                               | Verdict                                                                                                                  |
| ------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `holy-blocker-security/SKILL.md` has the two-mode shape and a "nothing matches → say so and stop" rule | `rg -n "Authoring mode\|Audit mode\|nothing matches\|say so and stop" .claude/skills/holy-blocker-security/SKILL.md` | Two-mode header, route step "If nothing matches, say so and stop", audit findings to `security-backlog.md`                                                                                                                                                                             | **TRUE** — settles-now                                                                                                   |
| CLAUDE.md carries a no-cloud-calls rule                                                                | `rg -n "no cloud calls\|cloud calls\|no-cloud\|telemetry" CLAUDE.md`                                                 | Line 7: "do not add cloud calls, telemetry, remote content analysis, or external dataset dependencies"                                                                                                                                                                                 | **TRUE** — settles-now                                                                                                   |
| The spec's named data classes exist at findable paths                                                  | `rg -n "FrameSink\|ScreenCaptureService\|TamperLog\|AccessibilityText\|ScanVerdict"`                                 | `ScreenCaptureService.kt`, `TamperLog.kt`/`TamperLogStore.kt`, `AccessibilityText.swift`, `Scanner.swift` all exist. **But `FrameSink` exists only in `apps/mobile/.../FrameSink.kt`**, never in mac-daemon — mac-daemon's frame-holding type is `FrameCache` in `ScreenCapture.swift` | **PARTIAL** — `FrameSink` mis-attributed by the spec; recorded as a finding in `references/data-classes.md`, settles-now |
| OCR text is a concrete copiable class today                                                            | `rg -n "Vision\|VNRecognize\|VNImageRequestHandler"` over daemon/mobile/image-sandbox sources                        | No OCR module anywhere; only the cadence plumbing (`ScanLoop`), `ScanSource.ocr`, `PolicySource.OCR_*`, and doc comments                                                                                                                                                               | OCR is planned-only; the inventory records the empty slot rather than the file, settles-now                              |
| Tamper-log retention is finite and stated                                                              | `rg -n "MAX_ENTRIES\|COALESCE_MILLIS" apps/mobile/.../policy/TamperLog.kt`                                           | `MAX_ENTRIES = 2_000` at ~60 B/entry (< 150 KB), `COALESCE_MILLIS = 10_000`                                                                                                                                                                                                            | **TRUE** — settles-now                                                                                                   |
| No enumerated class transmits off-device                                                               | `rg` for URLSession/NWConnection/OkHttp/URLConnection across mac-daemon, mobile, desktop sources                     | None. Only a loopback probe socket and the mobile VPN's by-design DNS forwarding; desktop speaks to a local pipe. Proxy debug trace logs `method`/`host`/`port` per forwarded request (`forward.rs:36`) — device-local, but itself a shallow visited-domain record                     | **TRUE** on inspection; the debug-level host record is filed as a finding, settles-now                                   |
| Audit target path is fresh                                                                             | `ls docs/engineering/privacy-backlog.md`                                                                             | Does not exist yet                                                                                                                                                                                                                                                                     | n/a — created by the first audit-mode run (this step ships the skill that writes it, not the file itself), settles-now   |

### Step 8 — wire mandatory gates into step-loop **Done.**

<!-- step: engineering.mandatory-review-gates -->

Everything up to here is inert until `step-loop` actually calls it unconditionally.
This step edits `.claude/skills/step-loop/SKILL.md` only; steps 5–7 must exist
first, which is why they are listed as dependencies.

1. In the gate covering adversarial review, add: after `adversarial-review` runs,
   run `holy-blocker-security` in Authoring mode and `privacy-review` in
   Authoring mode, both against the branch's full diff, both from a fresh-context
   subagent — **unconditionally, every time this gate runs**, not gated on
   whether the diff happens to match a trigger phrase in
   `references/review-triggers.md`. Trigger-word matching stays as the _routing_
   mechanism inside each skill (which boundary sections to load), never as the
   decision of whether the skill runs at all.
2. Replace "if the review finds a load-bearing gap, go back to gate 1" with the
   routing table from `docs/engineering/review-triage.md` §3, and quote the
   escalation packet format (§4) verbatim rather than re-describing it.
3. Update the tier table from step 2.1 ("Full loop" row's trigger list) — the
   "security triggers" entry becomes "every full-loop step, unconditionally,"
   since this step removes the opt-in condition.
4. **Test** (structural only — this step edits prose, not logic): add
   `tools/plan/tests/test_step_loop_gates.py` asserting
   `.claude/skills/step-loop/SKILL.md` contains the strings
   `"holy-blocker-security"`, `"privacy-review"`, `"MAX_FIX_ATTEMPTS"`, and
   `"review-triage.md"`; and that `.claude/skills/privacy-review/SKILL.md` and
   `docs/engineering/review-triage.md` both exist on disk (this is what makes
   step 8 mechanically unable to land before 6 and 7 do, independent of the
   ledger's own `depends_on` check).

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.
The policy content itself was already approved in steps 6 and 7's own gate 3 — this
step is pure wiring and needs no separate product verdict.

## Steps 9–11 — owner-light operation

These steps implement [decision-tiers-and-red-teaming.md](../decisions/decision-tiers-and-red-teaming.md),
[feature-demos-and-local-e2e.md](../decisions/feature-demos-and-local-e2e.md) and
[agent-privilege-boundary.md](../decisions/agent-privilege-boundary.md). The decision records and the
`plan-inception` changes landed with the decisions; what remains is wiring and tooling. Steps 9 and 10
touch `step-loop`, so both wait for step 8 to avoid editing the same file in parallel.

### Step 9 — step-loop: feature-level hand-off and the local e2e gate **Done.**

<!-- step: engineering.step-loop-feature-gates -->

Edit `.claude/skills/step-loop/SKILL.md` only.

1. Replace "an `observation` step stops at a PR for a human to merge" with: observation
   steps whose truth a scenario can observe are run by the loop; the loop stops for the owner
   only on a product or architecture escalation, a step unverifiable on the available host, or
   a feature being done, at which point it hands over the single demo command.
2. Add a path-triggered gate before merge that runs the local e2e scenarios covering the
   changed paths and records scenario and commit in the PR body. Until step 10 exists the gate
   reads "if `tools/plan/e2e` exists".
3. **Test** (structural, as in step 8): assert the skill contains `"e2e"`, `"demo"` and
   `"environment not ready"`.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Step 10 — local e2e: contract, runner, surfacing

Specified by [e2e-scenario-contract.md](../decisions/e2e-scenario-contract.md); read its decisions 1–7 and its
"What this does not cover" first. Scenarios themselves are per-feature. The first one is
`mobile.e2e-android-scenario` in `docs/components/mobile/plan.md`, which depends on the contract
and runner below.

Test layers: the manifest parser, exit-code mapping, tree-hash and note logic are unit tests with a
temporary git repository. Nothing here needs an emulator. Only the Android scenario step is observed
on a device.

#### Step 10a — the scenario contract **Done.**

<!-- step: engineering.e2e-contract -->

`tools/plan/e2e/manifest.py`: load and validate `demos/*/scenario.toml` (fields per decision 1),
and a `doclint` check that `covers` is closed under Cargo path dependencies (read from each crate's
`Cargo.toml`, so docs CI needs no toolchain) and names the scenario's own directory and the files its
commands invoke. No runner yet.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

#### Step 10b — the runner

<!-- step: engineering.e2e-runner -->

`tools/plan/e2e`: select scenarios by `covers` against a diff and print the uncovered-path count; run
preflight (exit `2` only for a declared capability, after trying to fix it); run the scenario and decide
the pass from exit `0` plus the blocked and permitted assertion counts; refuse to record on a dirty
covered tree; record the note on the covered-path tree hash with host class and artifact digest;
capture stdout and emit only the final line (decisions 2–4 and 7).

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

#### Step 10c — surfacing and the PR check

<!-- step: engineering.e2e-surfacing -->

`e2e stale` over the notes; `tools.plan.todos` lists stale scenarios; `step-loop` gate 0 and gate 6
call `e2e stale`; `loop check` requires a `<scenario-id> @ <tree-hash>` line whose note exists for the
PR head when a governed path with a covering scenario changed (decisions 3 and 5). Edits
`.claude/skills/step-loop/SKILL.md`, so it waits for no other step that edits that file.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Step 11 — privileged dispatcher for local e2e

<!-- step: engineering.privilege-dispatcher -->

Write the dispatcher, the sudoers drop-in and the verb list per the privilege-boundary
decision. The agent writes the files; the owner installs them. A `holy-blocker-security` review
is required before installation, covering argument smuggling and the copy-and-verify step.

Acceptance: `product`. The owner installs it and confirms the verbs behave; no diff review can
settle that. Verify: `visudo -cf` on the drop-in and the dispatcher's own tests.

The files are in `tools/dev-dispatch/` (`dispatch`, `install.sh`, `holy-blocker.sudoers.in`, `test.sh`). **Done.** The owner installed the dispatcher and confirmed the verbs behave (2026-10-06).

## What this does not cover

- Automatic merge of `observation` steps. The loop never merges those.
- A scheduled runner. Enforcement here is per-PR; nothing runs the loop unprompted.
- Reaping the ~30 pre-existing worktrees whose branches are already merged. The
  reaper exists (`python -m tools.plan.worktrees reap`); running it is an operation,
  not a step, and is deliberately left to a human.
- Migrating narrative for the components whose status row is a single line (the
  planned ones). They have little to move.
- A GDPR compliance audit against a lawyer's checklist. `privacy-review` (step 7)
  is a mechanical data-inventory gate, not a certification.

### Bug — privilege dispatcher follow-ups

<!-- step: engineering.privilege-dispatcher-hardening -->

Open items from the dispatcher review that do not block installing it: `ca-remove` matches the common name as a substring; `daemon-bootout` reports success when the job is still loaded; the signature pin covers the main executable's leaf certificate and not nested code; `revoke` leaves the staged binaries, the launchd job and the dispatcher in place, so there is no uninstall; no test exercises a verb end to end, so a stubbed-tool harness is needed; the home-path argument could be reduced to a file name in the audit log; the copy-path test stubs `chown`, so it does not assert the order of the flag clearing, ownership change and ACL strip, and nothing covers the installer's cleanup trap.

Acceptance: `code`. Verify: `tools/dev-dispatch/test.sh`.

### Bug — placeholder section content **Done.**

<!-- step: engineering.loop-check-placeholder-content -->

`loop check` passes a body whose sections hold only `-`, `.`, a zero-width space or a bare `N/A`, and an unterminated `<!--` or code fence is not stripped. Reproduce with `check()` on a synthetic body; the fix defines a minimum for real content and closes the unterminated cases.

Resolution: a section needs at least three letters or digits once zero-width and other format characters and every `N/A` token are removed, so `-`, `.`, a zero-width space and a bare `N/A` fail while `N/A — <reason>` passes. An unterminated `<!--` or code fence now runs to the end of the body and is stripped, as GitHub renders it.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Bug — step id not tied to the governing manifest

<!-- step: engineering.loop-check-step-id-scope -->

`_names_step` accepts any manifest's step id, so a PR touching `tools/plan/` can name `text-policy.verdict`. `test_step_id_may_belong_to_a_different_manifest` asserts this on purpose, so the fix first decides whether a cross-package step is legitimate.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Bug — ungoverned roots **Done.**

<!-- step: engineering.loop-check-ungoverned-roots -->

A diff touching only `packages/new-crate/` (unclaimed), `.github/workflows/`, or `CLAUDE.md` returns exit 0 from `loop check`. Either claim those roots in a manifest or record the narrowing in `docs/engineering/coverage.md`.

Resolution: the engineering manifest claims `.github`, `CLAUDE.md`, `AGENTS.md`, `deny.toml`, `.gitleaks.toml`, `.pre-commit-config.yaml` and `.husky`, and `loop check` fails any changed file under `packages/`, `apps/`, `native-modules/` or `machine-learning/` that no manifest claims. `loop check` also judges a PR against the union of the base and head manifests, so a PR cannot release a path by editing or deleting the manifest that claims it, and it lists both sides of a rename. A PR that retires a path on purpose still carries the contract for the files under it, because the base claim stays in force. Left unclaimed on purpose: `docs/**` (docs-only is loop-lite) and root files that are neither policy nor code (`README.md`, `LICENSE`, `biome.json`, `.vscode/`), and root build files such as `package.json`, lockfiles and `rust-toolchain.toml`, because dependency bumps are loop-lite. `docs/**` edits that touch `steps.toml` or `plan.md` are still checked by `doclint` and `ledger validate`, not by `loop check`.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Context-budget gate **Done.**

<!-- step: engineering.context-budget-gate -->

Sessions that run a step past roughly 100k tokens degrade at the margin; the gate fires at 300k (see Context threshold), and the remembered rule to hand off
is what drops first. `python -m tools.plan.context` adapts `~/.claude/hooks/context-nudge.sh`: it
sums `input_tokens + cache_creation_input_tokens + cache_read_input_tokens` of the last
main-thread assistant line in a transcript (sidechain and synthetic lines are skipped, and a zero total is no data) and compares it to an absolute 300,000-token threshold, not a
percentage of the window. With no path it finds `$CLAUDE_CODE_SESSION_ID.jsonl` in any directory under
`~/.claude/projects/`; a set id with no matching file is exit 2, and only an unset id falls back
to the newest `.jsonl` for the current directory or the main checkout. Exit 0 is under, 1
is over, 2 is no readable transcript.

`step-loop` gate 2a runs it after the worktree exists and before implementation. Over the
threshold the loop writes a handoff brief (step id, branch, worktree, next action) and stops. A
step with `difficulty = "hard"` skips the gate; the ledger accepts `normal` (default) or `hard`,
and `ledger next` prints a non-default value.

Narrowing: without `CLAUDE_CODE_SESSION_ID` the fallback measures the newest transcript, which may be another session's, and a subagent inherits its parent's id so it measures the parent, which is why the gate runs from the main loop session only. The count is the last assistant message's input side, so a session whose transcript
is not under `~/.claude/projects/` reads as exit 2, and the gate does not stop.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Worktree reaper — landed content and stacked PRs

<!-- step: engineering.reaper-landed-detection -->

The reaper judges "merged" from ancestry and one PR lookup, so branches whose work landed under a new SHA (squash, rebase) and PRs stacked on a parent branch are never reapable, and a worktree whose directory is gone crashes `report`. The fix answers each question from git facts: a branch is `landed` when `git merge-tree --write-tree` of it into the base yields the base's tree, a merged PR counts when every stacked hop ends at the base, and unreapable rows report the merge's conflicts or residual files. Branches are still never deleted.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Loop route and empty-diff guard

<!-- step: engineering.loop-route -->

The router in `CLAUDE.md` asks the agent to classify a request by feel, but `loop check` enforces by manifest `paths`, so a change under a governed path can be filed as loop-lite and fail CI. `loop route <paths>` (or `--base`/`--head` for a diff) prints the governing manifests, their pending step ids and a verdict (`step-required`, `claim-required`, `no-governing-manifest`, `nothing-to-route`), and the router runs it before choosing a tier. `loop check --base` also fails when the diff is empty, because it would otherwise pass vacuously before the first commit.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### MVP milestone label

<!-- step: engineering.mvp-milestone -->

Decision: [mvp-scope.md](../decisions/mvp-scope.md). `milestone = "mvp"` is an optional, closed-set step key. `order_steps` sorts ready milestone steps ahead of grouped and ungrouped ones, `validate` rejects an unknown value and a milestone step that waits on an unfinished non-milestone step, `todos` tags and filters, and `loop check` prints an advisory note for an off-milestone feature step.

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

## Steps 12–14 — per-step ledger files

Decision: [per-step-ledger-files.md](../decisions/per-step-ledger-files.md).

### Assumption audit

| Claim                                                           | Falsifier                                                                                                        | Observed                                                                       | Verdict                                                                   |
| --------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------- |
| Every step PR conflicts in `steps.toml`                         | two branches in a scratch repo each flip a different `pending` step in `mac-daemon/steps.toml`, then `git merge` | merged cleanly                                                                 | **FALSE** — the conflict is appends and same-step edits, not status flips |
| Two branches appending a step to the same `steps.toml` conflict | same scratch repo, each branch appends a `[[step]]`                                                              | `CONFLICT (content)`                                                           | **HOLDS**                                                                 |
| `steps.toml` is the hot file                                    | `git log master --since=2026-09-01 --no-merges --name-only` counted per path                                     | `docs/engineering/steps.toml` 13, `docs/engineering/plan.md` 13, `CLAUDE.md` 9 | **HOLDS**, and `plan.md` is as hot as the manifest                        |
| Nothing but the ledger reads `steps.toml`                       | `grep -rn steps.toml tools .github .claude`                                                                      | `ledger.py`, `todos.py`, `loop.py`, `ci-plan.yml`, four test files, two skills | **FALSE** — three readers each parse it themselves; all move together     |

### Per-step files

<!-- step: engineering.per-step-ledger -->

Move every `steps.toml` to `steps/<step-id>.toml` plus a `package.toml` holding `paths`.
`ledger.py` owns the one loader; `todos.py` and `loop.py` call it instead of parsing TOML
themselves. Steps are ordered by marker position in `plan.md`. `validate` fails when a file
stem differs from its `id`, when a legacy `steps.toml` sits beside the new layout, or when a
step file has unknown keys. A transitional reader keeps legacy manifests visible to `todos`
across other worktrees and to `loop check --base`, and `ledger migrate <dir>` converts a legacy
manifest, keeping its header comment in `package.toml`. Every existing manifest is migrated in the
same PR, and `ci-plan.yml` path filters, `CLAUDE.md`, the two skills and the component docs
name the new layout.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t . && python -m tools.plan.ledger validate docs/components/*/ docs/engineering`.

### Computed order and derived status

[ledger-order-and-derived-status.md](../decisions/ledger-order-and-derived-status.md) supersedes
the order and status decisions of [per-step-ledger-files.md](../decisions/per-step-ledger-files.md)
and replaces the old `engineering.derived-state-guard` step, whose guard test is folded into
`engineering.ledger-derived-status`. After it, a step PR adds files and writes no shared state,
and `ledger next` order and every status are functions of the edges, labels and git history.

| Claim                                                                | Falsifier                                                                                  | Observed                                       | Verdict                                                                                                  |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | ---------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| A step already declares prerequisites with cycle and dangling checks | `grep -n depends_on tools/plan/ledger.py`                                                  | `STEP_KEYS`, `_dependency_problems`, `_cycles` | **HOLDS**                                                                                                |
| Squash merges keep every commit body                                 | `gh api repos/{owner}/{repo} --jq .squash_merge_commit_message`                            | `COMMIT_MESSAGES`                              | **HOLDS**                                                                                                |
| A step line is the final trailer of a squash commit                  | `git log master -1 --format=%b`                                                            | `Co-authored-by:` lines follow the body        | **FALSE** — match a `Step:` line anywhere in the message                                                 |
| Three steps on master are `at-pr` with merged PRs                    | `grep -l 'status = "at-pr"' docs/engineering/steps/*.toml` and `gh pr list --state merged` | four steps, PRs #103–#106, all merged          | **FALSE** — four, not three                                                                              |
| Every CI job that would derive status has history                    | `grep -n fetch-depth .github/workflows/ci-plan.yml`                                        | only some jobs set `fetch-depth: 0`            | **FALSE** — the reader must fail on a shallow repository, and any job that derives status sets the depth |
| Repo auto-merge is enabled                                           | `gh api repos/{owner}/{repo} --jq .allow_auto_merge`                                       | `false`                                        | **FALSE** — a repository setting; left to the owner and not a dependency of any step here                |

Decision tiers: the order and status choices are architecture, owner-decided, red-team tier 1
(one lens, bypass). `group`, the `landed` key and the `steps/<id>.md` layout are implementation.

<!-- step: engineering.ledger-graph-order -->

~~`ledger next` and `ledger render` order steps topologically over `depends_on`, taking the smallest `(group, id)` among steps that are ready together, ungrouped last. Add the optional `group` key to the step schema. Markers stop being required by `validate` and stop affecting order; a marker that names no step still fails. Before the marker order is dropped, record `ledger next` for every package, and where the computed answer differs, add the `depends_on` edge that restores it, so no plan's next step changes silently. `group` must match `[a-z0-9-]+` and sorts after nothing ungrouped; a `depends_on` edge to another component's step is a validation error.~~ **Done.**

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t . && python -m tools.plan.ledger validate docs/components/*/ docs/engineering`.

<!-- step: engineering.step-prose-files -->

A step's specification lives in `steps/<step-id>.md` beside its `.toml`. `validate` accepts a
step that has a marker in `plan.md` or a body file, and flags a stray `.md` with no step. The
`plan-inception` and `step-loop` skills and `CLAUDE.md` tell a new plan to write step files and
keep `plan.md` to the overview, rationale and audit tables. Existing plans are not rewritten.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t . && python -m tools.plan.ledger validate docs/components/*/ docs/engineering`.

<!-- step: engineering.ledger-derived-status -->

Remove `status` and `evidence` from the step schema and compute the state from git as the decision
records: `done`, `in-flight`, `merged`, `pending`. The step line is `Step: <id>` at the start of a
commit-message line, matched by set membership; a revert subtracts a landing; `done` needs a
commit that touched the step's files or governed paths and wins over `in-flight`; in-flight reads
open PRs and checked-out worktrees only. `ledger next` reports "blocked on unobserved <id>". The
reader, validator and migration land in one PR, with a test that rejects `status` and `evidence`
after the cut. Migration writes a one-time `landed = "<sha>"` into
every step already done, resolved from the evidence it holds, and the four stale `at-pr` steps
resolve to `done` from their merge commits. `ledger` fails loudly on a shallow repository, with a test, and any CI job that derives status
sets `fetch-depth: 0`. The reader checks every `landed` sha is an ancestor of the base.
`step-loop` makes its worktree's first commit an empty one carrying the step line, as the claim. Drop the
`**Done.**` strike-through requirement from `CLAUDE.md` and `step-loop`, and add a test that fails
when a rendered ledger table (the `| Step | Kind | Status | Evidence |` header) appears in a
tracked file.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t . && python -m tools.plan.ledger validate docs/components/*/ docs/engineering`.

<!-- step: engineering.step-line-gate -->

`loop check` requires a `Step: <id>` line in a commit message when the diff touches a governed
path, naming a step that governs that path, rejects a PR whose commits name more than one distinct
step, rejects `landed` on a step file not already on the base, and calls the same layout validation `ledger validate`
uses so the two cannot disagree.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

<!-- step: engineering.concurrent-landing-check -->

A deterministic test builds a scratch git repository and lands two branches that each add a
step, in both orders, with squash-style commits, and asserts there is no merge conflict, that the
computed order is identical either way, and that each step reads `done` only after its commit is on
the base and `in-flight` before. It is the regression check for the property this section exists to
provide.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Remove the legacy reader

<!-- step: engineering.legacy-steps-toml-removal -->

Once no worktree or open PR carries a `steps.toml`, delete the transitional reader and the
`migrate` command. `python -m tools.plan.todos --all` run across worktrees shows none left.

Acceptance: `code`. Verify: `python -m unittest discover -s tools/plan/tests -t .`.

### Worktree and branch hygiene

<!-- step: engineering.worktree-branch-hygiene -->

Finished worktrees and merged remote branches pile up because nothing removes them and the owner
cannot see what a removal would lose. The gate is the worktree's contents, not its branch's fate:
`git worktree remove` never touches the branch, so what a removal can destroy is uncommitted,
untracked or non-disposable ignored files, plus commits on a detached HEAD that no ref holds.

- `worktrees inventory` lists, per worktree, those contents, the commits ahead of the base, whether
  they exist on any remote, and the PR state. A worktree is `clean` (removable), or blocked as
  `has-uncommitted`, `has-ignored-state` or `orphaned-head`. Unpushed commits on a clean worktree
  are a `branch-at-risk` warning, not a block: the branch survives the removal.
- `worktrees inventory --summary` is one offline line, for a `SessionStart` hook in
  `.claude/settings.json`, so the sweep surfaces at the start of every session with no scheduler.
- `worktrees reap --only <branch>... --yes` removes only the named worktrees, never a protected one.
  Blocked worktrees need `--discard`, after their file list is printed.
- `branches inventory` classifies every remote branch from one `gh pr list` call: `merged` (a merged
  PR into the base whose head equals the remote tip), `ancestor` (tip already in the base),
  `merged-diverged` (commits pushed after the merge), `closed`, `open`, `none`. `branches reap
  --only <name>... --yes` deletes with a lease on the inventoried tip; only `merged` and `ancestor`
  qualify without `--discard`, and an `open` branch never does.
- The repository's `deleteBranchOnMerge` setting is switched on so merged branches stop piling up.

Reference documents: `git-worktree(1)` (`remove`, `list --porcelain`), `git-push(1)`
(`--force-with-lease=<ref>:<expect>`, `--delete`), `gh pr list --json` fields.

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

## Steps 15–16 — unattended step driver and session logs

The step loop runs one step per session, and the owner starts every session by hand, carries
context between them, and answers gates that earlier decisions already settle. These two steps
remove the owner as the scheduler and make the remaining friction measurable.

The orchestrator is deterministic Python, not a model: it spends no tokens. Tokens are spent only
inside a step, and each step is a fresh headless `claude -p` session, so the context-budget gate
never forces a handoff.

### Session log index **Done.**

<!-- step: engineering.session-log-index -->

Every session already leaves a `.jsonl` transcript under `~/.claude/projects/`, but nothing
answers "where did the time go" without reading raw transcripts.

- `python -m tools.plan.sessionlog index` summarizes every transcript for this checkout and its
  worktrees into `~/.holy-blocker/sessions/index.jsonl`, incrementally by transcript mtime. A
  summary is metrics only: duration, time spent waiting on a human prompt, cost, tool counts,
  per-tool seconds, tool errors, permission blocks, skills, subagents, edited-file count, branch
  name. Command, skill and tool names are kept only when they are plain identifiers. No prompt or
  response text, session title or working directory is copied; files are owner-only and old rows
  expire.
- `report [--since 7d] [--kind driver|interactive]` prints a table and a friction section (longest
  waits, most errors, slowest tools) and joins driver runs to their sessions.
- `.claude/skills/session-logs/SKILL.md` tells an agent how to run it and how to read the
  transcripts behind a row.

Reference documents: Claude Code transcript format is not specified upstream; the fields used
(`timestamp`, `type`, `message.content[].type`, `cost-state`, `entrypoint`) were observed on this
machine and the parser skips any line it cannot read.

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

### Unattended step driver **Done.**

<!-- step: engineering.step-driver -->

`python -m tools.plan.driver run` picks the next ready step across all packages (bugs, then
milestone steps, then the rest), starts one headless `claude -p` session per step from the clean
main checkout, and records the outcome.

- The session runs the `step-loop` skill and must end with one `DRIVER-OUTCOME:` line: `merged`,
  `pr-open` or `parked` with a one-line reason. A missing line is a failed attempt. A `merged` or
  `pr-open` claim is checked against the PR's real state through `gh`, which overrides the
  claim; merging a `product` step is recorded as a violation and counts as a failure.
- A step named by any open PR, and a step whose `pr-open` PR is still open, is not started again.
  A PR closed unmerged releases its step. A step in flight in another worktree with no PR yet is
  not detected.
- A parked step is skipped until `driver release <step>`; a step that fails twice is skipped too.
  Two consecutive failures stop the run, so a broken environment cannot burn the budget.
- Each step has a wall-clock timeout (the whole process group is killed), a per-step dollar cap and
  a total cap for the run. Runs append to
  `~/.holy-blocker/driver/runs.jsonl` with the session id, so `sessionlog report` can join them.
- While a session runs, the driver prints its session id and narrates the session's own
  transcript: each tool call as it happens (the tool, plus the first token of a Bash command, a skill
  or agent name, or a file's base name, each only when it is a plain identifier, otherwise
  `other`; never other arguments or any output), each failed call, and a heartbeat with seconds idle after 30 quiet
  seconds. A growing idle time is the signal for a hung session; the timeout is the stop. A
  one-line digest (tool calls, subagents, errors, permission blocks, slowest tools) follows each
  step, and `driver tail [SESSION]` follows a session from another terminal.
- `driver status` is the digest: runs in progress or interrupted, recent runs, what is parked and
  why, what failed twice, total cost.
- The permission mode is a flag. Steps that need privilege park instead of asking, per
  `docs/decisions/agent-privilege-boundary.md`.

Reference documents: `claude --help` (`--print`, `--output-format json`, `--session-id`,
`--permission-mode`, `--max-budget-usd`).

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

### Driver visibility **Done.**

<!-- step: engineering.driver-visibility -->

The first unattended run printed nothing between its start and its end, so a healthy session and a
hung one looked the same. The driver now narrates the session's own transcript while it runs: each
tool call, each failure and a quiet-period heartbeat with seconds idle, then a one-line digest per
step, and `driver tail [SESSION]` follows a session from another terminal. `driver status` also
lists runs in progress or interrupted. Labels are limited as above. A file's base name and a
command's first token are printed to the owner's terminal, so a sensitive file name or a secret used
as a command word would appear there; unattended output should not be piped to shared logs.

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

## Step 17 — CI wait policy

### Wait for the gate, not for everything

<!-- step: engineering.ci-wait-policy -->

The first unattended step spent most of its ten minutes waiting on CI: two refused `sleep` calls,
then `Monitor` and sleep loops, and each wait covered every check on the PR, including CodeQL,
which runs for about six minutes while `CI gate` takes under a minute. CodeQL is not part of `CI
gate`, `master` has no branch protection, and `test_manifests.py` pins CodeQL's pull-request paths on
purpose, so the trigger stays and the wait changes instead.

- `python -m tools.plan.ci_wait <pr>` polls `gh pr checks` until every check of the workflow that
  owns `CI gate` has finished, and prints the checks of other workflows that are pending or failing
  as advisory. `Loop contract` is a separate workflow and blocks by name (see
  [CI speed and an honest gate](#ci-speed-and-an-honest-gate)). Exit 0 passed, 1 failed, 2 timed out, 3 a blocking
  check never appeared though nothing was still running, the PR head is not the pushed commit (a stale pass from an older head is ignored), or
  `gh` failed with its message, 4 cancelled. A rerun that has not started counts as newer than any
  finished result.
- The step-loop gate 6 and the driver's prompt name this tool, say that foreground `sleep` is
  refused in unattended sessions, and say that only `CI gate` and `Loop contract` gate a merge. A later advisory failure
  becomes a `kind = "bug"` step.

Not covered: a CodeQL finding that arrives after the merge is not blocked, only reported.

Reference documents: `gh pr checks --help` (`--json name,bucket,startedAt`; bucket is one of
`pass`, `fail`, `pending`, `skipping`, `cancel`).

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

### Local dev ports

**Done.**

<!-- step: engineering.dev-ports -->

Parallel worktrees collide on any hardcoded dev port. Portless fixed that but needed a root-level
proxy daemon and a CA in the system trust store, which the unattended driver cannot install, so
`pnpm dev` failed in a fresh session. The same problem is solved smaller:

- `tools/plan/ports.py` keeps `~/.holy-blocker/ports.json` under `fcntl.flock`. A port is handed
  out only if nothing is bound to it and no live reservation holds it; an entry is live while its
  process is alive, so a crash needs no cleanup.
- `python3 -m tools.plan.devrun NAME [--base N] -- CMD` reserves a port, sets `PORT` and
  `DEV_URL=http://127.0.0.1:PORT`, runs `CMD` in its own process group, forwards INT and TERM to the
  group, and releases on exit. `devrun list` prints the holders.
- `apps/desktop` drops `portless`; `vite.config.ts` sets `strictPort`. `CLAUDE.md` "Local Ports and
  Services" is rewritten around `devrun`.

Not covered: Windows (`fcntl`, `killpg`), Docker Compose, and WKWebView over HTTPS, which is no longer
exercised in dev.

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

### Context threshold

**Done.**

<!-- step: engineering.context-threshold-300k -->

The context-budget gate fired at 100,000 tokens, which stopped real steps (a Tauri shell, a socket
client) before they could be implemented in one session. The owner set the limit at 300,000, which
suits real-world tasks better. `THRESHOLD` in `tools/plan/context.py`, its tests and the step-loop
gate 2a text move together; `difficulty = "hard"` still skips the gate.

Acceptance: `code`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`.

### Release signing workflow

<!-- step: engineering.release-signing-workflow -->

[daemon-ipc-and-process-model.md](../decisions/daemon-ipc-and-process-model.md) decision 8 moves the macOS release
build to Developer ID: signed with the Developer ID Application identity, notarized with the hardened runtime, stapled,
and installed in `/Applications` so `SMAppService` can register the agent and the root daemon. The repository has no
release workflow and no CI secrets today.

- A workflow, run on a release tag or by hand, builds the bundle, signs it with the hardened runtime, submits it with
  `xcrun notarytool submit --wait`, staples the ticket, and uploads the stapled bundle as a workflow artifact.
- The certificate, its password and the notarization credentials are GitHub Actions secrets the owner creates. No agent
  reads, prints or provisions them; the workflow passes them only to `security` and `notarytool`, and a log line never
  carries one. Where they live follows [secrets-for-agents.md](secrets-for-agents.md).
- The development build is never signed or notarized here, which keeps the certificate difference that
  `engineering.dev-build-release-guard-macos` asserts.
- Apple receives the binary for notarization and keeps a hash of it. That is an owner-visible fact, not a flow of the
  protected person's content.

Unverified: the notarytool credentials (the Developer ID identity itself is probed present in the build host's
keychain), and whether a hosted macOS runner can import the identity without an interactive prompt. Both are settled by
the first run, which the owner triggers once the secrets exist.

Reference documents:
[Notarizing macOS software before distribution](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution),
[Customizing the notarization workflow](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow).

Acceptance: `observation`. Verify: a workflow run produces a stapled bundle that `spctl -a -vv` reports as a notarized
Developer ID source and `xcrun stapler validate` accepts.

### Flow documentation skill

<!-- step: engineering.flow-docs -->

Under [flow-documentation.md](../decisions/flow-documentation.md): the `flow-docs` skill, the `docs/flows/` layout with
its environment page, and `tools/plan/flowdoc.py`, which generates the step grids and fails on an empty cell, an unknown
step or a malformed finding. The `developer-flow` skill holds the tenets and agent constraints for flows like this one,
with their justification pages in [`flows/`](flows/README.md). No runtime flow is written by this step.

Acceptance: `product`. The owner judges the method from the first flow run with it.

### CI speed and an honest gate

<!-- step: engineering.ci-speedup -->

- CodeQL Rust leaves pull requests; it runs on pushes to `master`, weekly and on demand.
- On a pull request `macos / mac-daemon` starts only for `native-modules/mac-daemon` and `macos / desktop` only for
  `apps/desktop` (both also for `ci-platforms.yml`). Shared crates, the toolchain pin and the lockfile start them on
  `master`.
- `build-ffi.sh` builds `uniffi-bindgen` once for the crates that lock the same `uniffi` version.
- Caches are saved only from `master`; every other ref restores.
- `Loop contract` has its own workflow and `CI` no longer runs on a body edit, so every `CI gate` belongs to a run that
  built the commit. `ci_wait` blocks on both.

Not covered: a break caused by a shared crate or the lockfile reaches `master` before a macOS job sees it, and the
next `master` push skips that job again, so the head can look green. A CodeQL Rust finding is reported only after
merge.

Acceptance: `observation`. Verify: `python3 -m unittest discover -s tools/plan/tests -t .`, then on real runs: a body
edit adds no `CI gate`, a pull request has no Rust analysis, and a pull request run saves no cache.
