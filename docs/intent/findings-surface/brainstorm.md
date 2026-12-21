---
title: "Findings as a first-class surface — contrasting approaches"
slug: "findings-surface"
phase: brainstorm
status: draft
last_updated: "2026-12-20"
---

# Findings as a first-class surface — contrasting approaches

Every option serves the same intent. One place lists every finding for the scope in view. It ranks them and gives true counts, shows each message in full, and opens the code at the line in one step. It must take data flow findings as they arrive.

## Option 1 — Fix the existing paths (minimal)

**Core move:** Add no new place. Put the file's findings at the top of the file panel and the code view, above the metrics. Make the 2×2 and Hot Spots rows open them. Fix the root count to 202.

- **Makes easier:** A small change. Every existing path gets shorter at once.
- **Main catch:** It is still file by file. You cannot see "all silent catches" or "every bug-stakes finding" across the repo. It does not answer "no central place".
- **Best fit:** If the real pain were the buried panel, not the missing list.

## Option 2 — A third sidebar mode, "Findings"

**Core move:** The left sidebar gets Tree · Hot Spots · Findings. Findings is a ranked list of findings, not files, beside whichever view is open. A row click opens the code at its line.

- **Makes easier:** It works next to the treemap or graph. It reuses the Hot Spots list pattern and paging.
- **Main catch:** The sidebar is about 370px wide. Full messages wrap into tall rows. A rule summary and filters crowd a narrow column.
- **Best fit:** If findings are mostly a side channel while exploring structure.

## Option 3 — A Findings view tab (triage reader)

**Core move:** A new top tab, beside Treemap and Graph. It shows a summary line, a rule list with counts and stakes, and a ranked list of full-width rows. The tree sidebar scopes it to a folder. A row opens the code view at the line, over the list.

- **Makes easier:** Findings become a place you go to. There is room for full messages, filters and true counts. The `at`, `code` and URL machinery already exists.
- **Main catch:** It is one more tab. You lose the spatial context of the treemap while reading.
- **Best fit:** Byron's stated pain: "no central place".

## Option 4 — The treemap is the findings surface (spatial)

**Core move:** Color the treemap by findings, with stakes as the color. The hover card lists a file's findings. The scope bar shows counts by rule, and clicking a rule recolors the map.

- **Makes easier:** You see where findings cluster at a glance. It reuses the signal model and hover cards.
- **Main catch:** The treemap shows files, not findings. You still cannot read 202 messages in order. Hover cards repeat a long list badly.
- **Best fit:** As a lens on top of a list, not instead of one.

## Option 5 — Render the report in the UI (inversion)

**Core move:** Make the UI read what `srcly report` already writes: `report.md`, `findings.json`, `action-plan.md`. A "Report" tab shows that document with links into the code.

- **Makes easier:** No new ranking. Agents and Byron read the same text.
- **Main catch:** It is a document, not a filterable list. It needs a report run first and goes stale. It caps rule findings at 20 and mixes in the heuristic triage queue.
- **Best fit:** Sharing a snapshot, not working through findings.

## Option 6 — One finding feed for everything (ambitious end state)

**Core move:** A server-side registry adapts every kind into one row: rule findings, data flow signals, implicit state, capability diagnostics, journey problems, mutation survivors, even hot spots. Each row has a status, and triage state persists per repo.

- **Makes easier:** A true inbox. Every new source appears without UI work.
- **Main catch:** It merges seven shapes and adds persistence before anyone has read one list. Capabilities and journeys are about map files, not code. Mutation runs one function at a time.
- **Best fit:** After a first list proves which kinds Byron actually reads.

## Option 7 — Findings view on one ranked row, sources added one at a time (synthesis)

**Core move:** Option 3's view, fed by one server route that returns `listing.ranked` rows plus per-rule status. Rule findings come first. Data flow signals join next through a small adapter into the same row, and they say "not checked" until computed. Other kinds join only when there is a reason. Counts in the rest of the UI link into the view with filters in the URL.

- **Makes easier:** A visible result in the first slice. It has one ranking with the CLI and one row shape, and a clear place for route-free data-flow findings.
- **Main catch:** At first it covers only rule and data flow findings. Capability and journey problems stay in their own views.
- **Best fit:** The current intent and appetite.

## Strongest contrasts

- **A place versus a lens:** options 3 and 7 make a destination. Options 1, 2 and 4 improve the views that exist now.
- **A list of findings versus a list of files:** Hot Spots, the 2×2 and the treemap rank files. Only options 2, 3, 6 and 7 rank findings themselves.
- **One ranking versus several:** options 5 and 7 reuse the server's ranking. A client-side list would make a second one that drifts.

## My current lean

Option 7. It answers "no central place" with a real place and reuses the server's ranking and row. It starts with the 202 findings that already exist on every scan. Option 1's fixes (the 219 count, a file's findings first in its panel) are cheap and worth doing inside it. Option 4's map coloring is a later lens.
