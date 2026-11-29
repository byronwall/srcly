# Shape: an agent footprint overlay

**Outcome:** Distinguish where a selected agent session made recorded edits from where Git last recorded a change, on the same map.

**Primary flow:** Choose Complexity or Last committed as the fill; independently turn on Agent footprint → inspect the mark or color → open its own evidence.

## Feature scope

```text
Agent footprint (planned addition, off by default)
├── Explicit local input for one matched checkout
│   ├── Recorded edits from a selected session
│   └── Partial/unavailable status and unmatched event count
├── Existing map with an added visual channel
│   ├── Edit marks on file tiles; distinct edited-file counts on folders
│   └── Rolling time preset and optional mute for non-matches
├── Git freshness fill: Color → Activity → Last committed
│   ├── Neutral age buckets with a commit timestamp and SHA
│   └── Independent of agent data and of the Commits/Churn counting window
└── Path receipt
    ├── Keyboard and pointer access to the same facts
    └── Exact diff action where Git evidence is available
```

For agent activity, start with [Footprint marks](a-footprint.png) and the minimum [Focus](b-focus.png) toggle. [Replay and deltas](brainstorm.md) can wait for evidence that users need history or review prioritization in place.

The [Since last review experiment](since-last-review.md) tests repeat use with a saved revision and a short queue. It keeps Git freshness and agent evidence separate from review state.

## Behavior

| Situation | Expected result |
| --- | --- |
| A successful write is recorded and matches this checkout | **Edited** on the current file tile even if the attempt was later reverted. Folder totals count distinct matched files, not writes. |
| Git records a change but there is no matching agent evidence | It stays in Changes as a Git change. No agent mark. |
| Path belongs to another worktree, was deleted, or cannot be matched safely | No mark. Keep a count and explicit reason. Never assign file-level evidence to a particular function. |
| No available record, partial import or timestamps missing | Explicit coverage status. Timed subset uses a half-open window with shown end and zone; untimed records stay separately identifiable. |
| A path has old, new, or unavailable Git history | Use its latest known non-merge commit on the selected ref. Distinguish an old commit, never committed, and unknown/incomplete history. Local dirty state or file mtime does not make Git color fresher. |
| Local write has no reconstructable diff | Show time, source and the receipt reference with “No matching Git diff.” Today's file contents are not a historical patch. |

## Decisions and boundaries

**Appetite:** Keep LOC area and the existing default fill. Last committed is opt-in and works with or without violet marks, which stay distinct from focus/hover rings. Muting changes presentation only; existing scan and selection survive all toggles.

**Input seam:** Start with a local fixture. Bind successful writes to the exact checkout, rejecting unsafe paths. Keep session/event IDs, time, repo-relative path, coverage, and optional confirmed SHA. Ignore raw prompts, tool output and home paths. Never infer attribution from actor names, starting HEAD, mentions or proximity. Keep the overlay outside the scan and reuse the Changes diff route.

**Git seam:** Use committer time for the most recent qualifying non-merge touch at the resolved ref, following the existing rename policy. Base age on a single displayed as-of time, with suggested buckets `<1d`, `1–<7d`, `7–<30d`, and `≥30d`. Return exact timestamp and SHA. Use a neutral sequential palette and named legend, preserve folder labels, and summarize folders by newest known descendant (show partial coverage if needed). Keep scopes file-level, not inferred line recency. Incomplete history is unknown, not old. Relabel the existing filesystem timestamp “File modified.”

**First proof:** Across two rounds, do checkpoints reduce rereading? Does the map help more than the same evidence in a list?

**Try:** Run one seeded repo through both views: one small edit in a complex file and one recorded write that was reverted. Include a duplicate, failed patch, Git-only change, another worktree's identical path, and an incomplete source as controls. Include fresh and older-but-unchanged Git files (including outside the count window), a renamed file, a fresh checkout mtime, and differing author and committer dates. Use identical receipts and links in the list and map.

**Observe:** The complex touched file leads to the right diff and the reverted edit has a receipt but no net change. False positives stay unmarked. The Git color and receipt agree on ref, SHA and committer time, with no cross-marking between layers. Compare rectangle coordinates without a rescan; switch windows, use keyboard and Back, and confirm focus, dark mode, and small-file behavior.

**Decide:** Proceed only if users locate the correct diff and explain the reverted mark in under a minute, with better orientation or speed than Changes alone, and the controls never misattribute work. Otherwise keep evidence in Changes and drop the agent overlay. Judge Git freshness separately.

**Deferred:** Reads, replay, multi-session collisions, automatic adapters, and an in-map delta panel. This PR adds no product code.
