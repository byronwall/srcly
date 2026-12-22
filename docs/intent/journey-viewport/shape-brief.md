---
title: "Journeys for a whole viewport: shape brief"
slug: "journey-viewport"
phase: shape
status: current
last_updated: "2026-12-22"
---

# Journeys for a whole viewport: what we are adding

**Outcome:** A map of a dense app says what is on screen in each state. Srcly then lists where the screen disagrees with itself, where one gesture means two things, and where an action is missing.

**Primary flow:** Name the panes → write each state as what changed from the last one → `check` and `show` list the findings → open the States view and see them on the screens.

## Feature scope

```text
Viewport layer (an optional block in a map)
├── PLANNED ADDITIONS
│   ├── Panes and states
│   │   ├── Panes: sidebar, main, inspector, overlay, each holding one surface
│   │   ├── A state inherits from another and lists only what changed
│   │   └── What is picked, and what each pane shows as picked
│   ├── Actions
│   │   ├── Pane, object, gesture, result, and the way back
│   │   ├── Where the screen hints at it, and whether it uses the pick
│   │   └── One control with several results, and what tells them apart
│   ├── Findings, worked out from those facts, never guessed
│   │   ├── The main view does not mark the pick, or two panes show different picks
│   │   ├── The pick is lost on a view change; no way back
│   │   ├── One gesture, two results; one result the person cannot foresee
│   │   ├── A gesture that works in one pane and does nothing in another
│   │   └── An action no screen hints at
│   ├── Routes: every way to one result, compared on facts
│   ├── States view: each state drawn as its panes, findings on the states
│   └── A path walked as a power user, compared apart from the regular path
└── LATER POSSIBILITIES
    ├── Steps of a path that name the state they stand in
    └── A crawler that finds the states by driving the app
```

## Behavior

| Situation | Expected result |
| --- | --- |
| A map has no `viewport` block | Nothing changes: no new rule, tab or hint. |
| Several routes reach one state | All are listed. None is a finding. |
| The map leaves a fact out | Srcly lists it as not said. It is not a finding. |
| Panes differ on purpose | `meant` gives the reason, and the finding moves to the intended list. |
| A proposal helps power users only | The decision says so. The regular odds do not change. |

## Example

```yaml
viewport:
  panes:
    left: {title: Sidebar, at: left}
    main: {title: Main view, at: main}
  states:
    treemap: {title: Treemap, shows: {left: explorer, main: treemap}}
    picked: {title: Folder picked, from: treemap, pick: a folder, about: {left: a folder, main: a folder}}
    graph: {title: Import graph, from: treemap, shows: {main: graph}}
  actions:
    - {in: explorer, when: [treemap, picked], object: a folder, do: click, does: Picks it, to: picked, back: Esc}
    - {in: explorer, when: [graph], object: a folder, do: click, does: Goes into it, to: graph, back: Back}
```

Srcly reports `two-results`: a click on a folder in the sidebar picks it in Treemap and goes into it in Import graph.

## Decisions and boundaries

**Facts, not predictions.** Each field is something a screenshot or the code can prove wrong. `if_wrong` asked an author to predict the person, and it failed its test.

**Byron's answers, 2026-12-22:**

- Surprise and recovery are facts with no percentage.
- The main view must mark the pick. A main view that marks nothing is a finding.
- The first view is a state map, like Fuzz Map.
- Each job can be walked twice: for a regular user, and for a power user who knows the shortcuts.

**Boundary:** Findings never change a path's odds. Srcly does not drive the app. No finding says that a control is not needed.

**First proof:** passed 2026-12-22. **Try:** a hand-written block for srcly's viewer and a throwaway script. **Observe:** 12 findings, of which 10 are true on screen and at least 8 are not in the current map. **Decide:** the rule asked for 5 true and new findings and at most 1 in 4 noise, so the build goes ahead. Both noisy findings came from the one-pane rule reading a missing action as a fact. The rules now use only what the map says. What it leaves out is listed as not said.
