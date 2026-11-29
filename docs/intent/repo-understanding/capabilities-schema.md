# Capabilities storage: draft schema

**Status:** draft, 2026-11-28. Three choices wait on Byron (see the end). The build starts after he decides them.

**Problem:** A capabilities file must read as a product change in a PR diff, take about 10 new files a day from agents, and size a treemap over 1,338 code files in Visual Notes. A design that is good at one of these is usually bad at another. Shared files make it worse: `app/src/lib/collections/group.ts` serves both the board (`groupRows`) and the calendar (`moveDate`). A file-level rule would flag the board's capability on a calendar change.

**Solution:** One YAML file per product area under `docs/capabilities/`. Each file is a flat map of stable IDs, with `parent` for the hierarchy, a short `promise` of observable behavior, and paths grouped by role. An `only:` list narrows a path to named declarations or test groups when a file is shared. Srcly computes every fact (sizes, resolved files, unclaimed code) at read time, and nothing generated is committed. A repo with no `docs/capabilities/` opens normal Srcly.

**First step:** An agent drafts the Visual Notes area files from Srcly's facts. Byron reads two areas in about 10 minutes and judges whether the promises describe the product (W3.3).

## How the choice was made

Five designs were compared. [Codex Astra's brainstorm](research/codex-schema-brainstorm.md) proposed them, and Claude drafted options separately before reading it. The designs: one central YAML tree, one Markdown page per capability, folder ownership rules, an index with annotations in the code, and area files.

| Design | Diff reads as product change | Parallel agent PRs don't collide | New file must state its capability | Shared file triggers the right capability | Treemap claimed on day one |
|---|---:|---:|---:|---:|---:|
| Central YAML tree | 7 | 4 | 9 | 4 | 6 |
| Markdown page per capability | 8 | 10 | 9 | 4 | 6 |
| Folder rules | 4 | 8 | 3 | 4 | 10 |
| Index plus annotations in code | 5 | 8 | 8 | 8 | 6 |
| **Area files** | **9** | **8** | **9** | **8** | **6** |

Area files win on the two things Byron ranked highest: a map diff that shows a promise next to its evidence, and code kept in lock step with the map. Markdown pages handle parallel edits and planned specs best. But a reviewer cannot read neighboring promises together, and a planned spec can live in a planning task linked by `tasks:`. Folder rules claim the most code on day one, but a new file joins a capability with no one deciding that it should.

## Schema

```ts
type Id = string                     // immutable, lower-kebab-case, unique across all area files
type Path = string                   // exact repo-relative POSIX path, or a folder ending in "/" (open choice 1)
type Ref = Path | { path: Path; only: string[] }  // only: declaration names, or static test suite/case titles

type Capability = {
  title: string
  promise: string                    // 1–2 sentences of observable behavior; this is the capability's own docs
  parent?: Id
  state?: "planned" | "built"        // default built; planned may have no code
  tasks?: string[]                   // planning IDs, e.g. TASK-0101
  entry?: Ref[]                      // where to start reading or invoking it
  implementation?: Ref[]
  tests?: Ref[]
  docs?: Path[]                      // extra guides only
}

type AreaFile = Record<Id, Capability>  // docs/capabilities/<area>.yaml
```

Rules: load every `docs/capabilities/*.yaml` file as one map. The ID is the identity, and the file only groups related edits. Moving a node to a new parent changes one line. Leave out empty fields. A node with children may also claim code.

## Example (Visual Notes, `docs/capabilities/collections.yaml`)

```yaml
collections:
  title: Collections
  promise: Organize ordinary notes into collections with typed properties.
  docs: [app/docs/collections.md]

board-columns:
  parent: collections
  title: Group notes on a board
  promise: >
    Group notes by a select or status property, in option order.
    Empty values and deleted options go in the No value column.
  entry: [app/src/components/collections/board/CollectionBoard.tsx]
  implementation:
    - path: app/src/lib/collections/group.ts
      only: [canGroupBy, groupRows, rankForDrop]
  tests:
    - path: app/src/lib/collections/group.test.ts
      only: [groupRows, rankForDrop]

calendar-dates:
  parent: collections
  title: Arrange notes on a calendar
  promise: >
    Show date ranges across the days they occupy.
    Moving a range keeps its duration and time of day.
  entry: [app/src/components/collections/calendar/CollectionCalendar.tsx]
  implementation:
    - path: app/src/lib/collections/group.ts
      only: [monthGrid, layoutWeek, moveDate, shiftMonth, daysBetween]
  tests:
    - path: app/src/lib/collections/group.test.ts
      only: [calendar]
```

## Lint (prototype 1)

Deterministic, with no LLM. It reads the map and the files from one Git tree.

1. **Valid data:** no duplicate IDs across files, no unknown fields, no missing parent and no cycles, and no empty `title` or `promise`.
2. **Stale pointer:** every path exists at head. Every `only:` name resolves to exactly one declaration (Srcly's TS and Python symbol index) or one static test title. Zero matches or several matches fail, and the message lists the candidates.
3. **Unclaimed new code:** a code file added in the PR needs an `entry` or `implementation` claim. Existing unclaimed code is allowed and shown as Unclaimed. So adopting the map does not force a full map first.
4. **Missing test:** a built node that claims code needs at least one test reference that resolves.
5. **Deleted test:** a linked test file or case removed in the PR is listed even if the node keeps other tests.
6. **Rename:** a missing path with a clear Git rename gets a suggested rebind. The lint never applies it.

Treemap sizing: a file with `k` direct claimants gives `LOC / k` to each. Unclaimed code is its own box. Capability totals plus Unclaimed equal the eligible LOC. Opening a shared file shows all of its owners.

## Below the cut line (prototype 2 or later)

- Syntax-aware diffs inside anchored declarations, so a blank line or a formatting edit never triggers review.
- A scoped PR-body line, such as `Capability-unchanged: calendar-dates | moveDate | <reason>`, to clear a review request without editing the promise.
- Test evidence for each test reference (real run, stub or fixture), kept apart from run results.

## Choices for Byron

1. **Folder claims.** May a path end in `/` to claim a whole folder, now and in the future? Yes gives broad coverage on day one, but a new file in that folder passes the lint, and the PR view lists it only as "joined by folder". No means every one of about 10 new files a day needs a line written by its agent.
2. **The promise as docs.** Does changing `promise` count as the docs update, so that a separate guide edit is needed only when a guide's steps change? Codex and Claude both recommend yes.
3. **Shared-file size.** Is an equal split among claimants (labeled "allocated LOC") right? Or should each shared file name one sizing owner, so that a box means "code this capability mainly owns"?
