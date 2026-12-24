# Adding a metric

For a metric that flows end to end (analyzer → API → treemap, Hot Spots, explorer), follow these steps.

**1. Backend analysis layer**

- **If the metric is language-generic (from lizard)**: Prefer extending `lizard` usage where possible; otherwise:
  - Add any per-function/file fields to the `FunctionMetrics` / `FileMetrics` dataclasses in `server/app/services/analysis_types.py`.
  - Implement helper(s) on `TreeSitterAnalyzer` in `server/app/services/typescript/typescript_analysis.py` (e.g. `_count_...`) to compute the metric from the tree-sitter AST.
  - Populate the new fields in `TreeSitterAnalyzer.analyze_file` and, if relevant, in `_create_scope_metrics` (per scope). `python/python_analysis.py` is the Python analyzer, with the same `_mark` helper.
  - Next to each increment, call `self._mark("<metric_id>", node, note)` so the code viewer can mark the lines behind the count (`server/app/services/markers.py`). Keep the marker count equal to the metric; `tests/test_markers.py` checks this.
- **If the metric is TS/TSX-specific**: Gate it to TS/TSX in `analyze_single_file` / `TreeSitterAnalyzer` and avoid assuming the fields exist on plain lizard `FileInformation` objects.

**2. Wire into API models and node construction**

- Extend the `Metrics` Pydantic model in `server/app/models.py` with the new field as `int | None = None` (or `float | None`). `None` is N/A: the metric doesn't apply, the file was skipped or failed, or a mean has nothing to average. Never report N/A as 0; a measured zero stays 0.
- In `server/app/services/analysis_types.py`, add the metric id to `MEASURED_FILE_METRICS` (and `MEASURED_SCOPE_METRICS` if measured per scope) for each language whose analyzer computes it. `tree_json.write_file` copies exactly those fields (same name on `file_info` / the scope object) and leaves the rest `None` with an `na_reason`. A field that is not an int, float or string needs a writer in `tree_json.configure`.
- Function counts, means and the max-complexity witness use executable scopes only (`iter_executable_scopes`, `scope_kind`); classes, types, object literals and JSX containers are display scopes.
- A max-type metric whose file value comes from one scope (complexity, `component_*`) names that scope: `complexity_witness`, or an entry in `Metrics.witnesses` (set in `tree_json.write_file`, carried up in `tree_json.folder_metrics`). Set `witness=True` on its catalog entry so the explorer, Hot Spots, tooltip and code viewer show and open it.
- In `tree_json.folder_metrics`, folders sum by default and skip N/A children. Add the id to `_MAX_ROLLUP` or `_MEAN_ROLLUP` when a sum is wrong.

**3. One catalog entry**

- Add a `MetricSpec` to `METRICS` in `server/app/services/metric_catalog.py`: label, `short_label` (≤5 characters; the explorer column header), unit (plural and singular), `group` (drives the grouped picker), `direction`, `aggregation`, a one-line `description` (the picker's hover text), `color_domain` (`[fine, midpoint, attention]`; the midpoint is the floor a value must reach before it can be red, see "Metric color" in `DESIGN.md`), and `weights` for any report profile that should use it. Don't repeat languages or scope: they come from the analyzer tables in step 2.
- `direction` is `higher-worse` for risk; `lower-worse` exists but nothing uses it yet. A count that describes code without saying it needs work (TODOs, exports, imports) is `neutral` in the `Detail` group, with no weights: it is shown and colorable, never ranked. Thresholds for new risk signals are absolute (e.g. comment noise), not relative to the repo. Set `compare="neutral"` for size measures a PR is expected to grow.
- A data-flow metric also sets `check`: `facts` (the check the app runs after each scan) or `render` (the render-path check, on request). The client reads it to offer the right check; it keeps no list of metric ids. Add the id to `FACTS_METRICS` or `RENDER_METRICS` in `analysis_types.py`.
- Nothing else changes. The API serves the catalog (`GET /api/metrics/catalog`); the client loads it before rendering (`client/src/utils/metricsStore.tsx`), so the metric picker, Hot Spots, explorer columns, treemap color and legend, tooltips and the code viewer pick it up. `srcly report --metric`, `srcly hotspots --metric`, the report's profile weights and `metrics.schema.json`, and compare's better/worse table (`compare/diff.COMPARE_METRICS`) all derive from it.
- Refresh the snapshots the client's tests read: `cd server && SRCLY_UPDATE_SNAPSHOTS=1 uv run pytest tests/test_metric_catalog.py tests/test_ranking_parity.py`. `tests/test_metric_catalog.py` fails until every `Metrics` field has exactly one catalog entry.

**4. UX / validation**

- Confirm the metric appears in the **Color** and **Rank by** pickers (Rank by only when it isn't neutral), ranks Hot Spots with its unit and N/A group, and shows in the tooltip and code viewer for the languages that measure it.
- Avoid `// @ts-ignore` / `// @ts-expect-error`; instead, update types so the pipeline is type-safe from API response through to the UI.

## How ranking treats a metric

- Ranking works on one cohort at a time: files or functions, never both mixed.
- A measured zero stays in the denominator. N/A drops out of the ranking and is listed apart.
- The client (`client/src/utils/hotSpotRanking.ts`) and the report (`server/app/services/reporting.py`) must give the same order. `tests/test_ranking_parity.py` checks this. `client/src/utils/hotSpotRanking.test.ts` covers cohorts, zeros, N/A and neutral metrics.
- Treemap areas: a scope with children gets a `(body)` child for its remaining LOC (`client/src/viz/treemap/utils/tree.ts`), so leaf areas add up to the scope.

## What the catalog keeps, and why

Check a new metric against these decisions before you add it.

- Each metric must give its own actionable signal. A metric that mostly repeats another one is cut, not kept as a variant.
- Removed on purpose: the Low Comments penalty (replaced by `comment_noise`), hardcoded and duplicated TSX string counts, and the class, type and import risk weights. Removed metrics get no compatibility layer.
- TODO counts are neutral detail, never risk.
- React and Solid components have their own component-scoped metrics, such as hooks, effects, JSX depth and props.
- Findings come from the project's own `tsc` and `eslint` when present. Otherwise srcly runs `ruff` and its own TypeScript rules. Each finding names its tool.
- Named 2x2 presets use absolute cut-offs, not cut-offs relative to the repo.
- Below the cut line: clones, coverage, CRAP, temporal coupling and trends.
- Keep or cut a metric on decision cases: read each top-ranked case in source and record a verdict. Correlation alone does not decide. `evaluate_metric_portfolio.py` reports support, N/A and zero rates, Spearman correlation and top-10 overlap per language and scope as input to that review.
- Tune defaults with evidence. The October 2026 pilot adjudicated 729 top-10 cases on four repositories, then set the defaults (for example, `comment_noise` flags 1.0 comment line per code line or more). Its method, results and open follow-ups are in `docs/research/metric-pilot-2026-10/README.md`. Rerun a pilot with `server/scripts/evaluate_metric_portfolio.py`.

## Imported quality evidence: out of scope

srcly does not import reports from other analyzers. Byron cancelled this work on 2026-11-12, after the metric overhaul (#73–#79) put it below its cut line. Do not add these without a new decision:

- Cycle and degree findings with original-edge witnesses. The import graph has hub badges and reachability findings, but no cycle quality claims. A cycle claim would need to trace each graph edge back to its source declarations, including type-only, barrel, lazy and unresolved imports.
- Clone families from a CPD or jscpd report.
- Coverage from an lcov or similar report, and CRAP built on it. Coverage that a report does not list would be unknown, not zero.

Typed diagnostics took a different path: findings run the project's own `tsc` and `eslint`, else `ruff` and srcly's TypeScript rules (#78), plus a project's ast-grep rule pack (#361). srcly does not import a diagnostics report.

## Activity metrics

Git activity (`server/app/services/activity.py`) is review context beside source structure. It is not a source metric.

- It gives two metrics: `commit_count` and `churn_lines`. Churn stays a separate metric, because one bulk rewrite gives high churn in a single commit.
- The window is 30 days, 90 days (the default), 1 year or all history. History follows renames to the file's current path.
- No `.git`, a shallow clone, no commits, a git error or a timeout gives N/A with a reason. Source metrics stay as they are. Uncommitted edits add a note only.
- Activity is laid over a finished tree when the tree is served. It is never part of the analysis cache, so a window change does not rerun the analyzers.
- Out of scope: co-change, author scores and remote fetches.
