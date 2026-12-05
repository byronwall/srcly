# Intent: agent footprint on the treemap

## My read

Open Srcly after a coding session and see where the agent went on the treemap you already know. Use the map to decide where to review, then move from a mark to evidence. The common case is a few small edits inside a large repository: the reviewer should be able to find them without opening every diff or replaying the full session.

## What matters most

- Keep code structure and complexity visible. A small edit in a complicated file often needs more scrutiny than a much larger edit to a sample or fixture. The map should let the reviewer see both signals together.
- Let a recent time window narrow attention. Recent work should be findable even if unchanged code still occupies most of the screen.
- Keep two independent signals on the map: recorded agent edits and Git commit recency. Git proves a committed change, not a tool's read or an agent's authorship. A recorded attempt can matter even if it was reverted before the end.
- Make the next action obvious. The visual should lead to the selected path and actual evidence, or explain why that evidence isn't available. A beautiful activity overview on its own is not enough.

## Boundaries

This PR is for intention and design review, not implementation. The pictures use the live treemap with synthetic agent observations. They do not represent anyone's actual session history. The activity channel should not require importing whole transcripts or recreating SessionGraph's 3D interface.

“Better or worse” is a review question, not a conclusion the map can derive from a count. When before-and-after measures are comparable, show their direction and offer the source diff. A more complex boundary check may be worth keeping; a simpler function may have dropped behavior.

## What seems settled

The existing treemap is the place to orient. The Changes view remains the place to inspect time-windowed Git hunks. Commits and Churn already color by activity volume. Add a Git freshness color that answers when a file was last committed rather than how much it changed. The file-modified tooltip remains a local filesystem signal.

## Next step after confirmation

Test [Since last review](since-last-review.md) across two rounds on the same branch. The review checkpoint and exact evidence should help even without the map; compare the two surfaces before expanding the overlay.

Choose which [visual approach](brainstorm.md) earns a small browser proof. My pick is the [footprint marks and time-window shape](shape-brief.md), with a mute toggle that keeps the same map geometry.
