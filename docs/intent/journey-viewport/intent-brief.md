---
title: "Journeys for a whole viewport"
slug: "journey-viewport"
phase: intent
status: current
last_updated: "2026-12-22"
---

# Journeys for a whole viewport

## My read

A journeys map puts each step on one surface, so it reads as if the page changes at each click. In a dense app the shell stays. A sidebar, a main view, an inspector and overlays are on screen together, and a click changes some of them. The map cannot say what is on screen, whether the parts agree, or what one control does in each state.

Byron wants a map of a working dense app to answer three questions at any moment. What is on screen now? Do the parts say the same thing? Can the person pick the right next action, and get back if it was the wrong one? A good answer shows where a context menu, a key or a command palette that knows the selection belongs.

Source: Byron's voice note [Viewport Flow Mapping](https://notes.apps.byroni.us/docs/cmxz1twwd0000li1s6p28o847), 2026-12-22.

## What matters most

- Describe the whole screen: which panes are visible, and what each one is about.
- State has levels. The shell stays, and a selection changes parts of it.
- Find real problems in a real app. More fields that hold guesses do not help.

## The behavior you appear to want

- Name the moments when two visible panes show different states.
- Show a mode change: the same content in another place, drawn another way.
- List what one control can do, and what tells the person which one they will get.
- Say whether a person who uses only the main route meets the faster ones.
- Say how a person gets back from a view change or a jump.

## Boundaries

### Must be true

- Several routes to one place are intended. They are never a fault by themselves.
- A simple page-by-page app needs none of this, and its map does not change.
- The layer describes a working app, with real screenshots.

### Must be avoided

- A dedicated control judged as not needed because another control could hold its functions. That is how a review argued against a Command-K menu.
- `if_wrong` or `actions` again under new names. Both failed their test ([fields-test.md](../../../eval/journeys/fields-test.md)).

## What seems settled

- The layer is optional and advanced. It comes after a base map exists.
- It is proved on Byron's own apps, first on srcly's viewer.

## Possibilities, not decisions

- A drawing like [Fuzz Map](https://fuzzmap.pages.dev): each state is a node, and each input is an edge. This is the product Byron recalled.
- A figure for the odds of a surprise and of a clean recovery.

## Current reality that matters

- `global: true`, `part_of`, `shots`, `hidden`, `told` and `wrong_turns` exist. None says what is on screen together.
- None of the four changes that [findings.md](../../../eval/journeys/findings.md) lists for srcly is on main.
- Agents rarely report a surprise, even when they fail. In 240 runs, failed runs judged 227 of 235 actions "as expected". A driver's own report cannot measure surprise.

## What still needs your input

The questions are in the shape brief, under Open choices.

## Next step after confirmation

Build the shape, starting with the proof on srcly's own viewer.
