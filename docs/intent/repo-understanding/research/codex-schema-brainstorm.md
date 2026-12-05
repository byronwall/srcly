# Codex Astra brainstorm: capability storage schema

Raw output of `codex exec -m gpt-6.2-astra` (high reasoning, read-only) on 2026-11-28, from the brief in TASK-0100. Visual Notes links pin `08093d85`. The decision that uses it is in [capabilities-schema.md](../capabilities-schema.md).

**Problem:** Visual Notes uses the same `group.ts` file for two product behaviors. Its `groupRows` function puts notes into board columns. Its `moveDate` function moves a calendar entry while preserving its duration. A file-level watcher would ask the board author to explain a calendar change. The Srcly pilot hit an even simpler false positive when someone added a blank line. [Shared implementation](https://github.com/byronwall/visual-notes/blob/08093d850f1438dfd3f3495cc36941d2d3eb4509/app/src/lib/collections/group.ts) · [Pilot drift results](../../capability-atlas/experiment/README.md)

**Solution:** I recommend **one YAML file per product area, with stable capability IDs, a short product promise per node, and explicit paths grouped by role**. Add named anchors where different behaviors share a file. Use file claims to size the treemap and anchors to decide which promises need review. This lets the PR say “Moving a calendar entry preserves its duration” in one place.

**First step:** Replay Visual Notes commit `af18a3b1` against a draft Pathways map. Its 17 changed files implement a behavior you can describe in one sentence: finishing a middle step keeps the remaining path connected. Then replay a blank line, a board-only edit in `group.ts`, a rename, and a deleted test. The design earns its place if it produces one clear product change for the real commit and the correct signal for each control. [Pathways commit](https://github.com/byronwall/visual-notes/commit/af18a3b1)

## Five storage designs

The examples use paths and declarations from Visual Notes `origin/main` at `08093d85`. The scores below are design judgments. I inspected source, docs, and test definitions. I did not edit files or run the proposed lint.

Four conventions apply throughout:

- **Identity.** Give each node an immutable repo-local ID such as `board-columns`. Titles, parents, filenames, and symbols can change independently. An ID change appears as removal plus addition.
- **Generated facts.** Resolve paths, symbol ranges, test references, LOC, and the revision when Srcly reads a snapshot. Return them through the same structured result the UI uses. A cache can live outside the checkout. Nothing commits a `lastChecked` stamp or a generated file list.
- **Size.** Each eligible implementation file contributes its LOC once. Split it equally among its distinct direct claimants. Entry and implementation links from the same node count once. Tests and guides add no area. Keep unclaimed source in its own box. This measures allocated file size, not the number of lines that implement a behavior.
- **Diff.** Read the map and inventory independently at both Git revisions. Match nodes by ID. Keep **product description changed**, **code touched**, and **evidence changed** distinct. A removed file gets its owners from base. A new file gets them from head. Srcly already resolves `pr:<n>` to the PR head and its merge base. [Compare ref resolution](../../../../server/app/services/compare/git_refs.py)

### A. One central product outline

**Premise.** Review the entire product as one nested outline, with exact evidence paths directly under each promise.

**Layout.** `docs/capabilities.yaml`. Nesting establishes the parent. The key establishes identity.

```ts
type Outline = Record<string, {
  title: string
  promise: string
  entry?: string[]
  implementation?: string[]
  tests?: string[]
  docs?: string[]
  children?: Outline
}>
```

```yaml
collections:
  title: Collections
  promise: Organize notes into typed collections.
  children:
    board-columns:
      title: Group notes on a board
      promise: Rows with no matching option appear in the No value column.
      entry:
        - app/src/components/collections/board/CollectionBoard.tsx
      implementation:
        - app/src/lib/collections/group.ts
      tests:
        - app/src/lib/collections/group.test.ts
      docs:
        - app/docs/collections.md
    calendar-dates:
      title: Move calendar entries
      promise: Moving an entry preserves its duration and time of day.
      entry:
        - app/src/components/collections/calendar/CollectionCalendar.tsx
      implementation:
        - app/src/lib/collections/group.ts
      tests:
        - app/src/lib/collections/group.test.ts
```

**Operation.** Lint checks exact links and compares parsed nodes. The tree is ready for the snapshot. The PR joins touched paths to all matching nodes. An agent inserts a child beneath the area it already knows.

**Worst failure.** Reparenting a substantial branch reindents all its evidence. The raw PR diff can look like a product rewrite. Parallel additions to the same popular area also share an insertion point. A change to `moveDate` implicates both entries in this example.

### B. One Markdown page per capability

**Premise.** Each capability is a short, readable product document. Frontmatter supplies its identity and evidence.

**Layout.** `docs/capabilities/<id>.md`. An explicit `parent` links pages. The first heading provides the title. The body describes the behavior.

```ts
type Page = {
  id: string
  parent?: string
  entry?: string[]
  implementation?: string[]
  tests?: string[]
  docs?: string[]
}
// Parsed Markdown supplies title and body.
```

```md
---
id: board-columns
parent: collections
entry:
  - app/src/components/collections/board/CollectionBoard.tsx
implementation:
  - app/src/lib/collections/group.ts
  - app/src/lib/collections/rank.ts
tests:
  - app/src/lib/collections/group.test.ts
  - app/src/lib/collections/rank.test.ts
docs:
  - app/docs/collections.md
---

# Group notes on a board

Each option in a select or status property gets a column.
Rows follow the option order.

A row with an empty value or a deleted option appears under “No value”.
The user can hide individual columns.
```

**Operation.** Lint parses frontmatter and Markdown and checks the parent graph. The snapshot follows parent IDs. Compare can show exactly which promise paragraph changed. Agents working on different capabilities edit different files. A planned page can start with prose and acquire evidence when built.

**Worst failure.** At 100 nodes the product description lives behind 100 file opens in an ordinary checkout. Pages also invite explanatory prose that repeats existing guides. Exact file links still over-trigger on shared modules.

### C. Folder ownership with exceptions

**Premise.** A product area owns source under named folders. Exact exceptions assign cross-cutting files and shared behavior.

**Layout.** `docs/capabilities/ownership.json`. A rule names a directory or glob, an optional exclusion set, and role-specific exact links. JSON makes it plain data for Python and TypeScript. An executable `.ts` manifest would make historical PR inspection depend on evaluating repository code.

```ts
type Rule = {
  id: string
  parent?: string
  title: string
  promise: string
  include?: string[]
  exclude?: string[]
  entry?: string[]
  shared?: string[]
  tests?: string[]
  docs?: string[]
}
type Ownership = { areas: Rule[] }
```

```json
{
  "areas": [
    {
      "id": "collections",
      "title": "Collections",
      "promise": "Organize notes into typed collections."
    },
    {
      "id": "board-columns",
      "parent": "collections",
      "title": "Group notes on a board",
      "promise": "Group rows by a select or status property.",
      "include": ["app/src/components/collections/board/**"],
      "entry": ["app/src/components/collections/board/CollectionBoard.tsx"],
      "shared": ["app/src/lib/collections/group.ts"],
      "tests": ["app/src/lib/collections/group.test.ts"],
      "docs": ["app/docs/collections.md"]
    },
    {
      "id": "calendar-dates",
      "parent": "collections",
      "title": "Move calendar entries",
      "promise": "Moving an entry preserves its duration.",
      "include": ["app/src/components/collections/calendar/**"],
      "shared": ["app/src/lib/collections/group.ts"],
      "tests": ["app/src/lib/collections/group.test.ts"]
    }
  ]
}
```

**Operation.** Expand each rule against the selected Git tree. Exclusions apply only to their own rule. All remaining matches participate in overlap. Lint compares membership at base and head, including new implicit matches. The snapshot has broad coverage immediately. Agents mainly edit exceptions. Compare must surface newly matched files even when the JSON itself has no diff.

**Worst failure.** Put a new export feature under `board/` and it becomes “Group notes on a board” without anyone making that product decision. The matcher is deterministic and the map can still be wrong. This is the weakest fit for the owner's new-file acceptance test.

### D. Product index plus annotations beside declarations

**Premise.** Keep a small product index for humans. Let implementation and tests declare which promises they serve at the point where each behavior is defined.

**Layout.** `docs/capabilities.yaml` holds IDs, parents, titles, and promises. Structured comments in source and tests bind the next declaration or test group to an ID. Docs can use an equivalent Markdown comment. The example shows proposed annotations beside existing declarations.

```ts
type Index = Record<string, {
  parent?: string
  title: string
  promise: string
}>
type Annotation = {
  capability: string
  role: "entry" | "implementation" | "test" | "doc"
}
// The parser supplies the enclosing path and next declaration or test group.
```

```text
# docs/capabilities.yaml
collections:
  title: Collections
  promise: Organize notes into typed collections.
board-columns:
  parent: collections
  title: Group notes on a board
  promise: Rows with no matching option appear under No value.
calendar-dates:
  parent: collections
  title: Move calendar entries
  promise: Moving a date range preserves its duration.

# app/src/lib/collections/group.ts
// @cap board-columns implementation
export function groupRows(
  ...
// @cap calendar-dates implementation
export function moveDate(value: DateValue, day: string): DateValue {

# app/src/lib/collections/group.test.ts
// @cap board-columns test
describe("groupRows", () => {
// @cap calendar-dates test
describe("calendar", () => {
```

**Operation.** Lint extracts annotations from changed blobs and validates them against the index. The snapshot inverts annotations into capability-to-file links. Compare can distinguish two changed declarations in the same file. Agents add links while writing code. To enforce rename review, lint compares resolved bindings across revisions even when the annotation travels with the code.

**Worst failure.** Copying a function with its annotation silently gives the copy a plausible owner. Each supported language and test framework also needs a reliable definition of “next declaration.” A PR reviewer must open source files to see many mapping changes.

### E. Area files with exact claims and optional anchors — recommended

**Premise.** Keep neighboring product promises readable together. Bind them to exact paths, narrowing a link to named declarations or test groups wherever file-level review would be misleading.

**Layout.** `docs/capabilities/<area>.yaml`. Each file holds a flat map of IDs. `parent` supplies the hierarchy, so a move usually changes one line. The types below abbreviate the full schema in the recommendation.

```ts
type Ref = string | { path: string, only: string[] }
type Area = Record<string, {
  parent?: string
  title: string
  promise: string
  entry?: Ref[]
  implementation?: Ref[]
  tests?: Ref[]
  docs?: string[]
}>
```

```yaml
collections:
  title: Collections
  promise: Organize notes into typed collections.

board-columns:
  parent: collections
  title: Group notes on a board
  promise: Rows with no matching option appear in the No value column.
  entry:
    - app/src/components/collections/board/CollectionBoard.tsx
  implementation:
    - path: app/src/lib/collections/group.ts
      only: [canGroupBy, groupRows]
  tests:
    - path: app/src/lib/collections/group.test.ts
      only: [groupRows]
  docs:
    - app/docs/collections.md

calendar-dates:
  parent: collections
  title: Move calendar entries
  promise: Moving an entry preserves its duration and time of day.
  entry:
    - app/src/components/collections/calendar/CollectionCalendar.tsx
  implementation:
    - path: app/src/lib/collections/group.ts
      only: [moveDate]
  tests:
    - path: app/src/lib/collections/group.test.ts
      only: [calendar]
```

**Operation.** Lint checks path existence and unique anchor resolution. The snapshot counts the shared file once. Compare shows both owners of `group.ts`, then identifies the calendar promise when a hunk changes `moveDate`. An agent edits one area file and can add an exact path with one line.

**Worst failure.** A named function can keep its name and change meaning through a helper elsewhere. Anchors improve attribution but cannot prove a promise still holds. A map that annotates every function also recreates the symbol index by hand. Use whole-file links by default and anchors for demonstrably shared files.

## Comparison

Ten means the design directly supports the stated outcome. Each cell gives the reason for its score.

| Design | PR diff reads as product change | Agent edit precision | Deterministic lint with few false positives | Unclaimed and overlap correctness | Planned state and test evidence later |
|---|---|---|---|---|---|
| A · Central outline | **8** Promises are visible, but tree moves bury them in indentation changes. | **5** Parallel agents often touch the same section. | **6** Exact files resolve cleanly, but shared-file edits implicate every owner. | **9** Every claim is deliberate and reversible to a file. | **8** Optional fields fit, though detailed evidence makes the outline long. |
| B · Markdown pages | **9** A promise change reads as a short prose diff. | **10** Independent nodes have independent files. | **6** Path checks are exact, but prose and whole-file links give weak review boundaries. | **9** Explicit links expose gaps and preserve overlap. | **10** A planned spec can become the built description on the same page. |
| C · Folder rules | **5** Membership can change with no product-text diff. | **8** Most files need no edit, though exceptions interact. | **5** Matches reproduce exactly, but broad rules accept unrelated additions. | **5** Totals reconcile while misplaced files appear owned. | **7** Node state fits, but credible test evidence still needs explicit links. |
| D · Annotations | **5** The product sentence and its changed bindings appear in different files. | **8** Most edits stay local, but copied tags preserve stale intent. | **8** Declaration boundaries isolate unrelated edits where extraction works. | **8** Multiple tags preserve overlap, though unannotated parts of a claimed file remain coarse. | **7** Planned nodes fit the index, but evidence conventions span languages and frameworks. |
| E · Area files | **9** A single area diff shows the promise and its witnesses together. | **9** Small local edits avoid a central registry, though same-area edits can collide. | **9** Exact paths catch drift and selective anchors isolate known shared-file changes. | **9** Explicit claims give an auditable file partition and retain all owners. | **9** The same ID, promise, and test references survive both extensions. |

## Recommended storage contract

Use **E**. Its decisive advantage over one Markdown page per node is that a reviewer can read *Collections* and its neighboring promises in one ordinary Git diff. Its advantage over folder ownership is that adding a file requires someone to say which product behavior it serves. That matches the confirmed acceptance test. [Initiative map](../initiative-map.json)

### Complete authored schema

```ts
type Id = string                  // immutable repo-local lower-kebab-case
type Path = string                // exact, repo-root-relative POSIX path
type Nonempty<T> = [T, ...T[]]

type SourceRef =
  | Path                          // whole file
  | { path: Path, only: Nonempty<string> }  // named declarations

type TestRef =
  | Path                          // linked test file
  | { path: Path, only: Nonempty<string> }  // named suites or cases

type Capability = {
  title: string
  promise: string                 // one or two sentences of observable behavior
  parent?: Id
  entry?: Nonempty<SourceRef>     // where to start reading or invoking it
  implementation?: Nonempty<SourceRef>
  tests?: Nonempty<TestRef>
  docs?: Nonempty<Path>           // additional guides; promise is primary documentation
}

type AreaFile = Record<Id, Capability>
```

Load all `docs/capabilities/*.yaml` files as one map. File placement groups edits. IDs define identity and `parent` defines ancestry. Omit empty fields. A node with children may also have direct claims. A grouping-only node needs no invented entry point or test.

**Later extensions.** Add optional `state: planned | built` and `tasks: string[]`. A planned node can carry the future promise and no code. Its delivery PR changes the same promise to present tense and adds links. For evidence, extend an object-form test reference with what the check asserts and which boundaries it stubs. Keep actual run outcomes keyed to the revision and test case. There is a concrete reason for that separation: Visual Notes' pathway-start tests create a Prisma test client, replace the app's database binding, and skip the suite unless a test database is enabled. A generic `coverage: real` field would lose all three facts. [Database test](https://github.com/byronwall/visual-notes/blob/08093d850f1438dfd3f3495cc36941d2d3eb4509/app/src/server/pathways/pathway-start.db.test.ts)

### Full example across two areas

These are two complete example files. They illustrate a selected set of product promises, not an exhaustive inventory of Visual Notes. Other source stays visible as unclaimed until someone maps it.

**`docs/capabilities/collections.yaml`**

```yaml
collections:
  title: Collections
  promise: Organize ordinary notes into collections with typed properties.
  docs:
    - app/docs/collections.md

collection-views:
  parent: collections
  title: View collection rows
  promise: Show the same collection rows in different layouts.

board-columns:
  parent: collection-views
  title: Group notes on a board
  promise: >
    Group notes by a select or status property, in option order.
    Empty values and deleted options go in the No value column.
  entry:
    - app/src/components/collections/board/CollectionBoard.tsx
  implementation:
    - path: app/src/lib/collections/group.ts
      only: [canGroupBy, groupRows]
  tests:
    - path: app/src/lib/collections/group.test.ts
      only: [groupRows]
  docs:
    - app/docs/collections.md

calendar-dates:
  parent: collection-views
  title: Arrange notes on a calendar
  promise: >
    Show date ranges across the days they occupy.
    Moving a range preserves its duration and time of day.
  entry:
    - app/src/components/collections/calendar/CollectionCalendar.tsx
  implementation:
    - app/src/components/collections/calendar/MonthGrid.tsx
    - path: app/src/lib/collections/group.ts
      only: [monthGrid, layoutWeek, moveDate, shiftMonth, daysBetween]
  tests:
    - path: app/src/lib/collections/group.test.ts
      only: [calendar]
  docs:
    - app/docs/collections.md
```

**`docs/capabilities/pathways.yaml`**

```yaml
pathways:
  title: Pathways
  promise: Explore a question as a map of connected steps.

start-pathway:
  parent: pathways
  title: Start a map from a task or note
  promise: >
    Start a pathway from a task or note.
    Starting again reopens the existing active map for that source.
  entry:
    - path: app/src/services/pathways/pathways.actions.ts
      only: [startPathwayFromTask, startPathwayFromNote]
  implementation:
    - path: app/src/server/pathways/pathway-start.ts
      only: [startFromTask, startFromNote]
  tests:
    - path: app/src/server/pathways/pathway-start.db.test.ts
      only:
        - maps a task once and links it back
        - maps a note with its text in Goals & vibes

completed-steps:
  parent: pathways
  title: Follow a path through completed steps
  promise: >
    Hide completed steps while keeping their parents connected to their children.
    Dropped steps cut the path. Showing completed steps restores them to the map.
  entry:
    - app/src/components/pathways/PathwayGraph.tsx
  implementation:
    - path: app/src/lib/pathways/frontier.ts
      only: [frontier]
  tests:
    - path: app/src/lib/pathways/frontier.test.ts
      only: [frontier]
  docs:
    - app/docs/pathways-agent.md
```

The board and calendar get separate test groups in the same file. Pathways has a shallower hierarchy. `start-pathway` has a useful promise and tests without inventing a separate guide. The descriptions follow the checked-in examples and test assertions. [Collection tests](https://github.com/byronwall/visual-notes/blob/08093d850f1438dfd3f3495cc36941d2d3eb4509/app/src/lib/collections/group.test.ts) · [Completed-step behavior](https://github.com/byronwall/visual-notes/blob/08093d850f1438dfd3f3495cc36941d2d3eb4509/app/docs/pathways-agent.md)

### Exact lint and view rules

1. **Read the correct trees.** For a PR, use Compare's merge base and head. For a snapshot, read only the selected revision. Read manifests, paths, and source blobs from the same tree. A repo with no map opens normal Srcly. Removing the last map from an enrolled repo is a failing PR diagnostic.

2. **Validate the authored data.** Reject duplicate YAML keys, duplicate IDs across files, unknown fields, missing parents, cycles, empty text, and duplicate references within a role. Paths must identify tracked regular files beneath the repo root. Treat `[id].tsx` literally. Reject absolute paths, `..`, and wildcards. Match source anchors by declaration name and test anchors by static suite or case title. Zero or multiple matches fail with the path and candidates. A whole-file link works in any language.

3. **Use one code inventory.** Start with tracked source eligible for the Srcly scan, using the same filters for lint, snapshot, and diff. Size files classified as `code`. List tests, docs, styles, generated files, and other excluded classes separately with their counts. Validate role links against that inventory and its file classes. A test link means “linked test”; a pass, execution, and coverage each require further evidence. [Srcly file classification](../../../../server/app/services/file_classes.py)

4. **Fail new unclaimed code.** A new eligible code path at head must have a direct `entry` or `implementation` claim. Also fail when a surviving source file loses its last claim. Existing unclaimed code remains visible in snapshots. Editing it surfaces an unclaimed touched file in Compare. This allows adoption without making the first unrelated PR map the whole repo.

5. **Fail broken links and missing tests.** Every supplied reference must resolve at head. Every built node with direct source claims needs at least one direct, resolving test reference. A built leaf must have a direct source claim. A grouping-only parent can inherit a displayed test summary from descendants. List each deleted linked test or selected case using base evidence, even if the node retains other tests. Clearing a deleted link alone does not resolve that diagnostic. Show a replacement test, retire the capability, or explicitly explain why the remaining evidence covers the promise.

6. **Detect meaningful edits without a global whitespace rule.** For changed TS, TSX, and Python blobs, compare parsed structure within each selected declaration, or across the file for a whole-file reference. Ignore source positions and harmless formatting. Preserve literals, JSX text, statement boundaries, meaningful directives, and Python block structure. A blank line outside a literal passes. A changed space inside a displayed string can trigger review. In `group.ts`, changing only `moveDate` triggers the calendar claim. Editing an unselected declaration appears in the file diff with no asserted promise impact. If parsing is unsupported or fails, report **impact unknown** and request review. Never turn an unreadable blob into a clean result. Run these comparisons only for changed blobs and referenced anchors.

7. **Gate each affected promise individually.** A meaningful change inside a claimed region requires either a substantive update to that capability or a PR explanation that its promise still holds. I would accept a short, machine-readable PR-body line such as `Capability-unchanged: calendar-dates | moveDate | Extracted date arithmetic; duration and time are preserved.` The ID and changed reference must match the diagnostic. This exception can resolve a review request, never a stale pointer, new unclaimed file, or missing last test. YAML reformatting, key order, unrelated node edits, and freshness stamps satisfy nothing. When the capability's behavior changes, require a changed `promise` for that ID; it is the capability's own documentation. Show linked guides left untouched as a separate review cue. An unrelated README edit clears nothing.

   **This is the policy choice that matters most.** Deterministic lint can detect that `moveDate` changed. It cannot decide whether two implementations preserve duration for every input, or whether an edited sentence tells the truth. A scoped explanation lets the agent make that claim where the reviewer can challenge it. Requiring a permanent prose edit for every internal refactor would reward noise. For reproducibility, record the exact PR explanation used alongside the lint result.

8. **Suggest renames and require an explicit rebind.** A missing old path or anchor fails. Show a Git rename candidate, exact blob match, or uniquely matching declaration as a suggestion with its reason. An ambiguous match stays unresolved. The agent edits the path or anchor in the manifest. Compare retains old and new identities on their respective sides.

9. **Prove the treemap accounting.** For each eligible file with `k` direct claimant IDs, allocate `LOC / k` to each. Keep fractions through aggregation and round only for display. A parent adds its direct allocation to its children's allocations. Show direct allocation separately when drilling into that parent. Zero claimants sends all LOC to **Unclaimed**. Assert across the whole snapshot that **root capability allocations + unclaimed LOC = eligible LOC**. List unknown LOC separately. Opening a shared file shows all owners, their roles, and any anchors. Thus `group.ts` appears under both promises, contributes one file's worth of area, and makes no claim that exactly half its lines serve each behavior.

10. **Give agents and the UI the same result.** For each node return its ID, parent, promise, resolved references, direct and rolled-up size, and diagnostics. For each changed path return old and new owners, roles, and intersecting anchors on their respective sides. Report additions, removals, moves, promise edits, binding edits, and code-only touches distinctly. Later hunk grouping can consume those facts directly. If a hunk has two candidates or falls outside every named anchor, preserve that information.

### Three questions for the owner

1. **May an agent explain “the promise still holds” in the PR?** I recommend yes, scoped to the affected capability and reference. This makes internal refactors reviewable without training agents to rewrite accurate product descriptions.
2. **Does the capability promise count as the required docs update?** I recommend yes. Require a separate guide edit when the guide's instructions change. A mandatory second edit to a shared guide like `collections.md` would often add noise and would still say little about which promise changed.
3. **What should treemap area mean for a shared file?** I recommend an equal split among direct claimants, labeled **allocated LOC**, with all owners visible on inspection. If you want each box to mean “the code this capability primarily owns,” choose one explicit sizing owner per shared file instead. That choice changes what a large box tells you.