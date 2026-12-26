# machine-learning

Python evaluation and export pipeline for the frozen image backbone that `image-sandbox` and `classifier-head` consume.

|            |                                                                                                                                              |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| Code       | `machine-learning/` (Python).                                                                                                                |
| Status     | No `docs/status/` file; see the plan's own "Current state"                                                                                   |
| Next step  | `python -m tools.plan.ledger next docs/components/machine-learning`                                                                          |
| Constraint | The plan opens with a legal decision: no corpus of real explicit imagery, in any form. Read it before anything else.                         |
| Decisions  | [classifier-operating-point](../../decisions/classifier-operating-point.md), [image-corpus-custody](../../decisions/image-corpus-custody.md) |

## Files here

- [`plan.md`](plan.md) — Corpus decision, baseline evaluation, modules, build order
- [`steps/`](steps/) — Step ledger, one file per step
- [`model-research.md`](model-research.md) — Lighter classifier candidates and the evidence for them
- [`inference-optimization.md`](inference-optimization.md) — Cost of one classifier scan, and what
  to try next

## Read for

- Anything touching data: the first plan section, then `image-corpus-custody`.
