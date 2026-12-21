---
title: "Findings as a first-class surface — shape brief"
slug: "findings-surface"
phase: shape
status: draft
last_updated: "2026-12-20"
---

# Findings as a first-class surface — shape brief

## Recommendation

Add a **Findings** view tab beside Treemap and Graph. It is a ranked reader of findings, not of files. The server already ranks every finding for the CLI and the report (`listing.ranked`). One new route returns those rows for the scope in view, with a status for each check. The client draws them and does not rank again. The Explorer tree sets the scope, rule and stakes filters narrow the list, and a row opens the code view at its line.

Rule findings come first because every scan already computes them (202 on plan-viewer). Data flow findings join second through a small adapter into the same row. Until a repo has data flow results, they show as "not checked". This is where route-free findings land. Capability diagnostics, journey problems and mutation survivors stay in their own views for now.

One pushback: the tree's folder counts must change before this ships. Today a finding with several sites counts on each file it names. plan-viewer's root then says 219 while the real total is 202. Two numbers on screen that disagree break the "true counts" rule. Folders should count each finding once.

## Problem and appetite

- **Problem:** srcly computes located, named findings on every scan, but the UI shows them only inside one file's code view. Everywhere else it shows a count. Nobody can read them across the repo.
- **Outcome:** Byron opens one tab and reads every finding for the scope, ranked, with full messages and true counts. He narrows by rule, stakes or folder, and opens the code at the line in one click.
- **Appetite:** a small capability, about four stacked PRs. The first PR must show real findings in the browser.
- **Not in this shape:** triage state, `srcly fix` from the UI, capability and journey problems, mutation, and hot spots as findings.

## Core shape

```text
FindingsResult (scan job, cached)          saved data flow signals (per root)
        │                                          │ adapter → same row
        └──────────► listing.ranked rows ◄─────────┘
                           │  GET /api/findings?path=<root>&at=<folder>
                           ▼
       Findings view: summary line · rule list · ranked rows
                           │ row click
                           ▼
              code view at file@line (existing `code=`)
```

**The row.** It is the existing `listing.ranked` dict: path, line, column, rule, severity, tool, message, confidence, why, stakes, pushed_down. Two fields are added. `source` says where the row came from (`checks` or `dataflow`). `sites` lists the other `file:line` places the finding names. The server makes rows and ranks them. The client keeps no ranking of its own. One TypeScript type mirrors the route's row, and `FileFindings` uses the same type.

**Scope and counting.** One server function decides whether a finding is inside a folder: its own file or any site is under the folder. A finding counts once. The route uses this function for the view, and the tree overlay uses it for folder `finding_count`. One rule serves both, so the treemap, Hot Spots and the Findings view cannot disagree. A file keeps its own count as today. While a rule is picked, the tree's finding column counts that rule, so the folder where it clusters is the top of a sorted column.

**Status.** The route returns each check with its outcome (`ran`, `partial`, `failed`, `skipped`, `not checked`). The rule list shows a check that did not run by name. A missing source never reads as 0.

**The view.**

- **Tab:** the view switch shows the total, "Findings 202", so the tab says what it holds before a click.
- **Toolbar:** one summary line, for example "202 findings · 11 checks ran · data flow not checked". The checks popover lists each check and its outcome.
- **Rule list (left column):** rules grouped under small-caps Bug, Dead and Style headers. Each row shows the rule, a count and a thin bar. Clicking a rule filters the list, and the counts stay true for the filters set. This is the summary that keeps 91 `await-in-loop` rows from burying 16 `silent-catch-effect` bugs.
- **Ranked list (main column):** one row per finding. A stakes dot sits on the left rail. The title is the full message. One muted meta line shows `rule · file:line · tool`, with "low confidence" when it applies. About 50 rows, then "Show N more". A hover card holds `why`, the other sites and "has a fix".
- **Row click:** opens the code view over the list at `file@line`, with the row kept selected. Esc returns to the same scroll position.
- **URL:** `view=findings&at=<folder>&frule=<rule>&fstakes=<bug|dead|style>` plus the existing `code=`. A refresh keeps everything.

**Entry points.** "N findings" in the 2×2 list, in Hot Spots and in the file panel links to the view, scoped to that file. A file's findings also move above the metrics in its code view (option 1 from the brainstorm, done inside this work).

## Current fit

- **Reuse:**
  - `Finding`, `FindingsResult`, `listing.ranked`, `stakes.rank_key`, and the per-rule `RuleStatus` from `listing.build`.
  - The view registration in `location.ts`, `ViewTabs.tsx` and `Treemap.tsx`.
  - `RightPanel` and `ViewTools`, the code view's `code=file@line`, and Hot Spots' paging pattern.
- **Add:**
  - One route.
  - One scope function shared with the overlay.
  - A `stakes` entry for each data flow rule.
  - The Findings view, its URL params, and one row type that `FileFindings` shares.
- **Avoid or replace:**
  - A client-side ranking or finding model.
  - Folder sums that count one finding several times.
  - Calling the report's per-file triage queue "findings" in the UI.

## How to make this go better

- **Ship the reader on data that already exists.** Rule findings are on every scan, so the first slice needs no engine, no new job and no report run. Data flow comes second, after the view proves useful.
- **Let the server rank, and keep the client dumb.** The route returns rows in `listing.ranked` order, so the UI, `srcly findings` and the report agree by construction. The client only filters, and filters do not change order.
- **Derive every count from one scoping function.** The overlay's folder counts and the view's counts call the same function. The proof compares them on every folder of real repos, not on a fixture.
- **Prove counts at product scope before polish.** For every folder of plan-viewer and srcly, the view's count must equal the tree's count. The view's total must equal `/api/scans/{id}/findings`. Byron's rules make a wrong count a defect.
- **Make data flow one adapter, not a redesign.** `DataflowFinding` already has rule, file, line and message. One function maps it into the row. Route-free data flow then only adds rows, and the view needs no change.
- **Keep the tab removable.** The view is one entry in `VIEWS` and one route. Taking it out leaves every other view as it is today.

## First proof

- **Question:** Does one ranked, rule-grouped list make plan-viewer's 202 findings readable, or is it noise?
- **Proof:** the route plus a bare Findings view on plan-viewer, with the rule list, ranked rows and row-to-code. There is no hover card, entry-point link or data flow yet.
- **Observe:** Byron reads the top 20 and uses the rule list to reach `silent-catch-effect`. The view's total and per-rule counts match `GET /api/scans/{id}/findings` and `srcly findings --summary --format json` on the same root.
- **Pass / fail:** pass if Byron can find and open a bug-stakes finding in under 10 seconds from the tab, and every count matches. Fail if the ranked list still reads as noise. Then the rule list becomes the primary list (grouped by rule, findings under each), and the plan changes before the next slice.
- **Deliberately excludes:** data flow, entry-point links, hover cards, the overlay count fix, and capabilities or journeys.

## Rabbit holes and no-gos

- **Large repos.** A big repo (visual-notes) may have thousands of findings. Page on the client from one response. Measure the response size on visual-notes before adding server paging.
- **Stable finding ids for triage.** A finding moves when the code above it changes. Leave this out until triage is asked for. The selected row rides on `code=file@line`.
- **Merging capability and journey problems now.** They describe map files, not code, and already have views with true counts.
- **Running data flow signals from the view.** They take minutes on large apps. M3 puts a Run button on the not-checked row, through the existing check runner (`POST /api/scans/{id}/checks`). It never starts a run by itself.
- **No:** a second ranking in the client, a 0 for a check that did not run, or inline row expansion that pushes the list.

## Serious alternative

A third sidebar mode (Tree · Hot Spots · Findings) keeps the treemap in view while reading. It loses on width: about 370px cannot show full messages, a rule list and filters without tall wrapped rows. If Byron mostly reads findings while looking at structure, the sidebar list can reuse the same route later.

## What still needs your input

- Should complexity hot spots also be findings in this list? The default is no: they stay in Hot Spots.
- Is triage state (dismiss, "not a bug") wanted in the first release? The default is no.

## Plan handoff

Prove the reader first: route, view and counts on plan-viewer. Next comes the shared scoping function and the folder-count fix, proven on every folder. Then data flow through one adapter, then entry points and polish. The layout of the rule list, and whether the list groups by rule, stay open until Byron has read the first slice.
