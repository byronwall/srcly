# Four ways to show where an agent worked

Each option uses the same live Srcly treemap with synthetic observations. [Baseline and capture notes](research.md#mockups-and-capture-notes).

## Option 1 - Footprint marks

**Core move:** Keep LOC as area and the selected metric as fill. Add a violet corner mark and top edge for a recorded edit; a small open dot can mean an explicit read later. Roll up distinct edited files at the folder header.

**Makes easier:** Spot a small edit in a complicated part of a familiar repo, then open the receipt.

**Main catch:** In a dense map, marks need a folder summary and a keyboard-accessible list. Don't crowd tiny cells.

**Best fit:** The default orientation view for a selected session. [Mockup](a-footprint.png)

## Option 2 - Focus on recent touches

**Core move:** Change a time window and mute files with no matching events. Leave rectangles and breadcrumbs in place. Offer a shortcut to Changes for Git-backed hunks; compact re-packing belongs there.

**Makes easier:** Review the last hour without losing your bearings. Show the difference between two edits in that hour and a third just outside it.

**Main catch:** Dimming implies absence to some readers. Show explicit partial coverage, keep labels legible, and leave muted tiles operable.

**Best fit:** Large repositories or high baseline complexity. [Mockup](b-focus.png)

## Option 3 - Session replay

**Core move:** Step across recorded actions in a paused timeline. The current edit gets a solid mark; prior ones get dashed marks. Returning to one tile makes a revisit visible. List events with no timestamp separately.

**Makes easier:** See detours and reversals that a final diff erases.

**Main catch:** Replay isn't useful if sample times and duplicate records make the order unreliable. The rail takes space away from a view used for quick scans.

**Best fit:** Debugging a long session or improving the next run. [Mockup](c-replay.png)

## Option 4 - Review deltas

**Core move:** On a touch, open a side receipt with recorded activity, comparable complexity before and after, availability state, and an exact diff action. Leave the original metric fill alone.

**Makes easier:** Decide what to inspect first and check whether a change pays for its complexity.

**Main catch:** A signed change in complexity isn't a quality verdict. Show added, removed, reverted and not comparable separately, and never invent a historical value for an unmatched edit.

**Best fit:** PR review once attribution and revision matching are dependable. [Mockup](d-review.png)
