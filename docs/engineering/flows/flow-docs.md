# flow-docs

Instructions are in `.claude/skills/flow-docs/`; the checker is `tools/plan/flowdoc.py`.

## Purpose

The owner decides which failures and threats in an existing runtime flow to fix, accept or defer.
Each `fix` becomes a step. The main agent runs it, with two stops for the owner.

## Stages

Checker levels: **script**, **agent** (a separate one), **prompt**, **nobody**.

| Stage         | Input                  | Output                        | Checker                                           | Context               | Fails while all passes                      |
| ------------- | ---------------------- | ----------------------------- | ------------------------------------------------- | --------------------- | ------------------------------------------- |
| List flows    | repository             | flow index                    | owner                                             | not measured          | a flow is never listed                      |
| Trace         | code                   | steps, states, hops, `covers` | script: `covers` paths exist; completeness nobody | whole flow            | a missing step gets no cells                |
| Frame         | product promise, steps | invariants, attackers         | owner                                             | carried from trace    | invariants shaped by what the trace noticed |
| Walk          | one phase              | findings, failure grid        | script: shape only                                | one phase             | `n/a: not relevant` in every cell           |
| Security      | whole flow             | `security.md`, security grids | script: shape only                                | whole flow            | rows filled without being considered        |
| Privacy       | whole flow             | `data.md`                     | script: a table exists                            | whole flow            | a value is not followed to where it ends up |
| Assumptions   | whole flow             | `assumptions.md`              | script: fields present                            | whole flow            | the relevant assumption is never listed     |
| Break         | invariants, code       | routes                        | agent; isolation is prompt only                   | what it opens         | it reads the grids and follows them         |
| Merge, verify | all reports            | one set of findings           | agent, on a sample the main agent picks           | all reports and trace | a finding is dropped in the merge           |
| Verdicts      | `flowdoc queue`        | fix, accept or later          | owner; script: `accept` has a Reason              | main session          | the queue is too long to read               |
| Close         | verdicts               | steps, coverage rows          | prompt; CI runs the checker and doclint           | main session          | a `fix` never becomes a step                |

For the macOS network path, the proxy, the daemon's proxy files and the text and image scanners are
about 330k characters of source, roughly 90k tokens (estimate).

## Assumptions

| Claim                                                      | Type         | Status   | How to find out                                           |
| ---------------------------------------------------------- | ------------ | -------- | --------------------------------------------------------- |
| The owner acts on a documented flow                        | desirability | untested | count `fix` verdicts that become merged steps             |
| The owner keeps up with the verdict queue                  | usability    | untested | count the findings from one phase                         |
| A filled grid means each question was considered           | feasibility  | false    | a stock `n/a` reason passes                               |
| Agents take every step in order because the brief says to  | feasibility  | untested | compare findings per row from first to last               |
| The traced step list is complete                           | feasibility  | untested | search `covers` for outside calls no step mentions        |
| One phase is enough context to judge its steps             | feasibility  | untested | run one phase and compare with a whole-flow run           |
| The breaker finds routes the grids leave out               | feasibility  | untested | compare its routes with the grid findings                 |
| The cost of one flow is acceptable                         | viability    | untested | measure tokens for one phase                              |
| Forks of one loaded session reuse the prompt cache         | viability    | untested | two forks, compare cache-read tokens                      |
| `covers` and the same-PR rule keep pages current           | viability    | untested | after ten merged changes, compare pages with code         |
| Published findings do not hand an attacker an unfixed hole | ethics       | untested | the embargo rule is prompt only; read the first PR for it |
| Agents leave this machine's settings alone                 | ethics       | untested | the brief asks; nothing restricts their tools             |

## Rejected options

- **Give an agent only a step's own code.** Failures sit in callers, earlier steps and what never
  happens between steps.
- **Cut large files by function.** `main.swift` has top-level constants and a long command switch;
  the saving is about one repeat of 11k tokens.
- **A security agent per STRIDE letter.** The same code is read six times.

Proposed and not built: a script that asks about one step at a time from a session holding the
phase's files, checks quoted evidence against the code, and generates only the STRIDE letters that
apply to each kind of element.

## Trials

| Date       | Run                                | Showed                                                                |
| ---------- | ---------------------------------- | --------------------------------------------------------------------- |
| 2026-12-07 | a fresh agent attacked the checker | 8 ways to pass or lose findings, fixed with tests; not attacked again |
| 2026-12-07 | ran the checker's reason pattern   | `n/a: not relevant` is accepted                                       |

The skill has not been run on a real flow.
