---
name: srcly-capabilities
description: Draft or update a repo's capabilities files (docs/capabilities/*.yaml) from Srcly's facts, and keep them passing `srcly capabilities check`. Use when asked to map what a product does, write a first capabilities map for a repo, or fix a failing capabilities check after a code change.
---

# Srcly capabilities

A capabilities map says, in human words, what the product does, and points at the code and tests behind each promise. The schema and the check's rules are in Srcly's `docs/capabilities.md`. Read it first.

## Update the map in a PR (every code change)

1. Run the check from the repository root:

   ```bash
   uvx srcly capabilities check .
   ```

2. Fix each error:
   - `unclaimed-new-code`: add the new file to the `entry` or `implementation` of the capability it serves. If it serves a new behavior, add a node with a `promise` and a `tests` entry.
   - `stale-pointer`: rebind the path or the `only:` name. Take the suggestion only when it is right; the check never applies it.
   - `missing-test`: link the test that proves the promise. If none exists, write one, or set `state: planned` when the behavior is not built. Real code that has no test on purpose (a dev script, a seed generator) gets `state: untested` and a one-line `reason:`. Never link a test that does not exercise the code.
3. When the code changes what a capability does, edit its `promise` in the same PR. The promise is the capability's docs.
4. Read each `deleted-test` review item. Say in the PR body why the remaining tests still prove the promise, or add a replacement.

## Draft a first map

The goal is a map a person can read in 10 minutes and say "yes, that is the product". Coverage comes second. Unclaimed code is honest; a capability invented to claim a file is not.

### 1. Gather the facts

Run these from the repository root. Each one reuses Srcly's saved analysis.

```bash
uvx srcly report . --out .srcly --format both     # folders, sizes, file classes ("Not ranked as code")
uvx srcly explain .                                # top folders by size
uvx srcly explain . --at app/src/routes            # one folder: its files, largest first
uvx srcly explain . --at app/src/lib/x.ts          # one file: its declarations, to pick only: names
uvx srcly refs groupRows .                         # where a declaration is used, tests included
```

Also read the repo's own words: `README.md`, `docs/`, the routes or pages folder (each route is a user-visible screen), and the test names (`describe` and `it` titles say what the authors think the product does).

### 2. Choose the areas

- One area file per product area a user would name: notes, people, tasks, search. Not one per folder.
- About 5 to 15 areas for an app. Each area has a root node and 2 to 10 children. Go deeper only where the code is large or the behaviors differ.
- Name IDs for the behavior (`board-columns`), not the file (`collection-board-tsx`). IDs never change after the first PR, so choose them with care.
- Plumbing that serves every area (the UI kit, theme, database client, auth) can be its own area, such as `app-shell`, when it has a promise a user sees ("sign in with a passkey"). Otherwise leave it unclaimed.

### 3. Write each node

- `promise`: 1 or 2 sentences of observable behavior, in the user's words. Say what a person can do or see, and the rule that matters ("Empty values go in the No value column"). Do not describe the code ("uses a reducer").
- `entry`: where a reader starts: the route, page or top component, the API router, the CLI command, the MCP tool file.
- `implementation`: the files that do the work. List each file. No folders, no globs.
- `tests`: the unit and end-to-end tests that prove the promise. A node that claims code needs at least one.
- A scenario test that drives a whole pipeline through its public entry goes once on the pipeline's node, as `{path: ..., scope: subtree}`. Its steps then need no copy of it. Link a step's own unit tests when they exist.
- `only:`: use it when a file serves two capabilities. Name the declarations (`explain --at <file>` lists them) or, in a test file, the `describe` or `it` titles. A file that one capability owns needs no `only:`.
- Write every path and `only:` name as a block list (`- item` on its own line), never inside `[ ]`. A path such as `routes/[id].tsx` is invalid YAML in a `[ ]` list. A test title with a comma (`persists a, b, and c`) becomes three names there, and the check reports three `stale-pointer` errors. If you must quote a title, write it as `- "persists a, b, and c"`.
- `docs`: only a guide with its own steps. The promise is already the docs.
- Leave out empty fields. Do not add `state: built`; it is the default.
- Code with no tests: claim it anyway, with `state: untested` and a one-line `reason:` ("Dev seed script; it only runs by hand"). Do not borrow an unrelated test, and do not leave the code unclaimed to dodge `missing-test`.

### 4. Claim folders and review suggestions

Do not hand-type file lists or write a generator script. Once each area has its nodes:

```bash
uvx srcly capabilities claim <id> <folder> --tests <test folder>   # one folder that one capability owns
uvx srcly capabilities suggest > tmp/suggest.yaml                  # an owner and a reason for each unclaimed file
```

- Use `claim` for a folder that serves one capability. It skips files that another capability already claims.
- Read each `suggest` line. Accept a reason that is true ("imported by 4 of its files"), and move or drop a line where a weak reason or a `close:` runner-up picked wrong. Accept them all with `suggest --write` only after that read, then fix the lines you disagree with in the YAML.
- The "Shared plumbing" list is code that many unrelated capabilities import. Put it in a shared area with a real promise, or leave it unclaimed.

### 5. Loop with the check

```bash
uvx srcly capabilities check . --no-base
uvx srcly capabilities check . --no-base --format json --out tmp/capabilities.json
```

- Fix every error. Each message names the file, the node and the fix.
- Read `unclaimed` in the JSON, largest first. For each large file, claim it under the capability it serves, or decide that it is plumbing and leave it.
- Read `shared`: a file with many owners usually needs `only:` names, or it belongs to the parent.
- Work through **Next fixes**: replace a borrowed test (`unrelated-test`) with the test that exercises the code, or `state: untested`; split an `oversized-leaf`; narrow a `shared-file`; cut a `long-promise` to 1 or 2 sentences.
- Stop when the main areas are mapped and the check passes with zero warnings, or with each remaining warning named in your report with a reason. "The check passes" is not enough: PASS prints with warnings. A `unrelated-test` warning on a test you linked usually means the link is wrong; fix it. Report the claimed and unclaimed LOC (`loc.claimed`, `loc.unclaimed`, `loc.claimed_pct`) and the largest unclaimed files, so the reviewer sees what is left.

### 6. Write a guide (optional)

When the user asks how one subsystem works ("how is a note saved?"), write a guide instead of reshaping the map. Put it in `docs/capabilities/guides/<name>.yaml` (format in `docs/capabilities.md`, Guides): a `title` that is the question, a short `intro`, and 3 to 7 `sections` in the order a reader follows the work. Each section names the capability IDs it walks through, or `{path, only}` anchors for the one function that does the step, and says in plain words what happens there and what it hands to the next step. Name functions the reader will see in the code. Run the check: a `stale-guide-ref` error names any reference that does not resolve.

### 7. Fill in file descriptions (optional)

`descriptions` in the JSON says how many of each capability's claimed code files state what they do (a module docstring, or a leading header comment in TS/JS). When few do and the user wants the view to explain each file:

```bash
uvx srcly describe . --out tmp/describe-pack.md     # add --capability <id> for one area
```

Read the pack and write `tmp/describe-answers.json`: one `{path, hash, summary}` per file, `path` and `hash` copied from the pack, `summary` one or two plain sentences on what the file does. Then store it with `uvx srcly describe . --apply tmp/describe-answers.json`. The summaries live in Srcly's cache, not the repo, and show as generated. Do not write summaries into the area files.

### 8. Draft layers (optional)

Layers cross the areas: data at the top, UI at the bottom, where a user comes in. With them, `srcly capabilities shape` reads a change as area × layer cells and labels it vertical, horizontal, local or mixed. They live in `srcly.toml` at the Git root, not in the area files.

1. Pick 3 to 6 layers that the repo's own folders and file names already show. A web app often has `data` (schema, store and DB modules), `surface` (API routes, server functions, MCP tools, CLI scripts, sockets), `transforms` (server and shared logic), `helpers` (hooks, utils, client stores, theme) and `ui` (routes, components, layout). Name each for what its files do, not for a folder.
2. Write `[layers]` in order, top (data) to bottom (UI). The order is also the match order: a file goes to the first layer with a glob that matches it. So put a layer of narrow globs (file suffixes such as `**/*.queries.ts`, one named file, a named folder) above a layer of broad folder globs (`app/src/server/**`). If a broad glob in an upper layer would swallow a lower layer's files, move the narrow layer up, or name the upper layer's folders one by one.
3. Globs are Git-root paths with `pathlib` rules: `*` stays in one folder, `**` spans folders. There is no negation.
4. Check the placement:

   ```bash
   uvx srcly capabilities check . --no-base --format json --out tmp/capabilities.json
   ```

   Each ref in `nodes` has `layer`, and each root's `loc.layers` and `loc.unlayered` sum its code by layer. Read the claimed files layer by layer, and list each file you would place in another layer. Fix a group of them with a glob. Fix one file with a single-file glob in a layer above the one that swallows it, or with a `layer:` on its ref only when the right layer is below that glob:

   ```yaml
   implementation:
     - path: app/src/lib/theme-mode.ts
       layer: helpers   # app/src/lib/** puts it in transforms
   ```

5. Stop when claimed code has no `unlayered` LOC and you disagree with only a handful of files. Say in the PR how many you disagree with and which layer each one should be in. Mark the table as an agent draft in a comment, so a person knows to edit it.
6. Try the label on a recent merge: `uvx srcly capabilities shape . --base <sha>^1 --head <sha>`. A feature PR that crosses 3 or more layers should read vertical, a fix inside one feature local, and a sweep across features (a rename, a shared fix) horizontal. If one does not, read its cells: a wrong layer is usually a glob in the wrong order.

### 9. Hand it to a person

Ask the reviewer to read two areas: the one the product is known for, and the largest one. The question is "do these promises describe the product?", not "is every file claimed?".
