# Research: SessionGraph and Srcly

## What SessionGraph changes about the problem

[SessionGraph](https://sessiongraph.ai/) starts with the history that Git doesn't carry. Its [source and guide](https://github.com/arvindell/sessiongraph/blob/main/docs/guide.md) describe local indexing, search across harnesses, session forks/children, a time-based graph, changed-file satellites with tool evidence, and evidence-linked recorded commits. It can recover the sequence of work, not just the result at the end. Local MCP/REST search is useful for finding an old thread; it is not evidence that every path or event was captured. The [coverage matrix](https://github.com/arvindell/sessiongraph/blob/main/docs/import-coverage.md) distinguishes completed Codex patches, Claude Code successful edits with partial coverage, and sources with no confirmed file extraction. Its recorded commit index requires correlated successful execution with repository context; a session starting at a SHA is not evidence it created that commit.

The [HN Offline discussion](https://hn.byroni.us/story/50671651) ([original HN](https://news.ycombinator.com/item?id=50671651)) makes a good design test:

- [What do sessions add after the work is done?](https://news.ycombinator.com/item?id=50673798) Code, docs, and commits should still carry durable decisions. Activity earns its space by surfacing uncommitted or reverted attempts, repeated revisits, and parallel edits, then getting the reviewer back to those artifacts.
- [What do the distances and edges mean?](https://news.ycombinator.com/item?id=50675760) SessionGraph's 3D overview invited confusion about layout semantics. Keep Srcly's stable map and add a directly labeled legend. Do not invent a layout dimension for agent proximity or make people interpret a new constellation.
- [Where did the agent get stuck repeatedly?](https://news.ycombinator.com/item?id=50674188) History can improve the next run. In Srcly, start with repeat edits on one path and an inspectable receipt, not a claim that churn is a problem.
- [Missing histories and custom roots](https://news.ycombinator.com/item?id=50672807) are real. The author reported adding custom source folders and [fixing an OpenCode import miss](https://news.ycombinator.com/item?id=50673210). Display the coverage of the chosen input separately from “no activity.” No public profiles, transcripts, or peer comparisons are needed.

## What Srcly already has

Checked against [main at `77dc8cf`](https://github.com/byronwall/srcly/commit/77dc8cfb6bb26f5190ea7204a3b663216a963306).

| Reuse | What it establishes; what it doesn't |
| --- | --- |
| [`Treemap.tsx`](../../../client/src/components/Treemap.tsx), [`TreemapCanvas.tsx`](../../../client/src/viz/treemap/components/TreemapCanvas.tsx), [toolbar slot](../../../client/src/viz/viewToolbar.tsx) | Current filtered tree → D3 rectangles sized by LOC → Canvas fill, labels, hit testing, selection and linked hover. Add a visual channel at paint time; don't re-run packing, make Canvas children out of DOM nodes, or reuse the focus ring as activity. The toolbar already has a view-scoped slot. Hover card, selected tile and keyboard access need the same readable evidence, not just paint. |
| [Git activity](../../../server/app/services/activity.py) | Git numstat counters for files/folders and a post-scan overlay pattern. It doesn't say who edited or read a file. Don't repurpose the existing Commits or Churn metric as agent attribution. |
| [Change Lens](../../../docs/CODE_MAP.md#change-lens-viewchanges-srcly-changes) and [#397](https://github.com/byronwall/srcly/issues/397) | Already has Branch / 24h / 7d / Custom, Touched vs Net, Only edits vs In repo, matched chunks and revision-bound hunks. Reuse its resolved selection and exact evidence links. Time filtering or packing only changed chunks belongs there; importing agent evidence should not create a second Git diff pipeline. |
| [Location model](../../../client/src/navigation/location.ts) and [scan node contract](../../../server/app/models.py) | Normal Treemap/Graph share a place. Retain folder zoom, keyboard selection and source Back behavior. Join activity to the scan tree by canonical repo-relative file identity; scope paths append `::` identifiers and are not file paths. |

## Git colors on main: what already exists

- **Color → Activity → Commits / Churn** already fills the treemap by the number of non-merge commits touching files or the lines added plus removed in those commits. The shared window defaults to 90 days and also offers 30 days, one year and all history. Both count toward the selected history, not time since its latest touch. [Metric catalog](../../../server/app/services/metric_catalog.py) · [Color picker](../../../client/src/components/MetricPicker.tsx)
- The treemap hover text **edited … ago** reads `last_modified` from the scan's filesystem `st_mtime`; folders roll up the maximum child mtime. A fresh checkout can make old code look recently edited by this measure. It is not a color option or a Git timestamp. [File scan](../../../server/app/services/analysis.py) · [Tooltip](../../../client/src/viz/treemap/hooks/useTreemapTooltip.ts)
- The existing Code Modal lists recent Git commits for one path. Reuse its evidence entry point where possible, but its return date is author date and its query is on current HEAD; a new last-touch color needs the same resolved ref, SHA, and committer time for both fill and receipt. Do not issue one Git log per tile. Extend the bounded, cached Git activity path or a companion read in that service, independently of the AST scan and the agent input. [Git activity and recent commits](../../../server/app/services/activity.py)

## Mockups and capture notes

[Existing treemap](baseline.png) · [A Footprint](a-footprint.png) · [B Focus](b-focus.png) · [C Replay](c-replay.png) · [D Review](d-review.png)

A–D are the agent activity concepts; the Git freshness layer was added to the scope after these captures and is not pictured. A–D use the running Srcly HTML and Canvas over the same real repo view (public Srcly checkout, `client/src`), with isolated visual overlays anchored to rectangles from the running renderer. Only the overlay controls, marks, events, and historical metric deltas are mocked. The scan target was a separate clean checkout. A temporary renderer hook exported its visible tile geometry for positioning and verification, then was left out of the PR. Browser checks compared the same rectangles before and after each overlay. No agent history was accessed or published. These are visual decisions, not a shipped or tested feature.
