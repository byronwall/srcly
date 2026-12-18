---
title: "User flow maps — shape brief"
slug: "user-flow-maps"
phase: shape
status: draft
last_updated: "2026-12-15"
---

# User flow maps: what we are adding

**Outcome:** An agent can write one data file that describes an app's surfaces, the moves between them and, optionally, how a named person completes a job today and with a proposed change. Two renderers draw that file: a standalone template shell and srcly.

**Primary flow:** Ask an agent for a map → it writes `<map>.yaml` (graph first, or from one scenario) → open it in the shell or in srcly → add scenarios, a proposed path and screenshots as they become worth it.

## Feature scope

```text
User flow maps
├── PLANNED ADDITIONS
│   ├── One data model, schema v0 (below), shared by both renderers
│   │   ├── Layer 0: surfaces, groups, transitions (today or proposed)
│   │   ├── Layer 1: scenarios: who, question, story, expected values, paths of steps
│   │   ├── Layer 2: proposed paths, proposed surfaces and transitions, gaps, wrong turns
│   │   └── Optional anywhere: screenshots, files, capability IDs, capture hints
│   ├── Track B: general skill with a template shell
│   │   ├── SKILL.md: when to use, authoring rules (verbs, odds as estimates, expected values, wrong turns)
│   │   ├── A render command: map.yaml → static folder (the prototype's viewer, driven by data)
│   │   └── Capture recipe as hints, never required
│   └── Track A: srcly prototype
│       ├── Load maps from the scanned repo; a view that draws the graph and lights a scenario path
│       ├── Link surfaces to capabilities and files
│       └── A freshness check: a linked file changed since the map was stamped
└── LATER POSSIBILITIES
    ├── A list view for repos with many durable maps
    └── Capture automation beyond a recipe
```

## Behavior

| Situation | Expected result |
| --- | --- |
| Map with no scenarios | Graph and surface cards; still useful as "how this app works". |
| Scenario with one path | The path lights on the graph; the step list shows verbs, what the person sees, and odds labeled as estimates. |
| Scenario with today and proposed paths | Side-by-side step counts and odds; proposed surfaces and transitions drawn dashed. |
| No screenshots | Text-only step cards with no empty picture frames. |
| A surface's linked file changed since the map's last stamp (srcly, durable mode) | The check warns that the map needs review; it never edits the map. |
| An app with an in-app agent | The map declares an `agent` modality; paths of that kind sit beside click paths. Neither is required. |

## Example (schema v0, proposed syntax)

```yaml
map: rel-app
title: Rel app surfaces
modalities: [click, agent]          # path kinds this app has; "proposed" is always available
groups: {shared: On every screen, start: Where you land, data: Records}
surfaces:
  home:
    title: Ontology home
    group: start
    controls: [inline Ask box, suggested questions, live map preview]
    files: [client/src/pages/OntologyHome.tsx]   # optional; durable mode
    capability: ontology-home                      # optional; srcly
    shots: [shots/home.webp]                       # optional
  p_search: {title: Find anything (Cmd-K), group: shared, status: proposed}
transitions:
  - {from: home, to: mapview, label: Open Map view}
  - {from: composer, to: p_search, label: Cmd-K, status: proposed}
scenarios:
  - id: first-look
    title: First look at a model I just deployed
    who: The data person who deployed Northwind
    question: What's in here, and is each blank a fact or a broken rule?
    expect:
      - {value: 40 customers, 2 never ordered, where: Customer list, means: Two blanks are by design}
    paths:
      - name: Click through today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: the corner button to open Map view, p: 0.8, why: The preview is small}
      - name: With Find anything
        kind: proposed
        steps:
          - at: p_search
            verbs: [Type]
            do: "'customer' into Cmd-K"
            p: 0.9                                   # a read-in person: uses the app, told about each feature once
            adds: "New screen, with a ⌘K hint in the search box"
            hidden: shortcut                         # optional: shortcut, hover, drag, right-click, unmarked
            told: "⌘K hint in the search box"        # optional: how they learned it, true, or false
            uptake: {aware: 0.5, chooses: 0.6, source: estimate}   # optional: moving to it right after launch
    wrong_turns: [{at: composer, turn: Types 'margin' to find it, cost: Starts a chat}]
```

Stamps for freshness live in a generated sidecar (`<map>.lock.json`, file → content hash), so the YAML stays readable.

## Decisions and boundaries

**Appetite:** Two thin prototypes over one schema, enough to judge whether srcly integration earns its keep. No capture automation, no SDLC links, no assertions on expected values.

**Key decision:** YAML is the canonical source, as for capabilities. The shell's render command turns it into JSON, so the page needs no parser. The verb list ships as a default that a map may extend. Path kinds are modalities the map declares, not a fixed set.

**Capabilities:** My lean: surfaces are their own nodes that reference capability IDs and files, but don't claim LOC. Claiming page files would collide with capabilities' `shared-file` rule. Track A may change the capabilities schema if a thinner layer comes out of it.

**Naming:** "Flows" is taken in srcly by call-graph flows. This brief calls them user flow maps; track A proposes the view's name, for example "Journeys".

**First proof:** **Try:** Track B converts the TASK-0285 Northwind map to schema v0 and renders it through the shell. Track A loads the same file in srcly, plus a graph-only map of srcly's own UI with no screenshots. **Observe:** The shell's render reads like the prototype. The srcly view shows the graph and a lit scenario path. The graph-only map is useful on its own, and an agent writes it in one sitting. **Decide:** If srcly renders the converted map with no schema changes beyond v0, make srcly the main home and keep the shell for throwaway maps. If srcly needs a different model, settle the schema before either track goes further.

**Open choices:** How surfaces relate to capabilities (track A recommends). How many durable maps a repo holds (after both prototypes).
