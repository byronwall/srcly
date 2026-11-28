# Shape: an agent footprint overlay

**Outcome:** Identify the files a selected agent session is known to have edited while keeping the existing complexity map readable.

**Primary flow:** Choose a local activity input and time window → spot marked files → inspect a receipt → open a matched diff if one exists.

## Feature scope

```text
Agent footprint (planned addition, off by default)
├── Explicit local input for one matched checkout
│   ├── Recorded edits from a selected session
│   └── Partial/unavailable status and unmatched event count
├── Existing map with an added visual channel
│   ├── Edit marks on file tiles; distinct edited-file counts on folders
│   └── Rolling time preset and optional mute for non-matches
└── Path receipt
    ├── Keyboard and pointer access to the same facts
    └── Exact diff action where Git evidence is available
```

Start with [Footprint marks](a-footprint.png) and the minimum [Focus](b-focus.png) toggle. [Replay and deltas](brainstorm.md) can wait for evidence that users need history or review prioritization in place.

## Behavior

| Situation | Expected result |
| --- | --- |
| A successful write is recorded and matches this checkout | **Edited** on the current file tile even if the attempt was later reverted. Folder totals count distinct matched files, not writes. |
| Git records a change but there is no matching agent evidence | It stays in Changes as a Git change. No agent mark. |
| Path belongs to another worktree, was deleted, or cannot be matched safely | No mark. Keep a count and explicit reason. Never assign file-level evidence to a particular function. |
| No available record, partial import or timestamps missing | Explicit coverage status. Timed subset uses a half-open window with shown end and zone; untimed records stay separately identifiable. |
| Local write has no reconstructable diff | Show time, source and the receipt reference with “No matching Git diff.” Today's file contents are not a historical patch. |

## Decisions and boundaries

**Appetite:** One small proof on the existing treemap before adopting a provider or a new review view. Keep area as current LOC and fill as the selected metric. Draw a violet corner and top edge separately from focus or linked-hover rings. Mute changes presentation only. The original map remains available with one toggle, using the existing scan and selection.

**Input seam:** Begin with a versioned local JSON fixture, then add explicit import only if useful. Normalize event ID, source/session IDs, successful write kind, occurrence time, repo-relative path, checkout binding, coverage, and optional confirmed commit SHA. No background discovery, raw prompts, tool output, code, credentials or home paths. Reject unsafe paths; keep linked worktrees distinct, and never infer attribution from actor names, starting HEAD, mentions or proximity. Use a paint-time side map and the existing Changes ref/path diff route; details are in [repository research](research.md#what-srcly-already-has).

**First proof:** Can a reviewer find the right evidence faster than with Changes alone without mistaking incomplete coverage for no activity?

**Try:** Run one seeded repo through both views: one small edit in a complex file and one recorded write that was reverted. Include a duplicate, failed patch, Git-only change, another worktree's identical path, and an incomplete source as controls.

**Observe:** The complex touched file leads to the right diff and the reverted edit has a receipt but no net change. False positives stay unmarked. Compare rectangle coordinates without a rescan; switch windows, use keyboard and Back, and confirm focus, dark mode, and small-file behavior.

**Decide:** Proceed only if users locate the correct diff and explain the reverted mark in under a minute, with better orientation or speed than Changes alone, and the controls never misattribute work. Otherwise keep evidence in Changes and drop the overlay. Compare complexity only with equivalent analysis settings and explicit endpoints; no agent quality score.

**Deferred:** Reads, replay, multi-session collisions, automatic adapters, and an in-map delta panel. This PR adds no product code.
