# Metrics

A metric tells you where to look. It does not say that the code is wrong. This page says how to read one, then defines every metric from srcly's own catalog.

## Which one to use

| Question | Metric |
| --- | --- |
| Which function has the most branches to follow? | Complexity |
| Which function is hardest to read? | Cognitive complexity. It counts nesting too. |
| Where is most of the code? | LOC |
| Which files change most often? | Commits, Churn |
| Which file breaks the most when it changes? | Fan-in, in the **Blast radius** 2×2 |
| Which component does too much? | Component LOC, Hooks |
| Where did checks find something? | Findings, Errors |

One metric is a weak signal. A complex file that nobody edits can wait. A complex file with 40 commits in 90 days cannot. The [2x2 view](../explore/#compare-two-metrics) puts two metrics together.

## How a folder gets its value

Each metric has a rollup:

- **max**: the worst value inside. Complexity 8 on a folder means that its worst function has 8. srcly names that function.
- **sum**: all the values added together, such as LOC.
- **average**: the mean of the values inside.

## Zero or N/A

Zero is a measurement. **N/A** means that srcly has no measurement: the metric does not apply to that file, a tool did not run, or the history is missing. srcly never shows a missing value as zero, never ranks it, and gives the reason where it has one.

## What the colors mean

The treemap stays calm so that the worst code stands out. Red is the hottest 3% of the code by the chosen metric, and yellow is the next 5%. A small value never turns red, even when it is the highest in the folder. The key under the **Color** menu gives the cut-offs.

## Every metric

The ID is the name to use in `--metric` and in the JSON files.

<!-- metrics -->

## 2×2 presets

Use a preset in the app, or with `srcly report --quadrant <preset>`.

<!-- presets -->
