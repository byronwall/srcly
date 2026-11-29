---
title: "Understand a repo and what changed in it"
slug: "repo-understanding"
phase: intent
status: draft
last_updated: "2026-11-28"
---

# Understand a repo and what changed in it

## My read

Byron works across many repos, and most of their code he has not reviewed lately. Agents now write much of it, often overnight, and coworkers send PRs he knows nothing about until he researches them. Today he "can't make sense of all the changes". So he relies too much on agentic review, which has no good visuals, or he reads "line by line".

Srcly should have two critical modes, both set by time:

- **Snapshot:** explore the state of the repo at one point in time, with no comparison. This is how he gets back into a repo: what it does, how good the code is, and how the tests relate to the critical flows.
- **Diff:** compare before and after. A PR is the easy way to get the before and after marks, and a date can set them too.

For the diff mode, Srcly should give him **one useful view of a PR in the Srcly UI**. He scopes to a PR and sees the code it touched, the capabilities it added, removed or changed, and the tests it affected. From that view he can say "that looks right" or ask "why did that file get changed?" against the PR description. He can also spot a gap: a change no test covers, or a new capability or file with no matching docs or map update. He reads the visuals. Agents read the same facts as data, and he can review alongside an agent.

This is one product, not three. Three earlier packages each found a part of it:

- the [Capability Atlas](../capability-atlas/intent-brief.md) names what the repo does and leads to code and a test;
- the Test Atlas ([#500](https://github.com/byronwall/srcly/pull/500)) tells what a check really proves;
- the Agent footprint ([#498](https://github.com/byronwall/srcly/pull/498)) shows on the treemap where code changed.

This package holds the intent that spans all three. Where this package and a part disagree, this one wins.

## What matters most

- **Two modes, snapshot and diff.** A good point-in-time exploration mode matters as much as the comparison. It is not a diff with no changes.
- **A PR is the easiest unit for a diff.** It does not matter who wrote it: "Coworker made change = same as my agent made change."
- **The view answers "does this match what it says?"** Touched code, changed capabilities and affected tests sit next to the PR description.
- **Gaps are visible.** A change without a test, or a new capability or file without a docs or map update, shows up.
- **A thin layer on what Srcly already knows.** The capability map and its readable summary sit on top of Srcly's static analysis and data flows.

## The experience you appear to want

Before Byron asks an agent to review a PR, or while the agent reviews it, he opens Srcly on that PR. He sees which files changed on the visuals he knows. He sees which capabilities they belong to, and whether each capability was added, removed or changed. He sees which tests changed or cover the changed code. He reads that against the description and either accepts it or finds the file that does not fit. Outside a PR, a "since a date" window gives the same picture for everything that changed in the repo.

In snapshot mode he picks a point in time, usually now, and explores. The same capability map, test evidence and static analysis tell him what the repo does, where it is weak, and which flows the tests prove.

## Boundaries

### Must be true

- The Srcly UI is the real bar. "The UI is king." A CLI report is a good first step only when it has "enough meat that I can test it for real", and the work must land in the UI quickly.
- Human views and agent data come from one source of facts.
- The capability map is a separate file in the repo. It is hierarchical, with more detail where the code needs it, and it is likely larger than 10 flows. A cheap check such as a lint keeps it current.
- Time windows start as dates. Other timestamps can set the date later.
- The first trials run on the repos Byron works in most.

### Must be avoided

- A view for agent changes only. Who wrote a change is secondary.
- A view that forces line-by-line reading before Byron has the shape of the change.
- Docs-only output that nobody opens, or that goes stale without a warning.

## What seems settled

- One product inside Srcly with two modes: a point-in-time snapshot and a before-and-after diff.
- The PR view is the main use of the diff mode.
- Byron reads the visuals, and agents read structured data.
- Changes by agents and changes by people are the same problem.
- Windows are date-based at first.
- A separate, hierarchical capability map file.

## Possibilities, not decisions

- An agent drafts the first capability map from Srcly's facts, and a lint flags stale pointers after that.
- Test discovery that joins static analysis with test definitions to show the kinds of tests and a rough feel for coverage.
- An on-request diagnostics report for an unfamiliar repo: dead code, risky code, untested flows. What it should contain is not clear yet.

## Current reality that matters

- Srcly already has the treemap, the Changes view for Git hunks in a time window, Commits and Churn fills, an import graph and Data Flow. Git history covers every change; session logs cover only some.
- Compare already reads a GitHub PR as `pr:<n>` (its head against its merge-base), and its `auto` base follows a branch's open PR. Change Lens already has `24h` and `7d` windows. The PR view and the date window start from these.
- The Agent footprint package says that a Git change alone never gets an agent mark. That stays true for the claim "an agent did this", but the PR view shows all changes from Git, and the agent mark becomes an extra detail.
- The Capability Atlas pilot found the right code and test for 11 of 12 tasks, against 7 of 12 for CODE_MAP. Its author wrote the answer key. The Test Atlas pilot tagged 29 checks and has no speed result.
- Commits in the last 30 days: plan-viewer 222, srcly 175, diagram-studio 156, explorEDA 145.

## What still needs your input

1. Which first slice: a PR view of code and tests only, which needs no map file, or one that also shows changed capabilities, which needs a first map file?
2. How should the view relate a file to the PR description: show both side by side, or have Srcly or an agent mark files the description does not explain?
3. Who writes and maintains the capability map: an agent on request, the agent in every PR that changes code, or Byron?

## Next step after confirmation

Shape the first slice: a PR view in the Srcly UI on recent plan-viewer or srcly PRs. It shows touched files, changed capabilities from a first map file, affected tests, and gaps.
