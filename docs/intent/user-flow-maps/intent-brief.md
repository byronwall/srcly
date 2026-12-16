---
title: "User flow maps: how a person gets a job done in an app, before and after"
slug: "user-flow-maps"
phase: intent
status: current
last_updated: "2026-12-15"
---

# User flow maps

## My read

Byron built a one-off feature map for the Rel app (TASK-0285 in daily planning) and found it the clearest way he has seen to show three things at once: what an application contains, how its screens connect, and how a specific person with a specific question gets to the answer today versus after proposed changes. He wants to turn that one-off into a repeatable product. The prototype is the statement of intent: an app's surfaces and the clicks between them, golden scenarios walked step by step with marked screenshots, estimated odds per step, wrong turns, and the gaps a proposal closes.

Srcly should render it beside its capability machinery: capabilities say what a product does and point at the code and tests behind each promise, and a flow map says how a person uses those capabilities, with a picture of each step where one exists. A standalone template shell runs alongside it, for maps made on the spot and thrown away.

## What matters most

- A developer's thinking tool first: for prototyping a design (alongside the sleuth process), explaining a system, or showing a PR's before and after. The team and reviewers may read it; people outside engineering are not the audience yet.
- Fast enough to make on the spot and throw away, and also fit to keep as durable docs in a repo.
- Useful in layers: the app map alone, then the map with one scenario, then a proposed alternative path. Screenshots add proof but are never required.
- Agents write it. The format is for agents to author and for a renderer to draw.

## What the prototype is made of

| Element | In the prototype | Role |
|---|---|---|
| Surfaces | `data.js`: 13 screens today + 8 proposed, each with region, controls, note, screenshots | Nodes of the app |
| Transitions | `surfaces.draft` → `edges.json`: labeled clicks, today or proposed | Edges of the app; "clicks no scenario uses" |
| Verbs | 12 verbs (Click, Type, Ask, Scan, Recall, Work out, Scroll...) | Effort vocabulary per step |
| Scenarios | 8 golden scenarios: who, question, story, linked tasks | The jobs |
| Golden values | value, where, what it means | The oracle a path must reach |
| Paths | today, Chat, proposed; ordered steps with `at`, `via`, `verbs`, `do`, `see`, `p`, `why`, `adds` | The walk |
| Odds | per-step `p`, product per path | Before/after score |
| Wrong turns and gaps | turn, cost; per-scenario gap names | What the proposal fixes |
| Capture | `cap` selectors + `tour-steps.mjs`: drives the real app, rings the target, measures fold and scroll, crops | Proof per step |
| Viewer | graph with lit path, hover cards, step list with pictures, tabs, URL state; live redraw on save | The renderer |
| Provenance | commit, recording timestamps, December 14 Chat grades | Why to trust it |

## Boundaries

### Must be true

- Odds are labeled estimates: qualitative to semi-quantitative, never measurements.
- Proposed surfaces and steps are visibly different from what exists.
- A durable map links its surfaces to files, and a check flags a file that changed while its map did not, the way capabilities flag stale pointers.

### Must be avoided

- A second hand-built prototype per app.
- Turning golden values into assertions, or wiring proposals into tickets and PRs. Golden values describe what should happen so a reader can see where a path fails.
- Making any path kind canonical. Clicking and an in-app agent are modalities a map declares when the app has them.

## What seems settled

- The prototype's visual grammar works: graph, scenario panel, step pictures.
- Graph first is the more common start (documenting how an app works); scenario first (can a user do X?) is also supported.
- Two renderers of one data model: a standalone template shell like the prototype, and srcly, which Byron prefers long term as his home for repo-specific docs.
- Srcly ties it fairly tightly to capabilities; changing the capabilities schema is allowed, since nobody depends on it yet.

## Open for shaping

- How surfaces relate to capabilities: the same nodes with a new facet, or separate nodes that point at them.
- How many durable flows a repo holds, and what view lists them.

## Current reality that matters

- Srcly capabilities already have `state: planned | built`, `entry` refs to page files, `order` for journey steps, guides as ordered walkthroughs, and a check that fails on stale pointers.
- Srcly already uses "Flows" for static call-graph flows; a user-flow feature needs a name that does not collide.
- A separate `.diagram` DSL ("User Flow Workbench", `type application` / `flow` / `wireframe`) exists as a skill; its relation to this is unknown.
- The capture harness is app-specific (Rel app selectors, Northwind seed, Chat settling).

## Next step

Shape (shape-brief.md): one data model, then two tracks in parallel: a srcly prototype and a general skill with a template shell.
