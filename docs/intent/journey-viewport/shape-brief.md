---
title: "Journeys for a whole viewport: shape brief"
slug: "journey-viewport"
phase: shape
status: draft
last_updated: "2026-12-22"
---

# Journeys for a whole viewport: what we are adding

**Outcome:** A map of a dense app says what is on screen in each state, and srcly lists where the screen disagrees with itself, where one gesture means two things, and where an action is missing.

**Primary flow:** Name the panes → write each state as what changed from the last one → `check` and `show` list the findings → open the States view and see them on the screens.

## Feature scope

```text
Viewport layer (an optional block in a map)
├── PLANNED ADDITIONS
│   ├── Panes and states
│   │   ├── Panes: sidebar, main, inspector, overlay, each holding one surface
│   │   ├── A state inherits from another and lists only what changed
│   │   └── What each pane is about: a kind (folder, file) and which one
│   ├── Actions
│   │   ├── Pane, gesture, object, result, and the way back
│   │   └── One control with several results, and what tells them apart
│   ├── Findings, worked out from those facts, never guessed
│   │   ├── Panes disagree; a selection is lost on a view change
│   │   ├── One gesture, two results; no way back
│   │   ├── An action one pane offers on an object and another pane does not
│   │   └── A route no screen on the main route hints at
│   └── States view: each state drawn as its panes, changed panes marked
├── EVALUATE BEFORE COMMITTING
│   └── Steps of a path that name the state they stand in
└── LATER POSSIBILITIES
    └── A crawler that finds the states by driving the app
```

## Behavior

| Situation | Expected result |
| --- | --- |
| A map has no viewport block | Nothing changes: no new rule, tab or hint. |
| Two routes reach one state | Both are listed. Neither is a finding. |
| Panes differ on purpose | The state says why, and the finding is closed with that reason. |

## Example (syntax not settled)

```yaml
viewport:
  panes: {left: Sidebar, main: Main view, right: Inspector}
  states:
    treemap: {shows: {left: explorer, main: treemap, right: inspector}}
    picked: {from: treemap, about: {left: a folder, main: a folder, right: a folder}}
    graph: {from: picked, shows: {main: graph, right: none}, about: {left: none, main: none}}
```

## Decisions and boundaries

**Key decision:** Record facts that a screenshot or the code can prove wrong, and work out the findings. `if_wrong` asked an author to predict the person. This layer asks what the app does.

**Evidence so far:** A 30-second probe of srcly's viewer found three facts the current map does not hold. A sidebar row click selects in Treemap and navigates in Graph (`client/src/App.tsx`, `selectNode`). Opening Graph drops the picked folder. Treemap tiles have a right-click menu and sidebar rows have none: all 6 earlier `hide_file` runs right-clicked a row first, and nothing happened.

**Boundary:** Findings never change a path's odds. srcly does not drive the app.

**First proof:** **Try:** write the layer for srcly's viewer by hand and run a throwaway script for the findings. **Observe:** which findings are true on screen, and which the current map misses. **Decide:** build when at least 5 findings are true and new, and at most 1 in 4 is noise. Otherwise stop.

**Open choices:** what counts as panes that agree, and which view comes first.
