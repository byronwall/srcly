# Since last review

**Proposed experiment, not implementation.** The recurring job is: *I already reviewed this branch once. What changed since then, and what should I look at again?* The checkpoint makes the experience useful even when no agent history was imported. Git freshness and agent footprint add context without deciding what was reviewed.

## First slice: one branch, two passes

1. **Round one:** On a local branch at revision A, open a diff and explicitly mark a file **Reviewed at A**. Save the review base, exact head, and per-file review marks locally. Opening a diff or saving a baseline does not mark the whole branch reviewed.
2. **Round two:** At revision B, **Since last review** proposes the A → B net comparison. Keep previously unreviewed work reachable in **Whole branch**. If a reviewed file changed relative to its marked version, put it back in the queue with a factual reason and an exact diff. If its reviewed content and relevant file identity are unchanged, keep the mark. Show removed files as reviewable deletions, not current map tiles.
3. **Start with up to three review targets.** Use clear reasons rather than a score: **Changed after review**, **Already complex and changed**, or **Shared interface changed** when there is direct evidence of the interface change and a linked use. If the last claim is unsupported, leave it out. Deduplicate files across reasons and let reviewers expand the whole changed-path list. Click a row to get the exact change, not a file search.

Example: At A, the reviewer marks `retry.ts` and `parser.ts`, but skips `export.ts`. At B, the retry condition changed, the parser is identical, and a fixtures update was attempted and fully reverted. The queue reopens `retry.ts` with its A → B diff; `parser.ts` stays reviewed; `export.ts` stays unreviewed in Whole branch. The reverted attempt is optional *Tried, then reverted* context if supported by receipts, not a net change to review.

## What counts as the same review

- First proof is **committed, file-level, local to a reviewer**. Use the repository and review context to scope state, and record exact base and reviewed-head SHAs. Bind a file mark to the canonical path and the identity of the reviewed file version; do not key by time, branch name alone, or a tile's position. Compare reviewed content against the selected head; an unchanged blob alone does not establish that a rename or path-sensitive meaning was reviewed.
- Detect divergence, an unavailable revision, or an ambiguous file move. Keep the old receipt visible but label it stale or unmapped and offer to set a new baseline. Never silently carry marks across pulls, worktrees, or rewritten history. Dirty files, durable hunk identities and team-wide state are later work.
- Reuse Changes' revision-bound changed-path inventory and diff locators. Both the list and treemap consume the same ranked targets and destination links. File freshness uses Git; agent marks are recorded observations with separately labeled coverage. Neither supplies review status or proves the author was human when agent evidence is absent.

## What would make it stick after that

| Add if the first loop works | Why |
| --- | --- |
| **Read the layers together** | A fresh recorded edit on an old, complex file is a reason to look, not a risk verdict. Reverted attempts go in a separate view. Missing attribution remains unknown. |
| **Start from a question, not a filename** | Open a folder overview at a revision, then go to the proving hunk and one directly evidenced caller. |
| **Parallel-work collisions** | Two agents changing the same function, or one changing an interface while another edits its caller, is more useful than “same folder.” Show the exact revisions and relationship. |
| **Planboard / PR handoff** | Take a repo, revisions, and a question in a shareable link. Return what was reviewed, what reopened, and what remains unknown. Let Planboard own the recurring queue instead of adding a second inbox. |
| **Corrections that expire when evidence changes** | Let the reviewer tag a finding *expected*, *needs investigation* or *wrong attribution*. Scope dismissals to that review and evidence version so new edits can surface. |

## Proof that decides what to build

Use two equivalent seeded branches and counterbalance the order. First compare current Changes against the checkpoint-and-queue experience. Then compare a **plain list vs. the treemap with identical receipts, ranking, time window, and links**. Give both the same second-round task and record time to the correct diff, missed changes, false attribution, and unnecessary rereads separately from preference. Include a reviewed but unchanged file, an unreviewed file, a deletion, a reverted attempt, and a rewritten/missing baseline. Passing means the right file reopens for a visible reason, untouched review state stays put, and gaps are not presented as certainty. If the list ties, keep checkpoints and receipts in Changes first; do not build more map UI just to display the same evidence.
