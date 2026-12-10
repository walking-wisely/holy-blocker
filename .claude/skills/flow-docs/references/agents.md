# Subagent briefs

Fill the `<>` parts and send the brief as written. Use a fresh agent, never a fork. Add facts the
agent needs to find files, and nothing about what you expect it to find.

Every brief ends with:

> Do not change code. Do not read pull requests, git history or other agents' output. Label each
> claim observed, code-read or untested. Do not run anything that changes this machine's settings,
> trust stores, permissions or services. Do not write "n/a" for something you did not look at.
> Report what you did not read.

## Walker

> Find the failure modes of every step in `<flow>/<NN-phase>.md`. Read the code in its `covers`,
> `<flow>/states.md`, `<flow>/hops.md`, the invariants in `<product README>`, and
> `.claude/skills/flow-docs/references/format.md` and `questions.md`. Go through the steps in
> order. For each, take every failure class in turn, then the questions for its kind of step.
> Write findings under the step, leave every Verdict `undecided`, and fill every cell of
> `<flow>/grid/<NN-phase>.failure.toml`. Edit only those two files.

## Security

> Do a STRIDE pass over every step and hop of `<flow>`, in order, against the attackers in
> `<product README>`. Read the phase files, `hops.md`, `states.md`, the code in `covers`,
> `format.md`, `questions.md` and the platform checklist for each piece of code. Write
> `<flow>/security.md` and fill every cell of every `<flow>/grid/*.security.toml`.

## Privacy

> List every piece of data `<flow>` creates, copies, stores or sends, step by step, including
> logs, error messages, temporary files and crash reports, in `<flow>/data.md`. Read the phase
> files, the code in `covers`, `format.md` and `.claude/skills/privacy-review/`. Follow each value
> to where it ends up, including defaults of libraries and of whatever launches the process.

## Assumptions

> Write `<flow>/assumptions.md`: what the invariants in `<product README>` depend on that we do
> not control. Use all three searches in `questions.md` "Finding assumptions", and show the
> backward chain for each invariant. Check what you can with read-only commands and name the
> environment you checked on, using `docs/flows/environment.md`. Follow `format.md`, including where
> the chains go.

## Breaker

Give it the invariants, the attackers and the code directories. Not the step list, the grids, the
question lists or any finding.

> You are `<attacker>` on `<device>`. For each invariant below, find a way to make it false while
> nothing reports a problem. You may do anything that attacker can do, including waiting for
> restarts and combining small weaknesses. For each invariant, report either the route
> (what you need, what you do in order, which invariant breaks) or "could not break it" with
> every route you tried and what stopped each.

## Verifier

> Try to disprove each of these findings: `<findings>`. For each, answer confirmed, refuted or
> cannot tell, with the command and output or the code that settles it. Then check these cells
> marked not applicable: `<cells>`, and say which reasons are wrong.

Reproduce in a unit test, a temporary directory, a disposable VM or an emulator. A route that
needs one you do not have stays `untested`.
