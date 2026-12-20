---
title: "Calm color across srcly — shape brief"
slug: "calm-color"
phase: shape
status: review-ready
last_updated: "2026-12-19"
---

# Calm color across srcly — shape brief

## Recommendation

Compute one set of **cutoffs** per scope and color metric, and make every surface compare its value against them. A cutoff is a value: "red at CCN ≥ 79, yellow at CCN ≥ 64". It is found once by the Moss rule (rank by LOC share, hottest 3% red and next 5% yellow, each above a floor from the metric catalog). After that, no surface ranks anything. The treemap, sidebar tree, Hot Spots, tooltips, the inspector and the Graph view all ask the same question: is this value at or above a cutoff?

Pushback on the obvious route: do not port `artModel.ts` to each screen. It ranks tiles by pixel area inside the treemap's paint path, so each copy would rank a different population and drift. Turn the rank into numbers once, then share the numbers.

Moss becomes the only look. The other trial styles and the old ramp are removed at the end, after every surface reads the cutoffs.

## Problem and appetite

- **Problem:** The calm rule exists only inside treemap drawing. Every other surface still shades every item on a continuous ramp, so the same file shows a different color, or a color versus none, depending on the screen.
- **Outcome:** One rule decides metric color everywhere. Most of the screen is uncolored, and what is colored is named and explained by the legend.
- **Appetite:** About a week of agent work, as a stack of small PRs, one surface family per PR. No server change.
- **Not in this shape:** New metrics, a dark theme, pips outside the treemap, redesign of categorical palettes beyond a calm budget.

## Core shape

```text
scope node (the `at` path, after treemap filters)
   │  units: files by LOC, or functions by count inside one file
   ▼
cutoffs(metric) ── { red, yellow, na } as values, plus counts for the legend
   │
   ├─ treemap tiles + frame bands        (artModel reads cutoffs)
   ├─ sidebar tree chip, Hot Spots chip   (chip only when flagged)
   ├─ tooltip, inspector, scope bar       (chip only when flagged)
   ├─ Graph boxes                         (white unless flagged)
   └─ legend                              (states the cutoffs)
```

- **Source of truth:** the cutoffs object for the current scope and color metric, built from data, not pixels. Treemap area is LOC, so ranking by LOC matches what the treemap shows.
- **Signal:** `signalOf(cutoffs, value)` returns `red`, `yellow`, `na` or nothing. Surfaces map that to fill, chip or band. They never pick a hue from a value.
- **Changes and Compare:** the same `cutoffs` function, run over deltas instead of values. Only notable rises get red or yellow.
- **Categorical colors** (scatter quadrants, capability lenses, flow marks) are a separate job. They follow the same budget: one or two hues for the states that need attention, neutral for the rest.

## Current fit

- **Reuse:** `treemapRampPosition` and the catalog's `color_domain` for the floor; `metricIsNA`; the art legend; `metricCellColor` as the single seam the sidebar, Hot Spots and scope bar already share; the Moss pigments and pips.
- **Add:** one small module (`viz/signal/cutoffs.ts`) and one scope-level memo that provides the cutoffs to the treemap and the explorer.
- **Avoid or replace:** `TREEMAP_RAMP`, `rampColor`, `treemapFillColor` and the gradient legends; the per-style rationing in `artStyles.ts`; Graph `tintFill`; the diverging `fell`/`rose` scales.

## How to make this go better

- **Share numbers, not rules.** Convert the rank to value cutoffs once. Ties then share a color by construction, the legend can print "≥ 79", and two surfaces agree because one is derived from the other, not copied.
- **Rank from data, not the canvas.** Computing from LOC lets the sidebar and the Graph use the cutoffs without a treemap on screen. It also makes the rule testable on a fixture tree in a unit test.
- **Prove agreement on every file, not on a fixture.** A dev check compares the sidebar chip with the treemap tile for every file in four real scopes and reports the mismatch count. The expected count is zero.
- **Move one surface family per PR, through the existing seams.** `metricCellColor` already feeds three surfaces; replacing it moves them together. The ramp is deleted only in the last PR, so every step leaves a working app.
- **Keep Changes separate.** Deltas have a different meaning and an open product question. Do them after the value surfaces are calm.

## First proof

- **Question:** Do LOC-based cutoffs reproduce the Moss treemap, and can the sidebar match it exactly?
- **Proof:** Build `cutoffs` and switch the treemap and the sidebar tree chip to it, with Moss as the default style.
- **Observe:**
  - At the repo root, `client/src/components`, `client/src/viz` and one file: mismatches between the sidebar chip and the treemap color, counted over every file in each scope.
  - The red and yellow counts in the legend, against today's Moss root counts (6 red, 16 yellow).
- **Pass / fail:** Zero mismatches, and the root counts within 2 of today's, pass. If the counts move more, the treemap's area is not plain LOC (filters or tiny tiles), and the cutoffs must read the same filtered data the treemap lays out.
- **Deliberately excludes:** Graph, Changes, Compare, categorical colors, removal of old styles.

## Rabbit holes and no-gos

- Letting each surface rank its own visible rows. The sidebar would color "worst of the expanded rows", which disagrees with the treemap.
- Tuning rationing per style or per surface. One budget.
- Making categorical palettes look Mondrian. Reduce them; do not redraw them.
- Server changes. The catalog already has the floor values.
- Fixed absolute thresholds only. CCN ≥ 23 alone marks 149 of srcly's files, and inside a file it marks almost nothing. That is too much at the top and too little when zoomed in.

## What still needs your input

1. Should the Changes view mark improvements, or color only what got worse? My default: only what got worse gets color, and improvements show as text ("−12").
2. Are categorical colors in scope? My default: yes, as a last milestone with a calm budget. Only high/high scatter points, missing capabilities and a few flow-mark kinds keep a hue.

## Plan handoff

Prove the cutoffs on the treemap and the sidebar first, with a mismatch count. Then move the Graph, then Changes and Compare, then the categorical budget, then delete the ramp and the trial styles. The rationing shares (3% and 5%) and the floors stay provisional until the first proof shows the root counts.
