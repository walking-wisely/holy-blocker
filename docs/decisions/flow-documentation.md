# ADR: document runtime behaviour by flow

| Field      | Value      |
| ---------- | ---------- |
| **Status** | Accepted   |
| **Date**   | 2026-12-07 |
| **Owner**  | Ivan Dutov |

Tier: architecture of the development process, owner-decided in discussion. No red-team: it
changes no product behaviour or trust boundary and is reversible by deleting files.

## Context

Plans, steps and status files are organised by package. What a person gets is the union of the
packages, and only [coverage.md](../engineering/coverage.md) computes it, one row per route.
Nothing owns the sequence of steps along a route, the state it leaves on the machine, or what one
package assumes another guarantees.

## Decision

1. **The flow is the unit of analysis**, with a product page per flow (invariants, attackers) and
   a folder per OS. Packages used by more than one flow get one shared page.
2. **Coverage is forced, not requested.** Every step is crossed with every failure class and every
   STRIDE letter in a generated grid, and CI fails on an empty cell.
3. **Handling and verdict are separate.** Handling is what the code does. Only the owner sets the
   verdict: fix, accept with a reason, or later.
4. **Independent passes.** Fresh agents analyse failures, security, data and assumptions without
   seeing each other. One more is given only the invariants and tries to break them. Another
   tries to disprove the serious findings.
5. **STRIDE and a data inventory on every flow**, LINDDUN only where data reaches another party,
   and platform guidance (MASVS, Apple, the TLS and HTTP RFCs) as checklists at the step where
   that code runs. No compliance framework.
6. **Assumptions are about what we do not control.** What our own parts rely on from each other is
   a contract, held by a test.

## Consequences

A flow replaces the older pages about it as it lands, so documentation does not only grow. Step
manifests stay the work queue and `coverage.md` stays the union. Indexes are printed on demand,
not committed ([per-step-ledger-files.md](per-step-ledger-files.md)).

A full grid shows that each question was asked, not that the answer is right, and none of this
shows that no attack exists.

## Rejected

- Flat per-package analysis: misses what falls between packages.
- Failure modes in a file apart from their steps: two places to read and keep in step.
- Telling an agent to cover every step without a check: agents skip.
