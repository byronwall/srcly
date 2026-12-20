---
title: "Calm color across srcly"
slug: "calm-color"
phase: intent
status: review-ready
last_updated: "2026-12-19"
---

# Calm color across srcly

## My read

Byron wants srcly to use color the way the Moss treemap style does, on every screen. The page is calm by default: warm white, black rules, text. Color appears only when a value is worth noticing, and then it is one of two colors: red for the worst, yellow for the next tier. A second variable, when shown, is a count of small black pips, not another hue.

The old heat ramp gave every tile, row and graph box its own shade. That made the screen busy, and the shades carried little meaning: a reader could not tell what "light orange" meant without the legend. The new scheme makes color a mention. If something is colored, it is because it is among the worst in what you are looking at, and it is bad enough in absolute terms to be worth the mention.

"Uniform" means one rule, not one look per screen. The treemap, the sidebar tree, Hot Spots, the Graph view and the Changes view should agree: a file that is red in the treemap is red in the sidebar, and a file that is white in one is white in the other.

## What matters most

- **Calm first.** Most of the screen has no metric color. The ratio Byron liked is the Moss treemap: about 1–2% of files colored at the repo level.
- **Color is a mention.** A colored thing is always worth a look, and the legend says exactly why ("CCN ≥ 79").
- **One rule everywhere.** The same file gets the same color on every surface in the same scope.
- **Text carries the detail.** With color sparse, names and values must be on screen. Colored things are always named.

## The experience you appear to want

You open a repo. The treemap is mostly white with a handful of red and yellow tiles, each with its name and its value. The sidebar tree shows numbers in its metric column and a red or yellow chip only on those same files and on the folders that hold them. You switch to the Graph view: the boxes are white, and the same few files are red or yellow. You zoom into a folder or a file: the scope changes, the cutoffs are recomputed for what you see, and the legend states the new cutoffs. You never see two colors for one value.

## Boundaries

### Must be true

- Equal values get equal colors, on every surface.
- The legend is always visible where metric color is used, and it states the cutoffs as values.
- A clean scope can be all white: the worst of a clean file is not red.
- Colored tiles and boxes carry their name.

### Must be avoided

- A continuous ramp that gives every item its own shade.
- Two hues that mean the same thing on different screens.
- Blue as a metric color. Blue stays for selection and focus.
- Grain, blur or any texture that reads as a rendering error.

## What seems settled

- Moss minimal is the look: warm white field, hairline black rules, red and yellow only.
- Dot count (1–3 corner pips) is the second-variable mark. Dot size, dot density, stripes, corner blocks and frames are rejected as too noisy or too subtle.
- Color is rationed by rank within the current view, with an absolute floor from the metric catalog.
- Inside a file, functions are the ranked unit, and frames that hold functions show their color in their name band.

## Possibilities, not decisions

- The other trial styles (Classic, Boogie, Print) and the old heat map may stay as treemap options or be removed.
- Improvements in the Changes view could get their own mark or stay uncolored.
- Categorical colors (scatter quadrants, capability lenses, flow marks) could follow the same calm budget.
- Pips could appear outside the treemap, for example in the Graph view.

## Current reality that matters

- The old ramp lives in `viz/treemap/utils/colors.ts` and drives the sidebar tree and Hot Spots chips, tooltips, the inspector, Graph box tints, Compare tiles and the Changes view's diverging scale.
- The Moss rule lives in `artModel.ts` and is computed only for treemap tiles, from pixel area. Nothing else can read it.
- Treemap area is LOC, so the same ranking can be computed from data, without the canvas.
- The server sends only domains (`color_domain`, `color_per_file`), not colors. The scheme can change without a server change.
- There is no dark theme to keep in step.

## What still needs your input

1. Should the Changes view mark improvements (a metric that fell), or color only what got worse?
2. Are categorical colors (scatter quadrants, capability lens tints, 13 flow-mark hues) in scope, or only metric color?

## Next step after confirmation

Shape: one shared "cutoffs" rule that every surface reads, proven first on the treemap and the sidebar tree.
