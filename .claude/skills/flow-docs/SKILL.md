---
name: flow-docs
description: >
  Document an existing runtime flow of Holy Blocker step by step: trace its steps, states and
  hops, fix its invariants with the owner, then find failure modes, security threats, data
  handling and assumptions with independent subagents, verify them and queue verdicts for the
  owner. Use when asked to "document the flow", "write the flow docs", "analyse this flow",
  "what can go wrong in this path", "map the failure modes", or to extend or re-verify anything
  under docs/flows/. For code that already exists; a new feature goes through plan-inception.
---

# Flow docs

One flow on one OS, six phases, two stops for the owner. Layout and page formats are in
[references/format.md](references/format.md), the question lists in
[references/questions.md](references/questions.md), the subagent briefs in
[references/agents.md](references/agents.md).

## Rules that hold in every phase

- **No fixes.** A bug found here is written down. It becomes a step only after the owner's verdict.
- **Evidence is labelled.** `observed` (you ran it), `code-read`, or `untested` (a theory).
  Never promote one to another by argument.
- **The code is the source**, not `plan.md`, a status file or an older flow page. Where they
  disagree, say so.
- **Library code is analysed inside the flow that calls it.** It gets a page under
  `docs/flows/shared/` only when a second flow uses it.
- **Sabotage never runs on the owner's machine.** Anything that changes proxy settings, trust
  stores, permissions or launch services runs in a disposable VM or emulator, or stays `untested`.
- **Branch and PR** follow `CLAUDE.md`. This is docs work: loop-lite.

## Phase 0: list the flows

Only if `docs/flows/README.md` lists no flows. Name each runtime flow, the OSes that realize it
and the packages it crosses. The owner approves the list and picks one. Do not start a second
flow in the same session.

## Phase 1: trace (you, not a subagent)

Read the code of every package the flow crosses. Write the phase files with their steps and
states, `states.md`, `hops.md` and each phase's `covers`. Leave findings out. State what you did
not read.

## Phase 2: frame, then stop for the owner

Draft in the product flow's `README.md`:

- **Invariants:** three to seven sentences that must always be true, about outcomes the person
  can see or state the machine keeps. Not about functions.
- **Attackers**, from the list in the questions file, and what is out of scope.

Write them from the product's promise, not from weaknesses you noticed while tracing. Show the
owner the invariants, the attackers and the step list. **Stop until they approve.**

Then generate the grids:

```
python -m tools.plan.flowdoc scaffold docs/flows/<flow>/<os>
```

## Phase 3: analyse with fresh subagents

Spawn these together, none forked from you, none shown another's output:

| Agent | One per | Writes |
|---|---|---|
| Walker | phase file | findings under steps, `grid/NN-*.failure.toml` |
| Security | flow | `security.md`, every `grid/*.security.toml` |
| Privacy | flow | `data.md` |
| Assumptions | flow | `assumptions.md` |
| Breaker | flow | a report to you, no files |

Walkers for different phases own different files. The breaker does not get the step list, the
grids or the question lists, because the route it should find may be one they leave out. Do not
pass any agent your own suspicions.

## Phase 4: merge and verify

Merge duplicates. Add each breaker route to `security.md` under `## Findings`, naming the invariant
it breaks, and put its name in the security cell of its step. Then a
fresh verifier gets the serious findings and a sample of `n/a` cells and tries to refute them.
Rank by what breaks for the person using the device.

A breaker route that passes through a cell marked `n/a`, or through no step at all, means the
step list or a question list is incomplete. Fix that too.

```
python -m tools.plan.flowdoc check
```

## Phase 5: verdicts, stop for the owner

```
python -m tools.plan.flowdoc queue
```

Present the queue ranked, one line each. Only the owner sets `fix`, `accept` (with a Reason) or
`later`. Do not recommend `accept` for a guard that fails open silently without saying that it does.

## Phase 6: close

- Each `fix` becomes a `kind = "bug"` or feature step in the owning component, and the finding
  names it.
- Update `docs/engineering/coverage.md` where a finding shows a row claims too much.
- Delete the older pages this flow replaces, and link the new one from `docs/flows/README.md`.
- Run `flowdoc check` and `python -m tools.plan.doclint`, then open the PR.

## Performance

Not a writing phase. A step gets a `Budget:` line only with a measured number, the machine it was
measured on and the command.

## When something got past all of this

A bug found later in a documented flow adds one question to the questions file or one invariant
to the flow. Remove questions that have never produced a finding.
