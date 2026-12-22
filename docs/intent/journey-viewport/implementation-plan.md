---
title: "Journeys for a whole viewport: implementation plan"
slug: "journey-viewport"
phase: plan
status: current
last_updated: "2026-12-22"
---

# Journeys for a whole viewport: implementation plan

## Plan at a glance

The proof passed, so the plan starts with the text output. Python loads the block, works out the findings and prints them. The view comes later and only draws what Python sends. This order gives an agent the findings after the second PR, before any drawing exists.

The power-user walk touches the odds comparison, which every existing map uses. It gets its own PR so that its review reads only that change.

No open PR changes the journeys code. Only the release PR is open.

## Implementation strategy

- **First proof:** done, on srcly's viewer.
- **Primary seam:** `m["viewport"]` in the loaded map. It is `null` when the map has no block.
- **Fast local loop:** `cd server && uv run pytest tests/test_journeys.py -q`
- **Local dependencies:** none outside the repo.
- **Rollout and rollback:** the block is optional. Delete it from a map and the map reads as before.

## Milestone 1: `check` and `show` name the findings

- **Change: load the block** in `server/app/services/journeys_viewport.py`. It resolves inherited states, checks every reference, and warns about unknown fields.
- **Change: work out the findings and the routes** from the loaded facts.
- **Change: print them** in `show`, `show --viewport` and `check`. A cited file counts for freshness.

### Desired end state

- `srcly journeys show --viewport` on the prototype block names the 10 true findings and neither noisy one.
- Every map in the repo with no block gives the same output as before.

## Milestone 2: a power user's walk is compared apart

- **Change: `user: power` on a path.** `best_today`, `best_proposed`, lift and points read regular paths only.
- **Change: a second comparison** for power users, printed under the decision and in the view.

### Desired end state

- A proposal that helps only power users says so, and does not read as no better than today.
- A map with no power path gives the same numbers as before.

## Milestone 3: the States view

- **Change: a States mode** in the Journeys view: each state as a small drawing of its panes, actions as arrows, findings on the states.
- **Change: a rail** that lists the findings, one state's facts, or one action's facts.

### Desired end state

- A click on a finding shows the state and the action it is about.
- A map with no block shows no States button.

## Milestone 4: srcly's own viewer is mapped

- **Change: add the block** to `docs/journeys/srcly-ui.yaml`, with screenshots and cites.
- **Change: record what it finds** that the map missed, and update the README and the two skills.

### Desired end state

- Each finding on srcly's viewer is checked against the running app.

## Retire this initiative

The last stack layer moves the lasting facts to `docs/journeys/README.md` and `docs/CODE_MAP.md`, and removes this folder.

## Below the cut line

- Steps of a path that name a state.
- A crawler that drives the app.
- A score for coherence.
- A proposal file that adds states or actions.
- Fixes to srcly's viewer that the findings suggest.
