---
title: "Understand a repo and what changed in it"
slug: "repo-understanding"
phase: intent
status: draft
last_updated: "2026-11-28"
---

# Understand a repo and what changed in it

## My read

Byron works across many repos, and most of their code he has not reviewed lately. Agents now write much of it, often overnight, and coworkers send PRs he knows nothing about until he researches them. Srcly should let him open a repo and quickly understand two things: **what changed, and where and when**, and **what the code does and what its tests actually prove**. He reads the visuals. Agents read the same facts as structured data.

This is one product, not three. Three earlier packages each found a part of it:

- the [Capability Atlas](../capability-atlas/intent-brief.md) names what the repo does and leads to code and a test;
- the Test Atlas ([#500](https://github.com/byronwall/srcly/pull/500)) tells what a check really proves;
- the Agent footprint ([#498](https://github.com/byronwall/srcly/pull/498)) marks on the treemap where a session edited.

This package holds the intent that spans all three, and it decides how the three join. Where this package and a part disagree, this one wins.

## What matters most

- **The morning review.** After an agent worked all night, Byron wants "a feel for what all it has changed". He wants both the code and the tests that were added or changed.
- **Who changed it does not change the job.** "Coworker made change = same as my agent made change." Code changed, and he wants to see where and when, whatever the source.
- **Getting back into a repo.** For a repo he has not read lately, he wants to judge code quality and see how the tests relate to the critical flows.
- **A thin layer on what Srcly already knows.** The mapping and its readable summary sit on top of Srcly's static analysis and data flows. They do not replace them.

## The experience you appear to want

Byron opens Srcly on a repo he works in. He sees, on the visuals he already uses, where the code changed since some point, and which of those changes are tests. From a change he moves to the code, the test that covers it, and what that test proves. For a repo he has not read lately, he asks for an initial mapping. That run, which can use an agent, adds a few hints to the static analysis and gives back diagnostics: problems, and dead or "dumb" code. An agent that starts work in the repo reads the same map as data.

## Boundaries

### Must be true

- The Srcly UI is the real bar. "The UI is king." A CLI report is a good first step only when it has "enough meat that I can test it for real", and the work must land in the UI quickly.
- Human views and agent data come from one source of facts.
- Any hints stored in the repo stay current through a cheap check, such as a lint or pre-commit step.
- The first trials run on the repos Byron works in most.

### Must be avoided

- A view that answers "what did the agent do" but not "what did my coworker do". The source of a change is secondary.
- Docs-only output that nobody opens, or that goes stale without a warning.

## What seems settled

- One product inside Srcly, built from the three parts above.
- Byron reads the visuals, and agents read structured data.
- A change by an agent and a change by a person are the same problem.
- The UI decides whether this is useful. A CLI may come first.

## Possibilities, not decisions

- A small, maintained hint file per repo, checked by a lint, to bridge static and agentic analysis.
- Test discovery that joins static analysis with the test definitions to show the kinds of tests and a rough feel for coverage.
- An on-request "initial mapping" run with diagnostics for dead code, risky code and untested flows.
- A "since I last looked" checkpoint, as in the footprint package's [Since last review](https://github.com/byronwall/srcly/pull/498) idea.

## Current reality that matters

- Srcly already has the treemap, the Changes view for Git hunks in a time window, Commits and Churn fills, an import graph and Data Flow. The "who changed what" view starts from Git history, which exists for every change. Session logs exist only for some of them.
- The Agent footprint package says that a Git change alone never gets an agent mark. That still holds for the claim "an agent did this". But the main view now has to show all changes, so the agent mark becomes an extra detail, not the base.
- The Capability Atlas pilot found the right code and test for 11 of 12 tasks, against 7 of 12 for CODE_MAP. Its author wrote the answer key. The Test Atlas pilot tagged 29 checks and found boundary mistakes. It has no speed result yet.
- Commits in the last 30 days: plan-viewer 222, srcly 175, diagram-studio 156, explorEDA 145.

## What still needs your input

1. On a review morning, what sets the window: a saved "reviewed up to here" point, a time like "last 24 hours", or a PR or branch?
2. What does the first screen show: the treemap with changes lit up, a list of changed capabilities, or one card per PR?
3. What result in two weeks tells you this works, and what tells you to stop?

## Next step after confirmation

Shape the first slice: one UI view in Srcly that answers "what changed since X, and which tests changed with it" on one of the most active repos. Use the three parts as sources for the slice.
