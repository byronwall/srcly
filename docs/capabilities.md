# Capabilities files

A capabilities file says, in human words, what a product does, and points at the code and tests behind each promise. It lives in the repo, next to the code. `srcly capabilities check` keeps it in lock step with the code: a PR that adds a code file no capability claims fails.

The design choice and its reasons are in the repo-understanding intent package (`docs/intent/repo-understanding/capabilities-schema.md`, PR byronwall/srcly#501). To draft a first map for a repo, use the agent recipe in [`skills/srcly-capabilities/SKILL.md`](../skills/srcly-capabilities/SKILL.md).

## Schema

Each product area is one YAML file, `docs/capabilities/<area>.yaml`. srcly reads every `.yaml` file in that folder as one map. A `.yml` file or a file in a subfolder is not read (the check warns about the first).

```ts
type Id = string                     // lower-kebab-case, unique across all area files; never renamed
type Path = string                   // exact repo-relative POSIX path to a file; no folders, no globs
type Ref = Path | { path: Path; only: string[] }
type CodeRef = Ref | { path: Path; only?: string[]; layer: string }  // layer: a [layers] name; see below
type TestRef = Ref | { path: Path; only?: string[]; scope: "subtree" }

type Capability = {
  title: string
  promise: string                    // 1–2 sentences of observable behavior; the capability's own docs
  how?: string                       // how it works: steps, data, interaction; a few sentences
  parent?: Id
  order?: number                     // integer place among its siblings; see below
  state?: "planned" | "built" | "untested"  // default built; a planned node may claim no code
  reason?: string                    // one line; required with, and only with, state: untested
  tasks?: string[]                   // planning IDs, such as TASK-0101
  entry?: CodeRef[]                  // where to start reading or invoking it: a route, a page, a CLI command
  implementation?: CodeRef[]
  tests?: TestRef[]
  docs?: Path[]                      // extra guides only
  uses?: Record<Id, string>          // a sentence of data flow for an edge the imports already make
}

type AreaFile = Record<Id, Capability>
```

- `promise` is the contract: what a person can do or see, short enough to test. `how` is the mechanism: the steps, the data that flows through, what calls what. Keep the mechanism out of the promise. For example, a pipeline step's promise is "Each line item gets the price its rule gives", and its `how` is "Step 2 of 4. Match each line item to its price rule, starting from the customer's region."
- The ID is the identity. The file only groups related edits, so moving a node to another file or parent changes one or two lines.
- Leave out empty fields. An empty list is an error.
- `scope: subtree` on a test marks an end-to-end test that proves the node and every node below it, such as a scenario test that drives a pipeline through its public entry. A descendant with no tests of its own passes `missing-test` through it. Its lines are counted apart, as "covered end to end", so the map still shows which steps have no test of their own. Only a node with children may use it.
- `state: untested` marks built code that has no tests on purpose, such as a dev script or a fixture generator. It needs a one-line `reason`. The node passes with a `missing-test` warning, the text output lists it under "Untested on purpose", and the app shows it as untested. A node with this state may not link tests: when a test arrives, remove the state.
- A node with children may also claim code.
- `layer:` on an `entry` or `implementation` ref places the whole file in that `[layers]` entry of `srcly.toml`, ahead of the globs, for every capability that claims the file. Use it only where a glob places a file wrong. A name that is not a `[layers]` entry, or two refs that place one file in two layers, is an `invalid-data` error.
- `order:` keeps an authored order, such as pipeline stages or the steps of a user journey. When every sibling (every child of one parent, or every root) has one, the Capabilities view lays them out in that order, smallest first, instead of by size. When only some have it, or two share a value, the view sorts by size and the check warns (`partial-order`).
- `only:` narrows a shared file to named parts:
  - In `entry` and `implementation`, each name is a declaration's qualified name in that file, from srcly's TS and Python symbol extractors: `groupRows` for a top-level function, `Store.bump` for a member. A TypeScript type and value with one name count as one declaration.
  - In `tests`, a name can also be a static test title: the literal first argument of `describe`, `it`, `test`, `suite` or `context`, with modifiers that still register a test (`.only`, `.skip`, Playwright's `test.describe.serial`) or a factory (`test.each(rows)("title")`, `it.skipIf(x)("title")`). Helpers such as `test.step` are not tests. A template literal with `${...}` is not static, and a commented-out test never counts. Python test functions and classes are declarations.
  - A name must match exactly one declaration or title in the file.
- Edges between capabilities come from the code, not the map: capability A uses B when a file A claims imports a file B claims (the TS and Python import graph, file level, so `only:` does not narrow it). `uses:` only labels an edge: `uses: {note-content-model: "Saves blocks through the content model."}`. A label with no import behind it is an `unbacked-use` warning; an area's label is backed by any import between the two subtrees. The import graph is built only when the map has a label.

Example (`docs/capabilities/collections.yaml` in Visual Notes):

```yaml
collections:
  title: Collections
  promise: Organize ordinary notes into collections with typed properties.
  docs:
    - app/docs/collections.md

board-columns:
  parent: collections
  title: Group notes on a board
  promise: >
    Group notes by a select or status property, in option order.
    Empty values and deleted options go in the No value column.
  entry:
    - app/src/components/collections/board/CollectionBoard.tsx
  implementation:
    - path: app/src/lib/collections/group.ts
      only:
        - canGroupBy
        - groupRows
        - rankForDrop
  tests:
    - path: app/src/lib/collections/group.test.ts
      only:
        - groupRows
        - rankForDrop
```

## Writing the YAML

Write every path and every `only:` name as a block list (`- item` on its own line), never inside `[ ]`. A flow list ends at the first unquoted `[`, `{` or comma: `entry: [app/src/routes/[id].tsx]` is invalid YAML, and `only: [persists a, b, and c]` is three names, none of them a test title. A title with a comma, a colon or a leading quote needs quotes as a block item (`- "persists a, b, and c"`). The check says "quote it" for both slips: a `[ ]` list that does not parse names the line, and `only:` items that, joined with ", ", match a real declaration or test title name that title.

## The check

```bash
uvx srcly capabilities check .                     # text, against the merge base with origin/main
uvx srcly capabilities check . --base main         # another base ref
uvx srcly capabilities check . --format json --out tmp/capabilities.json
```

Head is the working tree: tracked files and untracked files that Git does not ignore. So the check runs before a commit, and it sees a new file an agent has not added yet. Base is the merge base of `HEAD` with `--base` (default `origin/main`). `--no-base` skips the rules that compare two sides. The command exits 1 when any error is found. A repo with no area files passes with "nothing to check".

| Rule | Severity | Fails when |
|---|---|---|
| `invalid-data` | error | A file is not valid YAML, an ID repeats (in one file or across files), a field is unknown or empty, a `parent` is missing or loops, a `layer:` is not a `[layers]` entry or puts one file in two layers, or a path is not canonical (`./a`, `a//b`, `src/`, `\`). Brackets are legal, because `[id].tsx` is a route file. |
| `stale-pointer` | error | A path is not a file at head, or an `only:` name matches zero or several declarations or titles. The message lists the candidates. A Git rename, a case-only match (`Group.ts` for `group.ts`), a folder or a glob that matches files gets a suggestion. The check never applies it. |
| `unclaimed-new-code` | error | A code file added since base has no `entry` or `implementation` claim. Code that was unclaimed at base is allowed and shows as Unclaimed, so a repo can adopt the map one area at a time. A file Git sees as renamed is not new. |
| `missing-test` | error | A built node that claims code has no test reference that resolves to a test or fixture file. A README in `tests` does not count. Use `state: planned` for a node that is not built yet. A `scope: subtree` test on an ancestor counts. For a node with `state: untested`, it is a warning that shows the reason. |
| `map-removed` | error | Base had area files and head has none. |
| `base-missing` | error | The base ref or its merge base with `HEAD` is not available (a shallow clone, an unfetched ref). Fetch it, or pass `--no-base`. |
| `stale-guide-ref` | error | A guide names a capability ID that is not in the map, a path that is not a file at head, or an `only:` name that matches zero or several anchors. See [Guides](#guides). |
| `deleted-test` | review | A test file or case that the base map linked is gone at head. It is listed even when the node keeps other tests. It does not fail the check. |
| `unrelated-test` | warning | A linked unit test imports none of the code the node or its descendants claim, directly or through one file (the static import graph). An import through a barrel or `__init__` counts for the barrel too. End-to-end tests (`e2e/`, `playwright/`, `cypress/`), tests that import no repo file, and tests whose imports srcly cannot read are left out. A borrowed test makes the test numbers lie. |
| `oversized-leaf` | warning | A node with no children allocates more than 3,000 LOC or claims more than 30 files. Split it. |
| `shared-file` | warning | Several nodes claim one code file, and at least one claims it whole. Narrow each claim with `only:`, or claim it once on the parent. |
| `long-promise` | warning | A promise has more than 2 sentences. Move the mechanism to `how`. |
| `partial-order` | warning | Some siblings have `order:` and some do not, or two siblings share a value. The view then sorts them by size. |
| `not-code`, `not-a-test` | warning | A code role names a file that is not eligible code (it adds no LOC), or `tests` names a file that is not a test or fixture. |

The last four are map-quality rules: the map is valid, but not yet good. The text output counts them per rule and lists up to 10 **Next fixes**, taking the worst of each rule in turn (borrowed tests, oversized leaves, shared files, long promises; largest LOC first).

"Code" is a file in srcly's scan whose file class is `code` (`server/app/services/file_classes.py`), the same files the treemap shows; a `[classes]` glob in `srcly.toml` overrides the built-in rules.

## Claim and suggest

The schema has no folders or globs, so a new file is always flagged. Two commands write the explicit paths for you:

```bash
uvx srcly capabilities claim board-columns app/src/lib/board --tests app/src/lib/board
uvx srcly capabilities claim calendar-view app/src/lib/collections/group.ts::moveDate
uvx srcly capabilities suggest            # YAML to review, with a reason per file
uvx srcly capabilities suggest --write    # accept every suggestion
uvx srcly capabilities suggest --format json
```

- `claim <id> <folder>` appends each code file in the folder (and its subfolders) that no capability claims to the node's `implementation`. `--tests <folder>` appends each test or fixture file there that no capability links to its `tests`. Files another capability claims are skipped and listed. It prints the files and the LOC it adds. It refuses to give a built node its first code when no test would then prove it (pass `--tests`), and to link tests to a node with `state: untested`.
- `claim <id> <file>::<name>` adds one declaration to the node's `only:` list for that file: into its existing `{path, only}` item, or as a new `implementation` item. The name must match exactly one declaration (the same rule as `only:`). It refuses a file the node already claims whole. The edit is checked the same way as `claim`'s.
- `suggest` proposes one owner for each unclaimed code file. A capability scores for each of its files that imports the file (twice), each of its files the file imports, and the commits the file changed in with its files (the last 1,000 commits, without sweeps of more than 40 files). A file that the files of several capabilities import goes to their nearest common ancestor. With no common ancestor and 3 or more of them, it is plumbing: listed, not placed. A file placed in one round can place the files only it links to in the next. Then each placed file is judged again against the whole batch, so a later importer can move it to a common ancestor or to plumbing. Each line says why, and `close:` names a runner-up within 25%. A file with no link stays unplaced.
- Both edit the area file as text: new lines go after the list's last item, a flow list (`[a, b]`) becomes a block list, and every other line, comment, key order and line ending stays. The edited file must parse to the old document plus those paths, or nothing is written. A file with YAML anchors, or a flow list with comments inside, is refused: edit it by hand.
- The folder is read from the repository root or from the current folder. When both name different folders that hold files, the command asks which one.
- A built node that claims no code needs no test. When `suggest` gives such a node code and it has no test (its own, or an ancestor's `scope: subtree` one), `--write` leaves that node out, plans the batch again without it (so no written file leans on a pick that is not written), and names it. Link a test, then run it again. All area files are checked before any is written.

## Guides

The map is the inventory: it covers the code, and the check keeps it honest. A guide is the explanation: a walkthrough of one subsystem ("how a note is saved"), in its own order, with its own prose. It points into the map and owns no coverage, so adding a guide changes no size, share or rule.

Write each guide as `docs/capabilities/guides/<name>.yaml`. The file name (lower-kebab-case) is the guide's ID.

```yaml
title: How a note is saved
intro: >
  What happens between a keystroke and a row in the database. Read the sections in order.
sections:
  - title: Autosave from the editor
    text: >
      Typing schedules a save. A failed save retries and keeps the draft.
    capabilities: [note-save-safety]        # canonical capability IDs
    code:                                   # or anchors straight into the code
      - path: app/src/services/docs.actions.ts
        only:
          - saveDocContent
  - title: One write, under a row lock
    text: >
      writeNoteContent merges a stale write block by block.
    code:
      - path: app/src/server/notes/note-write.ts
        only:
          - writeNoteContent
      - app/src/lib/note-content/merge.ts   # a plain path names the whole file
```

| Field | Required | Meaning |
|---|---|---|
| `title` | yes | The question the guide answers. |
| `intro` | no | One paragraph: what the reader learns and how to read it. |
| `sections` | yes | The steps, in reading order. Each has a `title`, its `text`, and `capabilities`, `code` or both. |

A `code` item is a path, or `{path, only}` with declaration names (in a test file, test titles), as in an area file. The check resolves every reference at head. A capability ID that is not in the map, a path that is not a file, or an `only:` name that matches zero or several anchors is a `stale-guide-ref` error, with a suggestion when one is close. A guide with bad fields is `invalid-data`.

The JSON lists each guide under `guides` (`id`, `file`, `title`, `intro`, `sections`). Each section carries its resolved `capabilities` and `code` and `nodes`: the capabilities it shows, in order. A section's IDs come first, then the capabilities that claim its code. For an `only:` anchor, those are the capabilities that claim the whole file or share a name with it. In the app, the guide picker beside the area breadcrumb lists the guides. Picking one (`guide=` in the URL) shows its sections in order in the rail and dims the rest of the map; pointing at a section lights only its capabilities.

## File descriptions

A file that already says what it does carries that text into the map. The description is the first sentence of a Python module docstring, or of the leading `/** ... */`, `/* ... */` or `//` comment block of a TS or JS file. "Leading" means before any code. A shebang, blank lines, tool pragmas (`// @ts-nocheck`, `/* eslint-disable */`, `/** @jsxImportSource ... */`) and a license banner are skipped. A JSDoc `@file` tag's text counts; the block ends at any other tag. A file with no description shows nothing, never a placeholder.

The rail, the file tile's hover card, `explain --capability` and `--format json` show it. Each node reports the share of its own claimed code files that have one (`descriptions`), and the text check prints it per capability as `described k/n`.

### Generated summaries

For a claimed code file with no description, an agent can write a one- or two-sentence summary. srcly holds no model keys, so it never writes one itself:

```bash
uvx srcly describe . --out tmp/pack.md                  # a prompt pack: every claimed code file with no description
uvx srcly describe . --capability notes --out tmp/pack.md   # only this capability and its children
uvx srcly describe . --apply tmp/answers.json           # store an agent's answers: [{path, hash, summary}]
```

The pack lists each file with its path, its content hash, the capabilities that claim it, and its text (the first 400 lines). It leaves out a file that has a current summary, and asks again for one whose summary may be stale. The answers go to srcly's cache (`<cache>/summaries/`, next to the analysis cache; `SRCLY_CACHE_DIR` moves it), never into the repo. Each summary is stored with the hash of the text it describes. Each answer must carry the `hash` from the pack: when the file changed after the pack, its summary is stored as stale. A path that resolves outside the repo (a symlink) is never packed or stored.

The rail, the file card, `explain --capability` and the JSON show a summary only where the file states no description, as `summary` (`text`, `generated: true`, `stale`). The hash is SHA-256 of the file's bytes. `stale` is true when it no longer matches: the file changed after the summary was written, so the app marks it "generated · may be stale" until it is written again. A current one is marked "generated". Each node's `descriptions` also counts `summarized` (files with a generated summary) and `stale`.

## Sizing

Each eligible code file gives `LOC / k` to each of its `k` direct claimants. This is "allocated LOC": a shared file adds one file's worth of area in all, and makes no claim that half of its lines serve each owner. `entry` and `implementation` of one node count once. Tests and docs add no area. A parent's total is its own allocation plus its children's totals. Unclaimed code is its own box.

The check asserts that the roots' totals plus Unclaimed equal the eligible LOC, and the result says so (`loc.invariant_holds`).

LOC is the default measure. Three more per-file counts from srcly's scan are allocated the same way (`value / k` per claimant), so each adds up on its own, and the check prints the invariant line for each:

| Measure | Per file |
|---|---|
| `loc` | The scan's line count, as the treemap shows it (how comments count depends on the language's analyzer). |
| `complexity` | The sum of the cyclomatic complexity of the file's functions. |
| `functions` | Functions, methods and components (the scan's `function_count`). |
| `files` | 1. |

A file the scan does not count functions in (an unsupported language, or a skipped file) has no `complexity` or `functions` value: it adds 0, its rows show `null`, and `measures.<m>.unmeasured_files` counts it, so a reader can see when a total undercounts.

The Capabilities view's **Size by** control picks one, and box areas and the header totals follow it.

## Footprint

`footprint` sizes a change by the code it depends on, not by the screens it adds. Name the symbols the change touches, or the capabilities, or both:

```bash
uvx srcly capabilities footprint . --symbols app/src/lib/soccer/fixed-game.ts::POSITIONS,app/src/lib/soccer/fixed-game.ts::SEGMENTS
uvx srcly capabilities footprint . --capabilities coach-accounts,sign-in
uvx srcly capabilities footprint . --symbols SEGMENTS --format json
```

- A **symbol** (`file::Name`, or a bare name for every declaration with it) reaches its declaring file and every file that references it, from the symbol index that `srcly refs` reads. With the TypeScript checker, a read of a member declared in it (`position.key` of an element of `POSITIONS`) counts too, so the checker finds more files than a search for the name. Without Node or the engine, tree-sitter matches names and the output says so.
- A **capability** reaches the code files it and its children claim.
- For each, and for the union: code files, reference lines outside tests, the scan's whole-file LOC (not allocated LOC: a change opens the whole file), the test files that reference a symbol, and the capabilities that claim any of the files. Then every test to run, with its reason (`srcly refs` lists the same).

A journeys proposal names the same things in `touches:` and `concepts:`, and `srcly journeys show` prints these numbers beside its guessed size ([`docs/journeys/README.md`](journeys/README.md)).

## JSON output

`--format json` gives agents and the UI the same facts the text shows:

- `ok`, `status` (`checked` or `no-map`), `counts` by severity, `base` (`ref` and `sha`) or `base_note`.
- `loc`: `eligible`, `claimed` (and `claimed_exact` as `[numerator, denominator]`), `unclaimed`, file counts, `claimed_pct` and `invariant_holds`.
- `measures`: the same `eligible`, `claimed`, `claimed_exact`, `unclaimed`, `invariant_holds` and `unmeasured_files` for each measure (`loc`, `complexity`, `functions`, `files`).
- `nodes`, depth-first from each root: `id`, `file`, `title`, `promise`, `how` (null when absent), `parent`, `order` (null when absent), `children`, `state`, `reason` (null unless `untested`), `tasks`, `docs`, `refs` (each with `role`, `path`, `exists`, `class`, `resolves`, whole-file `loc`, `complexity`, `functions` and `files` for a code file, for `only:` each name's `resolved` anchor or its `candidates`, and `description` when the file states one), `descriptions` (`files` and `described`: the node's own claimed code files, and how many state what they do), `loc` (`direct`, `total`, `total_exact`, `files`, `shared_files`), `measures` (`direct` and `total` for each measure) and `tests` (`linked`, `resolved`).
- `roots`, `diagnostics` (`rule`, `severity`, `message`, and `file`, `node`, `path`, `suggestion` when known).
- `guides`: each guide with its sections resolved. See [Guides](#guides).
- `descriptions` for the whole map: claimed code files, and how many have a description.
- With no map (`no-map`), `loc` has only `eligible` and `eligible_files`, and `measures` and `unclaimed` list all eligible code as unclaimed.
- `unclaimed` (largest first, with `loc`, `complexity`, `functions` and `files`; `new` marks a file added since base) and `shared` (files with several owners).
- `layers`: the `[layers]` rules from `srcly.toml` at the Git root (`name`, `globs`, in file order), or null without any. With rules, each node's `loc` adds `layers` (its rolled-up LOC per layer, largest first; a file goes to its `layer:`, else to the first layer with a matching glob) and `unlayered`; the two add up to `total`. Every ref has `layer`: its file's layer, or null when no rule places it (or the repo has no `[layers]`). `config_errors` lists `srcly.toml` problems, such as a `[classes]` name that is not a class.
- `next_fixes`: up to 10 map-quality diagnostics in the order the text shows, each with `loc` (the LOC behind it). Each node's `quality` has `issues` (its count of map-quality warnings; a shared file counts once for each owner) and `rules`.
- Each node's `tests` also carries `unit_lines` and `e2e_lines` (the lines of each resolving test reference: the named suites or cases when `only:` narrows the file, else the whole file; a path under `e2e/` or named `*.spec.*` is e2e) and `lines_per_100_loc` against the node's own allocated LOC. It measures what is linked, not coverage. `inherited_from` lists each ancestor's `scope: subtree` test (`node`, `path`, `resolves`), and `inherited_lines` is their size; neither is in `lines_per_100_loc`.

## Change shape

```bash
uvx srcly capabilities shape . --base main                  # the working tree against its merge base with main
uvx srcly capabilities shape . --base <sha>^1 --head <sha>  # one merged PR
uvx srcly capabilities shape . --base main --format json
```

`shape` turns the lines a change adds and deletes into cells: area × layer. The area is the root capability above each claimant, and the layer is the file's `layer` from the check. A file's lines split equally among the capabilities that claim it as code, as its LOC does. Test and docs files, and code that no capability claims, are listed as outside the map and never reach a cell. `--base` takes a ref or `pr` (the merge base with the default branch, the default), `commit` or `week`; `--head` defaults to the working tree, where an untracked file that Git does not ignore counts as added lines, as the check reads it (the Changes lens counts it the same way).

The label reads the cells with one rule (`lenses.py` `change_shape`):

- **vertical**: one area holds 80% or more of the changed lines in the map, across 3 or more layers.
- **horizontal**: one layer holds 80% or more, across 3 or more areas.
- **local**: one area holds 80% or more, across 1 or 2 layers: a fix or a polish pass inside one feature. A change that is also horizontal reads horizontal.
- **mixed**: anything else. The output gives the areas × layers count.

Unlayered lines count in the shares, but they are never a layer, so an area whose lines have no layer at all reads local. When the vertical and horizontal rules both hold, the larger share wins. With no map, no `[layers]`, or no changed line in the map, the label is null and `reason` says why. When the map has errors, the text says how many: a `layer:` the check rejects reads as the globs' layer. The JSON has `label`, `reason`, `rule`, `map_errors`, `shares` (the largest `area` with its share and its `layers`; the largest `layer` with its share and its `areas`), `lines`, `areas`, `layers_touched`, `cells` (`area`, `layer`, `added`, `deleted`, largest first), `outside` (`tests`, `docs`, `unmapped`: `files`, `added`, `deleted`) and `bands` (empty for now).

## In agent output

Each of these reads the check's result, and appears only when the repo has area files.

- `srcly report`: `report.md` gets a **Capabilities** section: the claimed share, the 10 weakest-tested capabilities (linked test lines per 100 LOC of own code), and the highest-scoring file of up to 25 capabilities.
- `srcly explain . --capability <id>` (text or `--format json`): the promise, files, tests and test lines per 100 LOC, children, check findings, and the top three refactor targets among its files and its children's.
- `srcly refs` and `srcly impact` (text, and the `capabilities` and `tests` keys of JSON): **Capabilities touched** and **Tests to run** for the declaring file and its callers (`server/app/services/affected.py`). A capability is listed when it claims one of those files; a code file none claims is listed as unclaimed. A test is listed when a touched capability links it (or an ancestor's `scope: subtree` tests), or when it imports or `vi.mock`/`jest.mock`s one of the files directly; each reason is named. Without a map, only the tests; with a map that has errors, no file is called unclaimed. `impact` joins the files `refs` gives for the same declaration (from the Git root, or from `--root` as `refs` does from its folder); a position, or a use whose line declares nothing, joins the files the impact lists. `explain --at` names the same importing and mocking test files in its Tests line.
- `srcly compare` and `srcly changes` (text and the `capabilities` key of `--json`): **Capabilities touched**. The map and sizes are the head's. A capability is listed when code it claims changed, or when the change touches a file whose linked test was deleted. The share uses the rule of the app's "Changed since" lens over the net base → head lines (`changes` reads that diff in both modes, not the chunk list, whose `touched` totals count churn; like the rest of `changes`, it leaves out upstream merges). Unlike the lens, these commands follow a rename, so a moved file counts only its edited lines, and a working-tree head counts untracked files.

## In the app

When a repo has area files, srcly opens on the **Capabilities** view: each product area is a box of its capabilities, sized by allocated LOC, with Unclaimed as its own hatched box. A capability's color is its linked test lines per 100 LOC: none, under 5, 5 to 25, or 25 and more. Select one to read its promise, files and tests, and open any file at its anchor. `GET /api/capabilities?path=<repo>` serves the same result as `--no-base --format json`. **Color by** picks what the color answers, and each count on the switch names its unit (`19 weak`). Tests (default): no linked test, or under 5 test lines per 100 LOC; unclaimed code links no test, so the legend counts its files and LOC and the rail ranks it among the untested. Changes: the share of each capability's code changed since a base (`GET /api/capabilities/changed`), or over the last 30 or 90 days (`capbase=d30`/`d90`, every commit in the window from `GET /api/capabilities/history`). Blast radius: capabilities that 10 or more others import (25+ is widest; the panel says how many of them have capabilities inside). Select a file of the capability (its tile, or its row in Files) and the lens counts that file's importers only: the capabilities that claim an importer, its own included, ringed on the map (`importers` of `GET /api/capabilities/edges`). Changes with: for the selection, the capabilities that changed in the same first-parent commits, in 25% (often) or 10% (sometimes) of its commits and at least 3 (`GET /api/capabilities/together`; commits that touch more than 20 capabilities are left out); unclaimed files that pass the same two thresholds are listed under the capabilities as `unclaimed: <file>`. Risk: the worst function's CCN over the capability's files and its findings per 1,000 allocated LOC, from the scan (high at CCN 40 or 15 per 1,000; elevated at CCN 30 or 10). Ownership: who changed each capability's own code over the history window (last 30 or 90 days, `capwin=`; `GET /api/capabilities/history`, mailmap applied; a shared file's lines split among its claimants), colored by the top author's share (one person at 80%, mostly one at 60%); the card and inspector list the top three authors and the CODEOWNERS owners of its files, and a capability whose code did not change in the window is n/a. Layer (only when `srcly.toml` has `[layers]` rules): each capability in its largest layer's hue, deeper as that layer's share grows, with a thin bar of its layer mix along the tile's foot; the count is the capabilities with code in more than one layer, and code no rule matches stays neutral. `srcly.toml` problems (`config_errors`) show at the top of the rail. Map quality: each capability's map-quality warnings (`quality.issues`; 3 or more is the darker level), and the rail lists the check's `next_fixes` in its order. Under Tests, a `state: untested` capability is grey and reads "Untested on purpose" with its reason, and one with no test of its own that a parent's `scope: subtree` test proves reads "covered end to end", never "No test"; the rail splits its own test lines from the inherited ones and lists the parent's tests. A lens with no data says why by name; a capability is never shown as 0. A selection rings what imports it (cyan) and what it imports (dashed) and fades the rest; **Show links** (`links=1`) draws its neighborhood instead of the map: users, the selection with its two-way partners, and what it uses, each grouped by area and only as large as its tiles need. The rail's **Map health** lists capabilities with no resolving `entry` and capabilities that share files. The inspector lists what a capability uses and what uses it, with import counts and any `uses:` label, from `GET /api/capabilities/edges?path=<repo>` (`from` imports `to`; a capability whose files the import graph does not read is in `na` with the reason). Siblings that all have a distinct `order:` keep that order, laid out by binary splits, and each box shows its place number. **Size by** (`size=` in the URL) picks what a box's area is: LOC (default), summed complexity, functions or files; box numbers, the rail's totals and the claimed share follow it. A capability tile that has children outlines them inside its box, sized by the same measure, with its own files as one dashed box, and its number reads `+N children`; a tile too small for the outlines keeps the badge. A file a capability claims through `only:` draws as one tile per named declaration, sized by its own lines and opening at it; what they leave of the capability's share of the file is one hatched "rest of" tile, so the sizes still add up. Select a file tile, and the inspector lists the file's declarations (`GET /api/capabilities/declarations`) with the capabilities that claim each one; check some, pick a capability under **Assign**, and the view writes them into its `only:` list (`POST /api/capabilities/claim`, the same edit as `claim <id> <file>::<name>`) and reads the map again. **Test gaps 2x2** (`plot=gaps`) replaces the map with a 2x2: one point per built capability with code of its own, churn (lines changed in the window per 100 LOC of its own code) across, linked test lines per 100 LOC up, cut at 50 and 5 (drag to move). "Add tests here" is high churn with thin tests; the rail lists the picked quadrant, most churn first. A `state: untested` capability stays off the plot. Unclaimed code is one ring per folder, as the map splits it, at 0 test lines. A repo with no area files opens on the treemap; its Capabilities view shows how much code there is to map and links to this page and the drafting recipe.
