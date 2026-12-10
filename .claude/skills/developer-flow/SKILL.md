---
name: developer-flow
description: >
  Design, change or judge a developer flow of Holy Blocker (a skill, an agent pipeline, a
  documentation or development harness, a CI gate on agent work) against fixed tenets and agent
  constraints, and keep its page of justifications. Use before proposing any such design, when
  asked to "write a skill", "improve the harness", "why should we trust this flow", or when
  discussing how agents should do work here. Not for the product's runtime flows (use flow-docs).
---

# Developer flow

A skill says what to do. It gives no reason to believe that doing it works. Each developer flow
therefore has a page in `docs/engineering/flows/<name>.md` holding what the design rests on and how
much of that has been tried.

## Order of work

1. Read the flow's page and the real files and numbers the change depends on.
2. List every requirement the owner has stated for it. A proposal is checked against all of them,
   not only the latest.
3. Answer the tenets. If the flow uses agents, answer the constraints for every stage.
4. Write or update the page.
5. Run the smallest trial that could show the design is wrong.
6. Only then write the skill or the script.

Apply steps 1 to 3 to a proposal made in conversation too, and say which tenet it trades away.

## Tenets

The five assumption types from product discovery (Teresa Torres, *Continuous Discovery Habits*),
with the person who runs the flow and reads its output as the customer.

### Desirability: the output leads to a decision

Output nobody acts on costs the same to produce and keep as output somebody does.
Ask: what will the owner do differently after reading it? What would be missed if it were dropped?

### Usability: the owner's attention is the scarcest thing

A flow that produces more than can be read gets approved unread, which is worse than not running it.
Ask: how much must the owner read and decide in one sitting? Can they resume after a week? Can a
fresh agent run it from the files alone?

### Feasibility: a script enforces it, or assume it will not happen

An instruction in a prompt is a request. Name the strongest thing that holds each requirement:

1. a script or schema rejects the wrong result;
2. a separate agent that did not produce it tries to disprove it;
3. a prompt asks for it;
4. nothing.

A check of shape (a field is filled) is not a check of work (the field is true). Say which it is.
Ask: has an agent been observed doing this? What is the laziest output that passes?

### Viability: cost and upkeep are bounded

Ask: how many tokens per run, and what input is read twice? What makes the output stale, and what
notices? Is there a cheaper deterministic way, such as a script in place of an agent?

### Ethics: it cannot harm the machine, the users or the owner

Ask: what can it run or change on this machine? What does it publish, and could that describe an
unfixed hole? What private data passes through it? Where does it act without the owner?

## Agent constraints

Answer these only if the flow uses agents.

| An agent                                      | Basis                       | Ask                                          |
| --------------------------------------------- | --------------------------- | -------------------------------------------- |
| knows only what it is given                   | how the harness works       | Can it see enough to be right?               |
| skips items in long lists and large contexts  | owner's reports, unmeasured | How many items and tokens per call?          |
| fills a gap with a confident invention        | owner's reports, unmeasured | Who rejects a missing or false answer?       |
| leans towards a hypothesis it is handed       | Agent tool guidance         | What must it not see?                        |
| can open anything its tools allow             | how the harness works       | Is isolation enforced or only asked for?     |
| answers differently each run                  | model sampling              | How would a miss be noticed?                 |
| pays for its input again, as every agent does | how the harness works       | What is shared, cached or replaced by notes? |
| returns only what it chooses to report        | how the harness works       | What evidence must come back with a claim?   |

Splitting work to shrink context also hides things from each part. State what each agent cannot
see, and which stage catches what falls between them.

## The page

1. **Purpose:** the decision or change the flow leads to, and who runs it.
2. **Stages:** a table of input, output, checker, context size and what can fail while everything
   passes. A stage nobody checks says `nobody`. A flow with agents names the level from
   Feasibility.
3. **Assumptions:** each claim the design rests on, its type (one of the five), its status and how
   to find out. Status is `observed`, `false` or `untested`. `observed` needs a row under Trials.
   Reasoning does not change a status.
4. **Rejected options:** what was proposed and why not, so it is not proposed again.
5. **Trials:** date, what was run and what it showed.

The skill holds instructions and links to the page, so an agent running the flow does not load the
justification. A change to the skill updates its page in the same PR.

Write a page for a flow that changes code or docs with agents, or that the owner is asked to trust.
No script checks these pages yet; they hold only as far as a reader checks them.
