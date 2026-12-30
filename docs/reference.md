# srcly reference

Deep notes on how the headless commands and the analysis engine behave. The [README](../README.md) is the short tour; the [CLI guide](https://byronwall.github.io/srcly/docs/cli/) lists each command. Metric definitions are on the site's [Reference](https://byronwall.github.io/srcly/#reference), generated from srcly's own metric catalog.

## Headless commands in depth

srcly can also run without opening the UI and emit agent-ready artifacts:

```bash
uvx srcly report . --out .srcly
uvx srcly scan . --out .srcly/tree.json
uvx srcly hotspots . --metric complexity --limit 25
uvx srcly explain . --at client/src
uvx srcly explain . --at "client/src/App.tsx::App"
uvx srcly explain . --capability <id>   # with docs/capabilities/*.yaml
uvx srcly changes . --window 7d
uvx srcly commands --json   # every command and its flags
```

`uvx srcly --help` lists every headless command. `uvx srcly commands --json` gives each command's flags, for agents. srcly installs from PyPI (`uvx srcly` or `uv tool install srcly`), not npm.

`srcly changes` lists the code chunks a branch or a time window edited (`--window branch|24h|7d|custom`, `--mode touched|net`), with before → after complexity and what to review first. The app shows the same result in its **Changes** view.

By default, `uvx srcly report` writes compact artifacts intended to be safe for agents to inspect:

- `report.md` — human-readable summary, the top files and functions by one metric (`--metric`, default the profile's lead metric, e.g. `complexity`), the profile's findings queue, and a compact tree breakdown.
- `findings.json` — machine-readable code-quality findings with metric evidence and agent prompts.
- `tree.summary.json` — compressed tree for quick agent context.
- `hotspots.json` — ranked metric hotspots.
- `findings.top.json` and `action-plan.md` — the first findings to load, and the review tasks they suggest.
- `manifest.json` — the revision, scan state and checker coverage behind the report.
- `size_budget.json` — the baseline that `srcly check --ratchet` reads.
- `metrics.schema.json` — metric definitions and interpretation hints.
- `agent-skill.md` — reusable guidance for agents consuming the report.

Add `--quadrant <preset>` (`activity`, `blast_radius`, `component_weight`, `comment_noise`, `findings`) to place every file, function or component in a named 2x2: `report.md` gains a section listing each quadrant's members, worst first, and `quadrants.json` holds the full lists. `--quadrant-cohort` picks the point type. The same presets drive the UI's **2x2** view next to the treemap, where the cut-offs can be dragged.

```bash
uvx srcly report . --out .srcly --quadrant activity
```

**Findings** (`finding_count`, `error_count`) come from lint and type checkers, with no setup. If the project has `node_modules/.bin/tsc` and a tsconfig, srcly runs `tsc --noEmit` per project, and it runs `eslint` when the project has eslint and a config. Python files always get `ruff`, which ships with srcly. It uses the project's ruff config when there is one, otherwise a small set of bug-finding rules labelled "srcly defaults". Every TS file gets srcly's own rules: explicit `any`, `@ts-ignore` without a reason, `@ts-nocheck`, and chains of non-null assertions. A project eslint with the matching rule on reports the same place under its own rule name too. Each tool runs in the background with a timeout. A tool that is missing, fails or times out leaves its files N/A with the reason, never 0. The code viewer lists each finding with its rule and the tool that reported it.

**Data flow** (routes, value flow, function effects) runs srcly's bundled engine with Node.js 18 or newer from your PATH (set `SRCLY_NODE` to pick one). Without Node it shows N/A with the reason; the rest of srcly works without it. `srcly report` and the app also run the data-flow facts (dropped promises, impossible defenses, repeated forks, outside writes, I/O sites, implicit state) for TypeScript projects. `srcly report --dataflow` adds the render-path report, `dataflow.md` (minutes on a big app). `srcly report --no-dataflow` skips them all, and `SRCLY_DATAFLOW_AUTO=0` turns off the app's background check.

`report` is quiet by default and prints a compact summary: the artifacts, the top findings and the `Analysis:` line. Add `--verbose` when you want per-file scan progress on stderr:

```bash
uvx srcly report . --out .srcly --verbose
```

Add `.srcly/` to your `.gitignore`, or pass `--out` a folder outside the repo: srcly warns when it writes output that Git does not ignore.

Use `uvx srcly scan . --out .srcly/tree.json` or `uvx srcly report . --include-tree` when you need the full raw tree. Use `--include-dependencies` to add the TypeScript/TSX dependency graph artifact.

In a Git worktree, the tree, Imports and Symbols start from the same Git-listed files: tracked files stay visible even if they match an ignore rule; ignored untracked files do not. Imports and Symbols then limit the list to supported JavaScript, TypeScript and Python source up to 1 MB, excluding `.d.ts`, entries in hidden or pruned directories such as `node_modules`, and symlinks that leave the selected root. A file can appear in the tree without being eligible for these views. These filters do not define which files changed between revisions.

`explain --at` reads one scope of the analysis: the repo or a folder (child folders ranked by their worst file, then the worst files below), a file (its functions and classes), or `file::symbol` (its lines and every measured metric). Commands share the app's analysis cache, so after the first scan each call takes about a second while no file has changed; `--refresh` rescans. Each answer ends with an `Analysis:` line: reused or fresh scan, the Git HEAD and uncommitted files, the checkers that ran, and how many code files none covers. Same-named symbols are `file::name@line`, and any printed "Start at" value (`path:line name`) works as `--at`. A symbol answer splits its CCN into statements and `&&`/`||`/`?:` operators with the deepest lines, so a flat router reads differently from nested control flow, and lists test files that import its module and name it (a name match, not coverage).

Findings rank **code** files. Each file is also classed as test, docs, style (CSS and other stylesheets), fixture, generated, vendored, config or data from its path, and the report names how many of each it left out and why (`--include-class test` ranks one too). A long README or a test snapshot is never a refactor target by accident, and never silently dropped.

`report --stdout` bundles the per-run evidence (findings, folders, hotspots, tree summary, report text); the static metric schema and agent guide are written only by `report --out`. Run `srcly --help` for the list of headless commands.

Machine-readable output (`report --stdout`, `--format json`, `scan --out -`, `compare --json`) is the only thing on stdout. Progress, the version banner and cache warnings go to stderr. `explain --file` is relative to the analyzed path, not the current directory. `--limit`, `--tree-depth` and `--tree-top` must be 1 or more. Progress is off unless you pass `--verbose`.

`uvx srcly compare [base] [head]` compares two refs (default: merge-base → working tree; `pr:<n>` for a PR). A metric that is unavailable stays `null`, never 0. A file measured on one side only is a coverage change: it has no delta, stays out of the totals, and is counted under `coverage` (and `coverageLost` / `coverageGained` per metric), so lost measurement never looks like an improvement. A file missing from a side's dependency graph has unknown fan-in and fan-out.

`uvx srcly refs <name>` lists every declaration of a name and what references each one (`file::symbol` picks one). Use it to find every caller before you move or delete a symbol. It ends with the capabilities that claim those files and the tests to run, each with its reason (`srcly impact` ends the same way).

`uvx srcly mutate --at <file>:<symbol> -- <test command>` changes one function's branches one at a time (negate a condition, drop a guard, `<` to `<=`, `&&` to `||`) in a scratch copy and runs the tests that import its file on each. A change that no test notices is a lead: behavior no test checks. It is the only command that runs your tests, and only when you ask ([mutation.md](mutation.md)). `srcly mutate --changed --base <ref> -- <test command>` does this for every function the diff changed, and mutates only the statements the change touches (`--whole-function` for all of them). It runs Vitest, pytest, `node --test` and `bun test`; `--replay <id>` runs one survivor again. `srcly mutate --undo -- <test command>` puts each edit of your change (uncommitted, `--base <ref>` or `--undo <commit>`) back to its old text instead, and lists the edits whose tests still pass.

`uvx srcly trace <file> --symbol <name>` prints where a value comes from, where it goes and what stops the proof (`--effects` for what a function reads, writes and calls). `uvx srcly impact <file> --symbol <name>` prints what a change to a function, field or prop can reach, then the tests to run. `uvx srcly state` lists implicit state in TypeScript: clusters, stuck busy flags, overloaded status fields and late answers. All three need Node.js 18 or newer ([dataflow-engine.md](dataflow-engine.md)).

`uvx srcly path <name> "<question>"` prints what a function or an MCP tool calls, nearest first, and the call chains that best match the question.

`uvx srcly journeys check` lints the user flow maps in `docs/journeys/` and fails when linked code changed since the last `stamp`. `show`, `diff`, `stamp`, `record`, `files` and `gestures` read and maintain them; `gestures` lists the clicks, keys and drags a React or Solid app handles, with or without a map ([journeys/README.md](journeys/README.md)).

`uvx srcly capabilities check` does the same for the capabilities map; `suggest`, `claim`, `footprint` and `shape` help to write it and to size a change, and `uvx srcly describe` prints a prompt for the files that have no description ([capabilities.md](capabilities.md)).

`uvx srcly explain --packages` prints one row per package: entries, test runner, check scripts, TypeScript and install state.

`uvx srcly findings --rule duplicate-type` lists one rule's findings as `path:line rule message`, then the count. Repeat `--rule` for more rules, leave it out for all of them, or add `--format json`. Run it before and after a cleanup: the count reads N/A, with the reason, when a checker that could report the rule did not run, and for a ruff or eslint rule with no finding. The data-flow findings (`dropped-promise`, `impossible-defense`, `repeated-fork`, `context-relay`, `broad-prop-bundle`) are in `report` and the app, not in this command.

`uvx srcly rules` lists every srcly rule, what it finds and whether it is on. All are on by default. `uvx srcly rules off <rule>` turns one off for the project, and `on` turns it on again: the choice is `[rules] off = [...]` in `srcly.toml`. tsc, eslint, ruff and ast-grep rules stay in their own configs.

Each finding has a confidence tier (`[high]`, `[medium]` or `[low]`, and `confidence` and `why` in JSON). `high` means the rule and a second, independent check agree. `low` means the second check found a reason to doubt the finding, and `why` names it. `medium` means the rule has no second check yet. These rules have one: `unreachable-file` (a tracked file outside `docs/` names the file, a named file imports it, or it names itself as a script's usage line does), `unused-export` and `export-used-in-file-only` (another file imports the name from a path like its module, which the graph did not resolve), `test-only-export` (its own file uses the name too: a test seam), `dead-nullish-fallback` (the value's type also types data from `JSON.parse` or a response's `.json()`), and `solid-returned-cleanup` (the hook is imported from `solid-js`). Every other rule is `medium`.

`uvx srcly fix` prints a diff of the safe fixes for srcly's own `high` findings, and `--write` applies them. It counts the fixes it skipped for a lower tier and says why. It drops an `export` that only its own file uses, and rewrites a cleanup function returned from `onMount`/`createEffect` (which Solid ignores) to `onCleanup()`. It never deletes a file: a framework can load a file with no import, so unreachable files are only listed (`srcly findings --rule unreachable-file`). `--write` first applies the fixes in a scratch copy of the checkout and runs each changed package's own type-check script (and its build when it publishes declarations, and the type checks of the workspace packages that depend on it). It keeps only the fixes that add no error and prints `Verified N of M fixes; dropped K` with each reason. A fix in a package with no type-check script is named unverified and not written; `--no-verify` writes every fix unchecked, and `--verify` checks a dry run too. Reachability walks the TS import graph from detected entries; add entry globs in `srcly.toml` at the Git root under `[reachability] entries = [...]`.

`srcly report` also writes `size_budget.json`: each code file over 5,000 tokens (bytes / 4), with a baseline that only goes down. `uvx srcly check --ratchet` exits 1 when one of those files grows, or a new file goes over the budget, so a pre-commit or CI step can stop big files from getting bigger.

Your own lint rules: put ast-grep YAML rules in `.srcly/rules/`, and srcly reports their matches beside tsc, eslint and ruff (see [rule-packs](rule-packs/README.md)).


## How the analysis engine works

The backend lives in the `server/app` package and is exposed as a FastAPI app.

- **Repository discovery & traversal**
  - Uses the working directory (or the path you pass to `srcly`) as the scan root.
  - Attempts to locate the repository root by walking up until it finds a `.git` folder.
  - Recursively walks the directory tree, skipping ignored directories like `node_modules`, `dist`, `.git`, and any patterns from `.gitignore`.
- **Static analysis**
  - Uses `lizard` for broad source-file coverage.
  - Uses tree-sitter analyzers for TypeScript/TSX (and the code in Astro, Svelte and Vue components), CSS/SCSS, Markdown, notebooks, and Python-specific enrichment.
  - Extracts function/scope definitions, cyclomatic complexity, LOC, comment noise, nesting, React/Solid components, and language-specific metrics per file and per function where available.
  - TypeScript complexity adds 1 for each `if`, loop, `catch`, `?:`, `case` (not `default`), `&&`, `||`, `??`, and logical assignment (`&&=`, `||=`, `??=`).
  - Runs files in separate worker processes with per-file hard timeouts so one bad file does not hang the full scan.
- **Structure building**
  - Constructs a hierarchical tree of `Node` objects mirroring your filesystem:
    - **Folders**: nested directory structure.
    - **Files**: each source file is a node.
    - **Functions/scopes**: each detected function or nested scope inside a file becomes a child node.
    - **Body fragments**: leftover lines inside parent scopes are represented separately so treemap area does not double-count nested scopes.
  - Aggregates metrics up the tree so every folder and file has useful rollups.
- **Caching**
  - Saves each finished analysis in your user cache directory, never in the analyzed repo:
    - macOS: `~/Library/Caches/srcly/analysis`
    - Linux: `$XDG_CACHE_HOME/srcly/analysis` (default `~/.cache/srcly/analysis`)
    - Windows: `%LOCALAPPDATA%\srcly\Cache\analysis`
    - Set `SRCLY_CACHE_DIR` to use another location.
  - Entries are keyed by the resolved path and checked against a fingerprint of every file's path, modification time and size (skipping `node_modules`, `.git` and the other ignored directories) plus the srcly version. Any change triggers a fresh scan; reopening an unchanged repo loads instantly.
  - The 20 most recent repos are kept on disk (gzipped), and the last 2 also in memory. Delete the folder to clear it.
  - The symbol index that `srcly refs`, `path` and `mutate` read is saved beside it, in `derived/` (about 12 MB for a 1,200-file TypeScript repo, 20 kept). It is used again while the fingerprint, the srcly code, every tsconfig and `package.json` the resolver read (also outside the repo) and the `node_modules` install markers are unchanged.
  - `POST /api/analysis/refresh` or `POST /api/scans` with `"force": true` ignores the cache and rescans.

### API surface (used by the UI)

- **Analysis**
  - `GET /api/analysis?path=/path/to/repo` — return the full analysis tree; uses the cached analysis if no files changed, otherwise scans. Concurrent requests for one path share a single scan.
  - `GET /api/analysis/context` — return the current server root and detected repository root with estimated file/folder counts.
  - `GET /api/analysis/dependencies?path=/path/to/repo` — build a TypeScript/TSX dependency graph.
  - `POST /api/analysis/refresh?path=/path/to/repo` — force a rescan (defaults to the current root) and replace the cached analysis.
- **Scan jobs** (what the UI uses, with live progress)
  - `POST /api/scans` with `{"path": "...", "force": false}` — start a scan, join the running one for that path, or return an already-complete job when the cache is fresh (`"cached": true`).
  - `GET /api/scans/{id}/events` — Server-Sent Events stream of progress snapshots; `GET /api/scans/{id}` polls the same snapshot.
  - `GET /api/scans/{id}/result` — the analysis tree once complete; `DELETE /api/scans/{id}` cancels.
- **Files**
  - `GET /api/files/content?path=/absolute/path/to/file` — fetch raw file contents for the code viewer.
  - `GET /api/files/suggest?path=/some/path` — return directory contents to power the path picker.

The metrics every node carries, and how each one rolls up a folder, are in the site's [Reference](https://byronwall.github.io/srcly/#reference) and in `srcly report`'s `metrics.schema.json`. A metric that does not apply to a node (a Python metric on a TS file, component metrics on a file with no components) is N/A, never 0.
