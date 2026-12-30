# Review changes

The **Changes** view shows only the code that a branch or a time window edited, down to the function. Use it after a coding session to see where the work went, what got more complex, and what to review first.

<figure><a href="/srcly/screenshots/changes.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/changes.jpg" alt="The Changes view of srcly's own repository, with BodyWalker.expr_Call selected" width="1440" height="900" loading="lazy" /></a><figcaption>30 commits of srcly. Tile area is changed lines. <code>BodyWalker.expr_Call</code> went from complexity 114 to 121, so it leads the review list.</figcaption></figure>

## Do a review

1. Select **Changes**, then pick **This branch**, **24 hours**, **7 days** or **Custom**.
2. Read the status line. It names the base, the head and the number of commits.
3. Work down **Review first**.
4. Select a chunk to see its numbers before and after, then **Open diff**.

In the terminal, `srcly changes` prints the same result:

```bash
uvx srcly changes                        # this branch
uvx srcly changes . --window 7d --mode net
```

```text
### Already complex and changed

- `engine/src/srcly/ops/symbol-refs.ts::bind` modified · complexity 42 → 50 · +13 −1
- `server/app/services/symbols/checker.py::join` modified · complexity 15 → 29 · +27 −1

### New hotspot

- `engine/src/srcly/ops/symbol-refs.ts::valueOf` added · complexity – → 18 · +14 −0
```

## What to review first

Two plain rules make the list:

- **Already complex and changed**: complexity was 10 or more before, and the body changed.
- **New hotspot**: complexity is 10 or more now, and was lower before or the code is new.

Tests, docs, generated and vendored files are not in it. **All edits** lists every chunk, with filters.

Complexity does not say whether tests check the change. [`srcly mutate --changed`](../mutation/) does.

## Touched or Net

- **Touched** shows every chunk that any commit changed, also work that was tried and put back. Reverted chunks have dots and a ↺ mark. Use it to see where a session went.
- **Net** shows only what differs between the start and the end, as `git diff` does. Use it to review what will land.

## Read the map

**Only edits** packs the edited chunks together. **In repo** shows them in place on the full file map, with the other files muted.

The **Color** menu has **Now** for the current value, and **Δ** for the change. Only notable rises are red or yellow. A fall has no color, and its tile prints before → after.

The rail under the map holds the commits. Select one to dim every chunk that it did not change, and use the arrow keys to step through them.

In the inspector, **Touches** has one mark for each commit that changed the chunk. Select a mark to read that commit's diff. Six marks on one function tell you that it took several tries.

## Which commits count

- **This branch** starts where the branch left the default branch. On the default branch, it starts at the upstream tip.
- **24 hours** and **7 days** count back from now, by commit date.
- **Custom** takes two revisions, a time range, or both.

Uncommitted edits count as one **Working tree** entry at the end. When you merged the default branch into yours, srcly lists that merge but does not count its changes as your work.

If your branch has no commits in the window, srcly shows the default branch and says so. The **History** toggle switches between the two. srcly only reads Git. It never checks out a branch.

A window holds at most the newest 200 commits. Binary files, lockfiles and JSON are left out, and a note gives their number.

## What a chunk is

A chunk is the smallest named thing that holds the edit:

| Edited file | Chunk |
| --- | --- |
| Code | The innermost named function, method or class. An unnamed callback belongs to the function around it. |
| Code outside any function | One chunk for the file. |
| Markdown | The section under the nearest heading. |
| YAML, shell and other files with no analyzer | A range of lines. |
| Generated or vendored | One chunk for the file, not analyzed. |

srcly pairs the old and new versions by path and name. It marks code that went to another file with almost the same body as **moved**, and a weaker guess as **uncertain**. A chunk that has no metric says **not measured**, never 0.
