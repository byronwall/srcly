---
title: "Calm color across srcly — implementation plan"
slug: "calm-color"
phase: plan
status: review-ready
last_updated: "2026-12-19"
---

# Calm color across srcly — implementation plan

## Plan at a glance

The plan moves color off the ramp one surface family at a time, and it proves the shared rule before it moves anything big.

Milestone 1 builds the cutoffs and puts the treemap and the sidebar tree on them. Those two sit side by side, so a disagreement shows at once, and a mismatch count over every file proves they agree. Milestone 2 moves the Graph view, which is the largest ramp-tinted surface left. Milestone 3 handles deltas (Changes, Compare), which carry an open product question. Milestone 4 applies the same budget to categorical colors. Milestone 5 deletes the ramp, the trial styles and this plan.

The main pushback: do not copy the Moss ranking into each screen. `artModel.ts` ranks by pixel area inside the paint path. The plan replaces that with value cutoffs from data, so every surface compares numbers from one source. Each milestone is one PR in a `gh stack`, and each leaves a working app: surfaces not yet moved keep the old ramp until milestone 5.

There is no external dependency. The proof is local: unit tests on a fixture tree, then the dev server on srcly's own repo.

## Implementation strategy

- **First proof:** treemap and sidebar chips from one cutoffs object, zero mismatches in four scopes.
- **Primary seam:** `viz/signal/cutoffs.ts` — `buildCutoffs(units, metricId)` returns `{ red, yellow, counts, unit }`; `signalOf(cutoffs, metrics)` returns `"red" | "yellow" | "na" | null`. Surfaces depend only on these two.
- **Fast local loop:** `pnpm exec vitest run src/viz/signal`, then `http://localhost:5173/?repo=%2FUsers%2Fbyronwall%2FProjects%2Fsrcly&art=moss` with `at=` for a scope.
- **Local dependencies:** the srcly repo itself as the test corpus (about 1,580 files, 208 N/A for CCN).
- **Rollout and rollback:** one PR per milestone. A milestone's PR can be reverted alone, because each surface keeps working on the old ramp until it moves.

## Milestone 1: Treemap and sidebar share one rule

This is the cheapest test of the whole shape: two surfaces in view at once, one source.

- **Change — cutoffs module**
  - `viz/signal/cutoffs.ts`: units are files weighted by LOC, or every function by count when the scope is one file. Groups of equal value share a rank. Red is the lowest value whose group ends at or above rank 0.97 with ramp position ≥ 0.5; yellow uses 0.92 and 0.3. These are the Moss numbers today.
  - A unit test on a fixture tree covers four things: ties share a signal; a clean scope has no red; the hottest unit reaches red; inside a file, functions are the units.
- **Change — one scope memo**
  - Build the cutoffs next to the scope state, from the same filtered tree the treemap lays out, for the current color metric.
  - `artModel.ts` reads the cutoffs for tile and frame color. It stops ranking colors itself; pips keep their own ranking for now.
- **Change — chips only when flagged**
  - `metricCellColor` returns the Moss red or yellow from `signalOf`, or nothing. The sidebar tree, Hot Spots and the scope bar follow, because they share it. Folders show a chip when their rolled-up value passes a cutoff.
  - Moss becomes the default style. The legend prints cutoffs as "CCN ≥ 79".
- **Change — agreement check**
  - A dev-only hook writes each file's treemap signal and sidebar signal to the page. A script compares them in the four scopes and prints the mismatch count and the number of files checked.

- **Spike — where the scope state lives**
  - Decision required: the owner of the shared memo (App, Explorer or a store next to `metricsStore`).
  - Evidence to gather: where `at`, the filters and the color metric are read today; whether the sidebar can reach the filtered tree.
  - Fallback: the treemap builds the cutoffs and publishes them in a store signal that the explorer reads.

### Desired end state

- The repo root shows Moss with about 6 red and 16 yellow files, and the sidebar shows chips on exactly those files and their folders.
- Zero mismatches in the repo root, `client/src/components`, `client/src/viz` and `DependencyCanvas.tsx`, with the file count for each.
- No legend shows two bands with the same value.

## Milestone 2: Graph view, tooltips and the inspector

The Graph view tints every box, which makes it the noisiest surface left.

- **Change — Graph boxes**
  - `DependencyCanvas.tsx`: boxes are white unless flagged. A flagged box gets the red or yellow fill and keeps its name. Remove `tintFill` and the ramp bar in the hover card, which becomes a value with a chip when flagged.
  - `DependencyLegend.tsx` uses the shared cutoff legend.
- **Change — single chips**
  - The tooltip, inspector rail dot and Graph content items use `signalOf`.
- Verify: in `client/src/viz/deps`, the flagged Graph boxes are the same files as the flagged treemap tiles (count compared).

### Desired end state

- The Graph view is mostly white, with the same red and yellow files as the treemap in the same scope.
- No `tintFill` or ramp call remains in `viz/deps`.

## Milestone 3: Changes and Compare

Deltas use the same `buildCutoffs`, run over rises.

- **Change — Changes view**
  - `changelens/colors.ts`: `deltaColor` becomes `signalOf` over rise cutoffs. Falls show as text (default) or a mark, per the open decision. Added and deleted keep their outline and hatch.
  - `changelens/Legend.tsx` states the rise cutoffs.
- **Change — Compare treemap**
  - Changed tiles use the scope cutoffs; unchanged tiles stay muted.
- Verify: on a known commit range, the flagged tiles are the largest rises, and a commit with no rise above the floor shows no color.

### Desired end state

- The Changes view colors only notable rises. Every other tile is neutral, with its value as text.

## Milestone 4: Calm budget for categorical color

- **Change — scatter quadrants:** high/high stays red; the other quadrants use ink and gray.
- **Change — capability lenses:** only missing capabilities keep a tint; thin and solid are neutral.
- **Change — flow marks:** marks keep their glyphs; only error and warning kinds keep a hue.
- Verify: screenshot each view before and after, and count colored items on screen.

### Desired end state

- Each categorical view has at most two hues, and each hue means "look here".

## Milestone 5: Retire the ramp, the trial styles and this plan

- **Change — delete the ramp:** `TREEMAP_RAMP`, `rampColor`, `treemapFillColor`, `TREEMAP_GRADIENT`, the gradient legends, and `colors.test.ts` ramp pins. Keep `treemapRampPosition` only if the floor still needs it.
- **Change — delete trial styles:** Current, Classic, Boogie and Print, and the Style picker. Keep the Pattern and Shows pickers.
- **Change — retire this plan:** move the lasting rule (cutoffs, budget, legend wording) into a durable doc and remove `docs/intent/calm-color/`.
- Verify: no import of the ramp helpers remains (`grep`), and the treemap tests and type check pass.

### Desired end state

- One color rule in the codebase, and one look.

## Cross-cutting verification

- Run the agreement check from milestone 1 after each milestone, so a later change cannot split the treemap from the sidebar.

## Open decisions and spikes

- **Improvements in the Changes view.** Decision: text only, or a mark. Evidence: a review of one real commit range in each form. Fallback: text only.
- **Categorical scope.** Decision: include milestone 4 or stop after milestone 3. Evidence: Byron's call. Fallback: stop after milestone 3 and keep categorical colors as they are.

## Below the cut line

- Pips outside the treemap (Graph, sidebar).
- A user setting for the rationing shares.
- Server-computed cutoffs.
- A dark theme.
- Animated color transitions on scope change.
