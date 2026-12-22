# Srcly

Srcly is an interactive codebase treemap and metrics viewer. It combines [Lizard](https://github.com/terryyin/lizard) with tree-sitter analyzers for richer language-specific signals, builds a hierarchical model of folders, files, functions, and nested scopes, and renders explorable views in your browser.

Project background and screenshots: [Srcly project page](https://byroni.us/projects/srcly).

[Website and user guides](https://byronwall.github.io/srcly/) · [Get started](https://byronwall.github.io/srcly/docs/get-started/) · [CLI reference](https://byronwall.github.io/srcly/docs/cli/)

To try it in your current folder, run:

```
uvx srcly
```

## Screenshot

![Srcly UI](./docs/00-main.png)

## Run it with `uvx srcly`

The easiest way to use Srcly is via [`uvx`](https://docs.astral.sh/uv/guides/tools/), no global install required.

```bash
uvx srcly           # analyze the current directory
uvx srcly ..        # analyze the parent directory
uvx srcly /path/to/repo
```

This will:

- start a FastAPI server backed by the Srcly analysis engine
- open your browser to the bundled single-page app
- default the analysis root to the directory you passed (or the current working directory)

Once the UI opens:

1. Type or paste a path into the path bar at the top, or leave it empty to analyze the directory you started `srcly` from.
2. Click **Analyze**.
3. Explore the treemap and click into files and functions to understand where complexity and LOC live in your codebase.

## Headless reports for agents

Srcly can also run without opening the UI and emit agent-ready artifacts:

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

`uvx srcly --help` lists every headless command: `report`, `scan`, `hotspots`, `explain`, `compare`, `changes`, `findings`, `fix`, `check`, `refs`, `path`, `state`, `trace`, `impact`, `mutate`, `capabilities check|claim|suggest`, `describe`, `eval` and `commands`. `uvx srcly commands --json` gives each command's flags, for agents. srcly installs from PyPI (`uvx srcly` or `uv tool install srcly`), not npm.

`srcly changes` lists the code chunks a branch or a time window edited (`--window branch|24h|7d|custom`, `--mode touched|net`), with before → after complexity and what to review first. The app shows the same result in its **Changes** view.

By default, `uvx srcly report` writes compact artifacts intended to be safe for agents to inspect:

- `report.md` — human-readable summary, the top files and functions by one metric (`--metric`, default the profile's lead metric, e.g. `complexity`), the profile's findings queue, and a compact tree breakdown.
- `findings.json` — machine-readable code-quality findings with metric evidence and agent prompts.
- `tree.summary.json` — compressed tree for quick agent context.
- `hotspots.json` — ranked metric hotspots.
- `metrics.schema.json` — metric definitions and interpretation hints.
- `agent-skill.md` — reusable guidance for agents consuming the report.

Add `--quadrant <preset>` (`activity`, `blast_radius`, `component_weight`, `comment_noise`, `findings`) to place every file, function or component in a named 2x2: `report.md` gains a section listing each quadrant's members, worst first, and `quadrants.json` holds the full lists. `--quadrant-cohort` picks the point type. The same presets drive the UI's **2x2** view next to the treemap, where the cut-offs can be dragged.

```bash
uvx srcly report . --out .srcly --quadrant activity
```

**Findings** (`finding_count`, `error_count`) come from lint and type checkers, with no setup. If the project has `node_modules/.bin/tsc` and a tsconfig, srcly runs `tsc --noEmit` per project, and it runs `eslint` when the project has eslint and a config. Python files always get `ruff`, which ships with srcly. It uses the project's ruff config when there is one, otherwise a small set of bug-finding rules labelled "srcly defaults". Every TS file gets srcly's own rules: explicit `any`, `@ts-ignore` without a reason, `@ts-nocheck`, and chains of non-null assertions. A project eslint with the matching rule on reports the same place under its own rule name too. Each tool runs in the background with a timeout. A tool that is missing, fails or times out leaves its files N/A with the reason, never 0. The code viewer lists each finding with its rule and the tool that reported it.

**Data flow** (routes, value flow, function effects) runs srcly's bundled engine with Node.js 18 or newer from your PATH (set `SRCLY_NODE` to pick one). Without Node it shows N/A with the reason; the rest of srcly works without it. `srcly report` and the app also run the data-flow facts (dropped promises, impossible defenses, repeated forks, outside writes, I/O sites, implicit state) for TypeScript projects. `srcly report --no-dataflow` skips them, and `SRCLY_DATAFLOW_AUTO=0` turns off the app's background check.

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

`uvx srcly mutate --at <file>:<symbol> -- <test command>` changes one function's branches one at a time (negate a condition, drop a guard, `<` to `<=`, `&&` to `||`) in a scratch copy and runs the tests that import its file on each. A change that no test notices is a lead: behavior no test checks. It is the only command that runs your tests, and only when you ask ([docs/mutation.md](docs/mutation.md)).

`uvx srcly findings --rule duplicate-type` lists one rule's findings as `path:line rule message`, then the count. Repeat `--rule` for more rules, leave it out for all of them, or add `--format json`. Run it before and after a cleanup: the count reads N/A, with the reason, when a checker that could report the rule did not run, and for a ruff or eslint rule with no finding.

Each finding has a confidence tier (`[high]`, `[medium]` or `[low]`, and `confidence` and `why` in JSON). `high` means the rule and a second, independent check agree. `low` means the second check found a reason to doubt the finding, and `why` names it. `medium` means the rule has no second check yet. These rules have one: `unreachable-file` (a tracked file outside `docs/` names the file, a named file imports it, or it names itself as a script's usage line does), `unused-export` and `export-used-in-file-only` (another file imports the name from a path like its module, which the graph did not resolve), `test-only-export` (its own file uses the name too: a test seam), `dead-nullish-fallback` (the value's type also types data from `JSON.parse` or a response's `.json()`), and `solid-returned-cleanup` (the hook is imported from `solid-js`). Every other rule is `medium`.

`uvx srcly fix` prints a diff of the safe fixes for srcly's own `high` findings, and `--write` applies them. It counts the fixes it skipped for a lower tier and says why. It drops an `export` that only its own file uses, and rewrites a cleanup function returned from `onMount`/`createEffect` (which Solid ignores) to `onCleanup()`. Deleting unreachable files runs only when you name the rule: `srcly fix --rule unreachable-file --write`. `--write` first applies the fixes in a scratch copy of the checkout and runs each changed package's own type-check script (and its build when it publishes declarations or loses a file, and the type checks of the workspace packages that depend on it). It keeps only the fixes that add no error and prints `Verified N of M fixes; dropped K` with each reason. A fix in a package with no type-check script is named unverified and not written; `--no-verify` writes every fix unchecked, and `--verify` checks a dry run too. Reachability walks the TS import graph from detected entries; add entry globs in `srcly.toml` at the Git root under `[reachability] entries = [...]`.

`srcly report` also writes `size_budget.json`: each code file over 5,000 tokens (bytes / 4), with a baseline that only goes down. `uvx srcly check --ratchet` exits 1 when one of those files grows, or a new file goes over the budget, so a pre-commit or CI step can stop big files from getting bigger.

Your own lint rules: put ast-grep YAML rules in `.srcly/rules/`, and srcly reports their matches beside tsc, eslint and ruff (see [docs/rule-packs](docs/rule-packs/README.md)).

## What Srcly shows you

- **Treemap of your codebase**
  - Each rectangle is a piece of your code: folders contain files, files contain functions and glue code.
  - Rectangle **area** ≈ lines of code (LOC) for that node.
  - Rectangle **color** is selectable from the hotspot metrics, such as complexity, LOC, comment noise, nesting depth, React/Solid component metrics, TS metrics, and Markdown data URLs.
  - Zoom into folders/files/scopes, isolate or exclude paths, filter by file type, and inspect metric legends from the treemap header.
- **Folder/file explorer sidebar**
  - A tree view of your codebase mirrored from the analysis model.
  - Sortable columns for LOC, complexity, file size, file count, ignored files, and supported language-specific metrics.
  - Hot Spots mode ranks files and scopes by one or more selected metrics.
  - Click any entry to focus the corresponding file in the treemap and open its contents.
- **Code viewer with syntax highlighting**
  - Click any file or function tile to open a modal with the underlying source.
  - Uses [Shiki](https://github.com/shikijs/shiki) for fast, dark-theme syntax highlighting.
  - Supports common languages (`.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.astro`, `.svelte`, `.vue`, `.html`, `.css`, `.json`, `.md`, shell, etc.).
  - Markdown files render as a preview, and notebooks are converted to virtual text for inspection.
- **Dependency graph**
  - Shows TypeScript/TSX import relationships, including external packages and nearby `tsconfig` path aliases.
- **Path picker and recent folders**
  - Autocomplete-backed path input that talks to the server (`/api/files/suggest`).
  - Maintains a small list of recently analyzed paths in local storage for quick switching.
  - On first load, the UI can offer the server's current working directory and detected Git repository root.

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
  - Entries are keyed by the resolved path and checked against a fingerprint of every file's path, modification time and size (skipping `node_modules`, `.git` and the other ignored directories) plus the Srcly version. Any change triggers a fresh scan; reopening an unchanged repo loads instantly.
  - The 20 most recent repos are kept on disk (gzipped), and the last 2 also in memory. Delete the folder to clear it.
  - The symbol index that `srcly refs`, `path` and `mutate` read is saved beside it, in `derived/` (about 12 MB for a 1,200-file TypeScript repo, 20 kept). It is used again while the fingerprint, the Srcly code, every tsconfig and `package.json` the resolver read (also outside the repo) and the `node_modules` install markers are unchanged.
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

## Metrics

For every node (folder, file, function, or glue-code fragment), Srcly computes a consistent set of metrics and aggregates them into the analysis tree:

| Metric              | Description                               | Aggregation Logic                                                                              |
| :------------------ | :---------------------------------------- | :--------------------------------------------------------------------------------------------- |
| **LOC**             | Lines of Code (excluding comments/blanks) | **Sum** — folder LOC is the sum of all children                                                |
| **Complexity**      | Cyclomatic complexity (CCN)               | **Exact** for a function<br>**Max** over a file's or folder's functions, naming the function that sets it<br>**Complexity (avg)** is the mean per function |
| **Cognitive complexity** | How hard a function is to follow (Sonar's rules): each `if`, loop, `catch` or ternary costs 1 plus its nesting, and each run of `&&`/`||` costs 1. A flat chain of checks stays low; nested code grows fast. TS, JS and Python only | **Exact** for a function<br>**Max** over a file's or folder's functions, naming the function that sets it. The findings score splits CCN's weight between CCN and this |
| **Function Count**  | Number of executable functions            | **Sum**                                                                                        |
| **File Count/Size** | Number of files and bytes on disk          | **Sum**                                                                                        |
| **Comment noise**   | Flags for over-commenting on fixed thresholds: a function with more comment lines than code lines (and 10+ code lines), a docblock 8+ lines long and over 1.5× its body, and 3+ line runs of commented-out code | **Sum** of flags; each flag marks its lines in the code viewer |
| **Structure**       | Max nesting depth, average function length, parameter count | **Max**, **average**, or **sum** depending on the metric                         |
| **React/Solid components** | Per component (a capitalized function returning JSX): LOC, hooks, effects, JSX depth, declared props, inline handlers, JSX conditionals | **Max** over a file's or folder's components, naming the component |
| **TS**              | `any` usage, TS ignore directives          | **Sum**                                                                                        |
| **Detail**          | TODOs, comment lines, classes, types/interfaces, exports, imports | **Sum**. Shown for context; never ranked as risk                          |
| **Markdown**        | Markdown data URL count                    | **Sum**                                                                                        |

A metric that doesn't apply to a node (a Python metric on a TS file, component metrics on a file with no components) is N/A, never 0.

These metrics power treemap sizing/coloring, the Hot Spots ranking, explorer sorting, tooltips, and dependency graph coloring.

## Developing locally

If you want to hack on Srcly itself instead of running the packaged tool:

1. **Install server dependencies (with `uv`)**

   ```bash
   cd server
   uv sync
   ```

2. **Install client dependencies**

   ```bash
   cd client
   pnpm install
   pnpm dev       # start the Vite dev server on http://localhost:5173
   ```

3. **Run the API server**

   In another terminal:

   ```bash
   cd server
   uv run uvicorn app.main:app --reload --port 8000
   ```

   The SPA will be served from the Vite dev server in this setup. For a preview closer to the packaged experience, build the client and let FastAPI serve the static assets:

   ```bash
   cd client
   pnpm build

   cd ../server
   uv run uvicorn app.main:app --reload --port 8000
   ```

You can also use the `dev.sh` helper script in the repository root to start both the API server and the client dev server together (it assumes `pnpm` and `uv` are available).

## Releases

Use a Conventional Commit PR title, such as `fix: correct scan progress` or `feat: add a metric`.
Squash merge the PR after its title and build checks pass.

[Release Please](https://github.com/byronwall/srcly/actions/workflows/release-please.yml) maintains a release PR with the version bump and changelog.
Merge that PR when ready to publish. It creates the tag and GitHub release automatically.
The [Release workflow](https://github.com/byronwall/srcly/actions/workflows/release.yml) tests and builds the package, then publishes it to PyPI.

See [release guidance](docs/releases.md) for version rules, credentials, and recovery steps.
