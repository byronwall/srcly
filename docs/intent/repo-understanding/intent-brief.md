---
title: "Understand a repo and what changed in it"
slug: "repo-understanding"
phase: intent
status: confirmed
last_updated: "2026-11-28"
---

# Understand a repo and what changed in it

## My read

Byron works across many repos, and most of their code he has not reviewed lately. Agents write much of it, and coworkers send PRs he knows nothing about until he researches them. Today he "can't make sense of all the changes". So he relies too much on agentic review, which has no good visuals, or he reads "line by line".

The missing piece in all his repos is a **human-readable list of what the product does**. The repos are "basically just code, or some markdown that is not structured". What he wants most is "the human readable capabilities and tracking how the product changes over time without reading the code".

Srcly should read that list from a capabilities file in the repo and show it in two time-based modes:

- **Snapshot:** browse the repo at one point in time, usually `main`, with no PR or comparison. The first screen is a treemap of capabilities.
- **Diff:** compare before and after. A PR is the easiest source of the two points, and a date also works. The PR view shows the touched code, the capabilities added, removed or changed, the affected tests, and a plain-language reading of what each group of changes does.

Byron reads the visuals. Agents read the same facts as data. This is one product. It joins three earlier packages: the [Capability Atlas](../capability-atlas/intent-brief.md), the Test Atlas ([#500](https://github.com/byronwall/srcly/pull/500)) and the Agent footprint ([#498](https://github.com/byronwall/srcly/pull/498)). Where they disagree with this package, this one wins.

## What matters most

- **Capabilities first.** The list of what the product does is the foundation. Without it, no PR in his repos is easy to review.
- **The capabilities file stays in lock step with the code.** A lint fails when code changes and the file does not. The coding agent must update it. Humans review that change quickly and see when the product drifts from "what we want the product to be doing".
- **Diffs explained by purpose.** "These lines here relate to plumbing the new feature. This set is about writing to the DB."
- **Who wrote a change does not matter.** "Coworker made change = same as my agent made change."
- **A thin layer on Srcly's static analysis and data flows**, not a new engine.

## The experience you appear to want

In **snapshot** mode, Byron opens Srcly on `main` and sees the repo as a treemap of capabilities, not folders. He sees what it does, where each capability lives, and how well tests cover it.

In **diff** mode, before or while an agent reviews a PR, he opens it in Srcly. He sees which capabilities changed, the code and tests behind each, and groups of changes labeled by purpose. He reads that against the description and says "that looks right" or asks "why did that file get changed?". Gaps stand out: a new file no capability claims, code with no covering test, a capability with no docs change, or a deleted test. "All of those are real problems."

## Boundaries

### Must be true

- "The UI is king." A CLI report is fine as a first step only when it has "enough meat that I can test it for real", and the work must land in the UI quickly.
- The capabilities file is a separate file in the repo. It is hierarchical, with more detail where the code needs it, and it is likely larger than 10 entries.
- A lint enforces the file in every PR. When Byron works alone, his agent writes the file change from the code change.
- Snapshot mode works on plain `main` with no PR context.
- Windows start as dates. Other timestamps can set the date later.
- Human views and agent data come from one source of facts.

### Must be avoided

- A view for agent changes only.
- A product list that lives outside the repo or drifts from the code with no warning.
- Forcing line-by-line reading before Byron has the shape of a change.

## What seems settled

- One product in Srcly, with snapshot and diff modes.
- The capabilities file comes first, and the PR view includes capabilities.
- A failing lint keeps the file current, and humans review its changes.
- Semantic grouping of diffs is part of the diff mode.
- The snapshot's first screen is a treemap of capabilities.

## Possibilities, not decisions

- An agent drafts each repo's first capabilities file from Srcly's facts, seeded by the Capability Atlas pilot.
- Test discovery joins static analysis with test definitions for a rough feel for coverage.
- A diagnostics report for an unfamiliar repo. What it should hold is not clear yet.
- The agent footprint becomes an optional layer in diff mode.
- A capability has a life: planned, then built. Boxtown's "frontier" tried this, where a feature's spec turned into the description of how it works. It "never worked well", but it is "very similar to the core idea within capabilities". The capabilities file could hold planned entries, and a PR could move one to built.

## Current reality that matters

- Srcly already has the treemap, Changes, Commits and Churn fills, the import graph and Data Flow. Compare reads a GitHub PR as `pr:<n>`, and Change Lens has `24h` and `7d` windows.
- No repo of Byron's has a capabilities file. The Capability Atlas pilot froze three capabilities for srcly and found the right code and test for 11 of 12 tasks, against 7 of 12 for CODE_MAP.
- Boxtown aimed at a product map of nested boxes for humans and agents. Byron "could never nail the agent integration and data structures in a useful way". Its data lived outside the code. It is prior art only: this work does not adopt its data model.
- Visual Notes gets the first capabilities file. It has "a very simple-to-explain set of features" (docs, people, events, tasks, collections, pathways, AI) and 320 commits on `main` in the last 30 days.

## Next step after confirmation

Confirmed on 2026-11-28. Build prototype 1 on Visual Notes: a capabilities file, its lint, and the snapshot treemap of capabilities in Srcly. The PR view with capability changes is prototype 2. Planning task TASK-0100 holds the work breakdown and the acceptance tests.
