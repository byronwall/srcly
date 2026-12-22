---
title: "Findings as a first-class surface"
slug: "findings-surface"
phase: intent
status: draft
last_updated: "2026-12-20"
---

# Findings as a first-class surface

## My read

srcly already finds real problems: dead exports, silent catches, impossible null guards, duplicate helpers, import cycles, type errors, data flow smells. Byron trusts that work ("a ton of good things… which are useful"). But he cannot read it. Today each finding appears only inside one file's code view, below about 25 metric rows. Everywhere else it is a count. No screen lists the findings across the repo, and no screen says which ones matter most.

The outcome he wants is one place in the srcly UI where he can see every finding for the repo or folder in view. He can read each one in full, narrow by kind, rule or folder, see the important ones first, and jump to the code. The counts must be true. "First class" means findings are a thing you go to, like the treemap or the graph. They are not a column you color by.

This is for Byron, working on his own repos, on a large monitor, moving fast. The CLI and the report already rank findings for agents. The UI is the gap. Data flow findings will grow soon (route-free data flow makes them work on repos without file-based routes), so the surface must take new sources without a redesign.

## What matters most

- One place to read every finding, across files, not file by file.
- The important ones first, and the noisy ones grouped so they don't bury the rest.
- Counts that are true for the scope and filters on screen.
- One step from a finding to its code, keeping your place.

## The experience you appear to want

Byron opens a Findings tab on a repo. The top line says how many findings there are and from which checks. A short summary by rule shows where they cluster, such as "await-in-loop 91 · style". Below it is a ranked list. Real bugs come first, then dead code, then style. Each row shows the full message, the file and line, and the rule. He clicks a rule to see only that rule. He picks a folder in the tree to see only that folder. He clicks a row and the code opens at that line, over the list. He closes it and is back where he was. A check that did not run says so by name. It never shows as zero.

## Boundaries

### Must be true

- Every count is computed from the list on screen, under the current scope and filters (byron-ui-taste rule 4).
- A finding is counted once. It is not counted again on each file it names.
- A check that did not run, failed or is stale shows that state by name. It never shows as 0 (AGENTS.md: "Not analyzed is never 0").
- The UI ranks findings the same way the CLI and report do, from one ranking.
- Scope, filters and the open finding live in the URL.

### Must be avoided

- A flat, unranked list where one noisy rule (45% of plan-viewer's findings) buries the bugs.
- A second ranking or a second finding model in the client that drifts from the server's.
- Making the scan slower to fill the surface.
- Detail that pushes the list down or moves controls (byron-ui-taste rules 1 and 3).

## What seems settled

- The UI is the gap. The data and ranking exist (`Finding`, `listing.ranked`, `stakes`).
- The surface must accept data flow findings, including the route-free ones.
- The code view stays the place to read code. The new surface links into it.

## Possibilities, not decisions

- A new top-level view tab, or a third sidebar mode beside Tree and Hot Spots.
- Triage state: dismiss, accept, "fixed in branch".
- Folding in capability diagnostics, journey problems and mutation survivors.
- Treating complexity hot spots as findings.
- Running `srcly fix` from the UI for high-confidence findings.

## Current reality that matters

- plan-viewer has 202 findings from 11 checks. 91 of them are `await-in-loop` (style).
- The tree's Findings metric says 219 at the root, because a finding with several sites counts on each file. Folder sums overstate the true count.
- `view=treemap&preset=findings` silently shows a plain complexity treemap. The preset belongs to the 2×2 view.
- Data flow signals come only from `srcly report --dataflow`. The scan does not compute them, so the surface must show "not checked" for them on most repos today.
- "Findings" also names the report's per-file triage queue. That queue is a heuristic score, not a finding.

## What still needs your input

1. Should complexity hot spots appear in the findings list, or stay in Hot Spots? My default: they stay in Hot Spots. A finding is a located rule hit with a message.
2. Do you want triage state (dismiss, "not a bug") in the first release? My default: no. Read and jump first, then decide from use.

## Next step after confirmation

Shape one Findings view on the existing ranked rows, then plan a first proof on plan-viewer's 202 findings.
