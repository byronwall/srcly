---
title: "Findings as a first-class surface — implementation plan"
slug: "findings-surface"
phase: plan
status: draft
last_updated: "2026-12-20"
---

# Findings as a first-class surface — implementation plan

## Plan at a glance

Four stacked PRs. Each one leaves srcly working and shows something new in the browser.

1. **Read the findings.** A route returns the server's ranked rows, and a bare Findings tab draws them with a rule list and row-to-code. It uses only rule findings, which every scan already computes. This slice answers the one question that could change the shape: is a ranked, rule-grouped list readable?
2. **One count everywhere.** One scoping function counts a finding once per folder. The tree overlay and the route both use it. Then plan-viewer's root says 202 everywhere, not 219 in the tree and 202 in the view.
3. **Data flow in the same list.** One adapter maps saved data flow signals into the same row, with a named "not checked" state. Route-free data-flow findings then arrive with no UI change.
4. **Reach it from everywhere.** Counts elsewhere link into the view. The code view shows a file's findings first, with the same row. This slice adds hover cards and the taste checks.

The pushback is in the order. The overlay count fix (M2) is a real behavior change to the treemap's Findings metric. It comes right after the reader proves useful, and before data flow adds a second source that would double the drift.

## Implementation strategy

- **First proof:** plan-viewer's 202 findings in a Findings tab, ranked, filterable by rule, opening the code at the line.
- **Primary seam:** `GET /api/findings?path=<root>&at=<folder|file>`. It returns `{status, reason, total, checks[], rules[], rows[]}`. The rows are `listing.ranked` rows plus `source` and `sites`. Every source enters through this route, and the client never ranks.
- **Fast local loop:** `preview_start srcly-api` then `srcly-client`, opened on `?repo=<fixture or plan-viewer>&view=findings`. Run `cd server && uv run pytest tests/test_findings_route.py` and `cd client && pnpm e2e -g findings`.
- **Local dependencies:** a small fixture repo built by a `server/tests/fixtures/` script, like `change_lens_repo.py`. It holds one finding per stakes level, and one duplicate helper with sites in two folders. Data flow uses constructed `Signals` in tests. It never uses a live engine.
- **Live confirmation:** plan-viewer (202 findings) and srcly itself in the browser. Measure visual-notes once for response size.
- **Rollout and rollback:** the tab is one `VIEWS` entry and one router. Removing both restores today's UI. M2's count change is one function in `overlay.apply_to_tree`.

### Material dependency proof strategy

The data flow engine is the only difficult dependency, and only for M3. Signals take minutes on large apps and are saved per root.

```text
constructed Signals in pytest (deterministic, includes a stale generation)
    → saved signals from `srcly report --dataflow` on engine/examples/value-flow-basics
    → route-free data-flow signals on a repo without file routes (confirm only)
```

M1 and M2 do not touch the engine.

## Milestone 1: Read plan-viewer's findings in one tab

This is the fastest proof that can change the shape. If the ranked list reads as noise, the main column becomes rule groups before anything else is built. It deliberately leaves out data flow, entry-point links, hover cards and the count fix.

- **Change — server route `GET /api/scans/{id}/findings/rows?at=`, in `routers/scans.py`**
  - Read the scan's own job (`ScanJob.findings_result()`), not `findings.manager.latest(root)`: during a rescan, `latest` and `for_file` can answer for another job. While it runs, return `status: running`. With no job, return `na` and a reason.
  - Rows are `listing.ranked` rows plus `id` (the finding's index in the scan's result, so two findings on one line differ), `source: "checks"`, the message with its line breaks kept, `has_safe_fix` (a fix and `high` confidence, as `fixes.plan` decides), and `sites` (every other place, relative, with each line).
  - Each row also has `open`: the place a click opens. It is the finding's own line when that is in scope, else its first site under `at`. A row whose file is outside the scan root has no `open`, and the view shows it without a jump.
  - Scope by path components (`Path.is_relative_to`), never a string prefix: `app-old` is not under `app`.
  - The total is the findings found. A check that did not run, or ran without some files or rules, is named in `checks` and `not_checked` beside it. It never changes the total, and the total never reads as complete while one is named.
  - `rules` has one entry per rule and stakes level: an `import-cycle` that reads a `const` at load time is `bug` while the rule is `style`, so the rule shows in both groups with its own count in each. Each entry carries its `RuleStatus` from `listing.build`, which needs the planned tools (`runner.plan_tools`), not only `ToolRun.summary()`.
  - Verify: one test, `tests/test_findings_route.py`, on a fixture with a two-folder duplicate helper, a sibling folder whose name starts with another's (`app`, `app-old`), and a failed tool. Rows are in `listing.ranked` order, the total equals `len(result.findings)`, and a failed tool is named, never 0.
- **Change — `view=findings` in the client**
  - Add `findings` to `View` and `parseLocation` (`navigation/location.ts`), an entry in `VIEWS` (`ViewTabs.tsx`), and a lazy branch in `Treemap.tsx`. The view lives in `client/src/viz/findings/`.
  - The tab carries the total, `Findings 202`, so the view switch says what the tab holds before a click. The journeys walk puts awareness of a new tab at about 60%, and the count is the cheapest way to raise it.
  - The toolbar (`ViewTools`) holds the summary line, for example "202 findings · 11 checks ran", and a checks popover.
  - The left column holds the rule list: groups under Bug, Dead and Style, each row with rule, count and bar. A click sets `frule`, and `fstakes` filters a group.
  - The main column holds the ranked rows: a stakes dot, the full message, and a meta line `rule · file:line · tool`. It shows 50 rows, then "Show N more". Counts are computed from the filtered rows.
  - A row click sets `code=<open.path>@<open.line>` and `frow=<id>`, so the existing code view opens over the list, and the row stays selected after it closes. Each row lists its other sites as links, reachable by keyboard.
  - The view refetches when the scan's findings status leaves `running` (`scanStore.ts` `pollFindings`), so it never stays on "running".
  - Verify: `client/e2e/findings.spec.ts` on the fixture. Select by `data-rule` and `data-finding`. Check that the rule filter count equals the rows shown and that a row click sets `code=`.
- **Spike — response size on a big repo**
  - Decision required: send all rows in one response, or page on the server.
  - Evidence to gather: the route's gzipped size and time on visual-notes. Run it once and keep only one big-repo process at a time.
  - Fallback: `limit` and `offset` on the route, with `rules` counts still computed over all rows.

### Desired end state

- `?repo=<plan-viewer checkout>&view=findings` shows 202 findings. The rule list shows `await-in-loop 91` under Style and `silent-catch-effect 16` under Bug.
- The view's total equals `GET /api/scans/{id}/findings` `finding_count`. Its rows equal `srcly findings --all --format json` for the same root, row for row, leaving out `untested-property-target`: only `srcly findings` runs that rule, and its text output is capped and balanced (`stakes.act_first`), so compare the JSON.
- Byron opens a bug-stakes finding's code from the tab in one click, and says whether the ranked list or rule groups should lead.

## Milestone 2: One count everywhere

The Findings view and the treemap must not show two totals for the same folder. Today a finding counts on each file it names. Folders sum those, so plan-viewer's root reads 219 against 202.

- **Change — one scoping function in `services/findings/`**
  - `in_scope(finding, folder)` is true when its own file or any site is under the folder, by path components. The route's `at` and `overlay.apply_to_tree`'s folder rollup both use it. Folders count each finding once. A file keeps its count, including findings that name it as a site.
  - Keep the rollup one walk: for each finding, collect the set of its files' ancestor folders once, then add 1 to each. Never test every finding against every folder. Time the overlay on visual-notes before and after.
  - A file still reads N/A when a checker that covers it failed, even if another found something there. The folder sums only measured files, as today.
  - Behavior change to report: folder `finding_count` and `error_count` drop where findings have sites. The treemap's Findings color and folder rows in the Explorer move with them. Link issue #1060, whose report-column problem is close to this one.
  - Verify: extend `tests/test_findings_route.py` with the fixture's two-folder duplicate helper. It counts once in each folder and once at the root.
- **Change — a picked rule drives the tree's counts**
  - While `frule` is set, the Explorer shows a finding column for that rule (reserved, so the visible-column limit in `Explorer.tsx` cannot hide it), counted through the same `in_scope`, and its header names the rule. "Which folder has most await-in-loop" becomes a sorted column, not a click per folder. The sort orders siblings, as the tree sorts today.
  - Verify: on plan-viewer with `frule=await-in-loop`, the root reads 91 and the folder counts match the route's `total` with `at` at each folder.
- **Change — product-scope count check**
  - Run a small script against a running API. For every folder in the tree, compare the route's `total` at that folder with the tree's `finding_count` for that folder. Do this for plan-viewer and srcly. Record how many folders were checked and how many differ (must be 0) in the PR.

### Desired end state

- plan-viewer's root reads 202 in the treemap, in Explorer and in the Findings view.
- Every folder of plan-viewer and srcly agrees between the tree and the view. The PR states the number of folders checked.

## Milestone 3: Data flow findings in the same list

Data flow findings are the source that will grow (route-free data flow). They must arrive as rows, not as a new UI.

- **Change — adapter in `services/dataflow/signals.py`**
  - Map each saved `DataflowFinding` (rule, file, line, column, endLine, message) to a row with `source: "dataflow"`, `tool: "data flow"` and severity `warning`.
  - Add the four rules to `stakes.RULES`. The proposed levels are `impossible-defense` as dead, and `repeated-fork`, `context-relay` and `broad-prop-bundle` as style. Confirm or change them in review.
  - Merge the rows into the route before the one `rank_key` sort.
- **Change — named state for a source with no results**
  - Read `signals.snapshot(root, fingerprint)`. With none saved, return a check `data flow · not checked`. With one from older source, hide its rows and show the snapshot's reason.
  - Data flow has its own subtotal beside the checks' total, so a data flow run never makes the scan's count look different.
  - The rule list shows that state. It never shows 0.
  - Verify: pytest with constructed `Signals` for ok, none and stale.
- **Change — run the signal rules from the view**
  - The render-path check (`dataflow_checks._run`, kind `render`) already runs and saves the signal rules (`signals.collect`). The not-checked row gets a Run button that starts that check through `POST /api/scans/{id}/checks`, with the same confirmation, progress, cancel and Retry as `DataflowChecks.tsx`. When the run ends, the view refetches. The CLI command stays named beside it.
  - Verify: the e2e spec clicks Run and confirms with the fake engine.
- **Change — confirm with real saved signals**
  - Run `srcly report --dataflow` on `engine/examples/value-flow-basics` and open the view. When data flow works without routes, open one repo without file routes and confirm its findings appear with no client change.

### Desired end state

- A repo with saved signals shows data flow findings ranked among rule findings, filterable by rule.
- A repo without them shows "data flow · not checked" with a Run button and the command.
- Route-free data-flow findings need no Findings-view change.

## Milestone 4: Reach it from everywhere

The reader is proven. Now every count in srcly leads to it, and the screen meets Byron's rules.

- **Change — entry points**
  - "N findings" in the 2×2 list (`QuadrantPanel.tsx`), Hot Spots rows ranked by Findings, and the file panel link to `view=findings&at=<file>`.
  - Fix `view=treemap&preset=findings`. Today it silently shows a complexity treemap. Either route it to the 2×2 view or drop the param.
- **Change — one row component**
  - The code view's `FileFindings.tsx` uses the Findings view's row and the route's type. It moves above the metric rows in `MetricsSidebar.tsx`, and messages are no longer cut to two lines. It refetches when the scan's findings status leaves `running`: today it reads once per path and stays on "running".
  - The hover card on a row holds `why`, the other sites as links, and "has a safe fix".
- **Change — taste checks**
  - Record `getBoundingClientRect()` of toolbar controls, the rule list and the first row. Then toggle each filter and open and close the code view. No move over 0.5px is allowed.
  - Measure click-to-paint on a row (target about 100ms).
  - Test 0, 1, 51 and 1,000+ findings, and the longest message, through a URL fixture toggle.
  - Update the `docs/CODE_MAP.md` findings rows.
  - Run the full `pnpm e2e` once, and attach before and after screenshots to the PR.

### Desired end state

- From the 2×2, Hot Spots, the file panel or a code view, one click reaches the same findings, drawn the same way.
- The layout-shift check and the 100ms click pass with real data.

## Journeys check

The findings jobs are walked in `docs/journeys/srcly-ui.yaml` (scenarios `fix_worst_finding`, `count_rule`, `file_findings`, `dataflow_findings`, `dismiss_false_positive`). Each milestone is a proposal in `docs/journeys/srcly-ui/findings-*.yaml`. Recompute the odds with `cd server && uv run srcly journeys show .. --map docs/journeys/srcly-ui.yaml`. The odds are estimates written from the code, not measurements.

## Open decisions and spikes

- **Ranked list or rule groups first.** The decision is made after Byron reads M1. Evidence: his use of the M1 view on plan-viewer. Fallback: rule groups with findings under each, using the same rows and counts.
- **Data flow stakes levels.** Decision: dead or style for each of the four rules. Evidence: read 20 real signals per rule on value-flow-basics and one route-free repo. Fallback: all style, which ranks them below bugs and dead code.
- **Big-repo response.** See the M1 spike.

## Below the cut line

- Triage state (dismiss, accept, "not a bug") and stable finding ids.
- Running `srcly fix` from the UI.
- Capability diagnostics, journey problems and mutation survivors as sources.
- Hot spots or quadrants as findings.
- A treemap lens colored by stakes, and a sidebar Findings mode.
- Server-side paging, unless the M1 spike needs it.
