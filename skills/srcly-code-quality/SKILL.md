---
name: srcly-code-quality
description: Use srcly headless reports to triage code quality hotspots, inspect repository structure, and prioritize safe refactors from compact metrics artifacts.
---

# srcly Code Quality

Use this skill when asked to review a codebase, find refactor targets, prioritize technical debt, explain code quality risks, or plan agentic follow-up work using srcly.

## Core Workflow

1. From the repository root, run:

   ```bash
   uvx srcly report . --out .srcly --format both
   ```

2. `report` prints its top high and medium findings, an `Analysis:` line and a `Next:` explain command. Read `.srcly/report.md` for the rest. Its findings rank code files only; each row names the function to start at. A "Not ranked as code" line counts tests, docs, stylesheets, fixtures, generated, vendored, config and data files with the reason.
3. Drill down with `explain`, one scope at a time. Each call reuses the saved analysis (about a second) while no file has changed:

   ```bash
   uvx srcly explain .                                    # folders worst first, worst files, what was left out
   uvx srcly explain . --at server/app                    # one folder
   uvx srcly explain . --at server/app/run.py             # its functions and classes, most complex first
   uvx srcly explain . --at 'server/app/run.py::_main'    # one symbol: lines, every measured metric
   uvx srcly explain . --at 'server/app/run.py:208 _main' # any "Start at" value, pasted as-is
   ```

   `--at` (and every path that `explain` and `hotspots` print) is relative to the analyzed path: `hotspots server` prints `app/...`, so pass it to `explain server --at app/...`, or analyze `.` throughout. Without it, `explain` reads the folder you are in. A method can be named by its bare name (`file.py::parse`) when only one symbol in the file has it. When several share a name (`(anonymous)`), the file table gives `file::name@line`, and a bare name lists each match, most complex first. Every answer ends with a `Next:` command you can run as-is. "Start at" is `path:line name`, and an anonymous callback also names its enclosing function. Pass it to `--at` unchanged: the name finds the function even when the line has moved, and a note says when the answer is not exactly what you asked for (a moved line, an unknown name, a line outside every function).

   A symbol answer adds two leads. `Branches:` splits its CCN into statements (`if`, `for`, `catch`) and short-circuit or ternary operators (`&&`, `||`, `?:`), and lists the deepest lines. A high CCN that is mostly operators is flat matching, such as a router, not tangled control flow. `Tests that import ...` lists test files that import the module and name the symbol, and a file answer lists test files that import the module. Both are name matches, not proof that a test runs the code, so open the test before you claim coverage.

   The `Analysis:` line says what the answer rests on: a reused or a fresh scan, the Git HEAD that history counts come from (and uncommitted files it leaves out), each lint or type checker that ran, and how many code files none covers. `finding_count` is N/A, not 0, for those files. Quote the line when you report findings.

4. Inspect the referenced source files and nearby tests before proposing or making changes.
5. Treat metrics as triage signals, not proof of defects.

## Token Discipline

Default to compact artifacts:

- Prefer `.srcly/report.md` and the top entries in `.srcly/findings.json`.
- Do not load `.srcly/tree.summary.json` wholesale unless the repo is small; query or sample it.
- Do not request full raw tree data by default.

Opt into heavier artifacts only when needed:

```bash
uvx srcly scan . --out .srcly/tree.json
uvx srcly report . --out .srcly --include-tree
uvx srcly report . --out .srcly --include-dependencies
```

Use `uvx srcly scan . --out -` only when a caller explicitly wants raw tree JSON on stdout.

## Command Selection

- Broad review: `uvx srcly report . --out .srcly --format both`
- Review a branch or a coding session: `uvx srcly changes . --window branch` (or `24h`, `7d`; `--mode net` drops work that was put back; `--json` for the payload). It lists the edited functions and sections, before → after complexity, and two review buckets: already complex and changed, and new hotspots (complexity crossed 10). Paths are relative to the Git repo root.
- Every declaration of a name and its callers (before you move or delete a symbol): `uvx srcly refs <name> .` (`file::symbol` picks one). It ends with the capabilities touched and the tests to run.
- Whether tests check the logic a branch changed: `uvx srcly mutate --changed --base main -- <test runner>`, from the package's folder. It mutates only the statements the change touches. Each survivor is a lead: write a test for it, or say why no input can tell the two versions apart. For one function, use `--at <file>:<symbol>`.
- Before you finish a change, which of your edits no test notices: `uvx srcly mutate --undo -- <test runner>` (`pnpm vitest run`, `uv run pytest -q`; `--base main` for the branch), from the folder that holds the runner's config. For each edit it lists, add a test that fails without it, or delete the edit; check the test with the printed `--replay` command. It runs the project's tests, so run it once, at the end.
- One rule's findings and count (a cleanup's before/after done check): `uvx srcly findings . --rule duplicate-type` (repeat `--rule`; `--format json`). An N/A count proves nothing; for a ruff or eslint rule, no finding reads N/A, so run that linter to prove zero
- Single metric list: `uvx srcly hotspots . --metric complexity --limit 20` (any non-neutral id from `metrics.schema.json`; `--cohort function` ranks functions)
- Report ranked by another metric: `uvx srcly report . --out .srcly --metric comment_noise`
- Named 2x2 (members per quadrant in `report.md` + `quadrants.json`): `uvx srcly report . --out .srcly --quadrant activity` ("Hot mess" = complex and changing often; also `blast_radius`, `component_weight`, `comment_noise`)
- Drill into a folder, file or `file::symbol`: `uvx srcly explain . --at <path>` (relative to the analyzed path, not the cwd; `--file` still works)
- Rank another file class too: `--include-class test` (also `docs`, `fixture`, `generated`, `vendored`, `config`, `data`)
- Compare two refs: `uvx srcly compare` (merge-base → working tree) or `uvx srcly compare pr:<n>`
- TypeScript/TSX data flow (needs Node 18+): `srcly report` runs the data-flow facts by default (about 5 s); `--no-dataflow` skips them. Add `--dataflow` for the render-path report (minutes on a big app): `uvx srcly report . --out .srcly --dataflow`; diff its metrics with `uvx srcly compare --dataflow`
- Full raw tree: `uvx srcly scan . --out .srcly/tree.json`
- CI gate: `uvx srcly report . --out .srcly --fail-on high`

Reports are quiet by default and print a compact artifact summary. Add `--verbose` when you need per-file progress on stderr:

```bash
uvx srcly report . --out .srcly --format both --verbose
```

Machine-readable stdout is available through:

```bash
uvx srcly report . --stdout
uvx srcly hotspots . --format json
uvx srcly explain . --at path/to/file --format json
uvx srcly scan . --out -
uvx srcly compare --json
```

Progress, version banners and cache warnings go to stderr, so stdout stays parseable even when a cache write fails. `--limit`, `--tree-depth` and `--tree-top` must be 1 or more.

## Add Tests Where They Matter

Use this when asked to improve the tests of a file, or to say whether they are good.

1. Write a probe: a script that calls the file's functions on many inputs, the limits and the values next to them included, and prints one case on each line (`print(f"late_fee({days}) = {late_fee(days)}")`). It must print the same each time and touch nothing outside the checkout. Keep it out of the commit. Start it as the tests start: `uv run python probe.py` beside `uv run pytest`.
2. From the folder where the package's tests run: `uvx srcly mutate --in <file> --probe 'uv run python probe.py' --hold-out 20 --budget 900 -- <test runner>`. Keep the run ID that the report ends with. If the report says "Not run", finish with `uvx srcly mutate --resume --probe 'uv run python probe.py'`.
3. Read the self-check first. When the probe noticed few of the changes that the tests catch, or many survivors are "not reached", give it more inputs before you trust "same output".
4. Start with the first function in "Where the tests are weakest" and its PROVEN survivors. Each shows an input and the answer before and after. Read the code: is the clean answer right? If not, report the bug. Do not write a test that keeps it.
5. Write tests for behavior, not for mutants: a name that says the rule, and the values at the limit and next to it. One test often catches several survivors.
6. "Same output" is a lead, never proof that a change is harmless. When you can say why no caller sees the change, record it: `uvx srcly mutate --judge <id> harmless --why "<reason>"`. Do not judge a survivor to shorten the list, and do not use `--share` unless the user asks: it writes a file to commit.
7. `uvx srcly mutate --against <run ID>`, with `--tests` when you named the tests before. Report its counts as they are: newly caught, still surviving, no longer caught, not comparable. When the listed survivors are caught and the held-out ones are not, the tests fit the list: go back to step 5. Never turn the counts into a score.

To try edits of your own, do not write a script that swaps them in and runs the tests: give them all to one run, with a sample call as the probe. For each edit the report names the test that catches it, or lists it as a survivor, and shows what the call gives before and after. All edits of one run are in one file:

```bash
uvx srcly mutate --replace '<file>:<old>::<new>' --replace '<file>:<old>::<new>' --probe "uv run python -c 'from <module> import <f>; print(<f>(<args>))'" -- uv run pytest -q
```

## How To Interpret Findings

- High complexity: inspect control flow and tests before suggesting simplification.
- High LOC: look for separable responsibilities; do not split files blindly.
- TSX render branching, prop count, inline handlers, and nesting: UI complexity and test-surface risk.
- `any` usage and TS ignore directives: type-safety debt.
- `weight-on-select`, `all-caps-label`, `left-accent`: UI rules. Keep one font weight and show selection with color or a background; write labels in sentence case; drop the colored left border.
- Every srcly rule is on by default. `uvx srcly rules` lists them. When the user finds a rule too noisy, or the project's own guide asks for what it flags, run `uvx srcly rules off <rule>` (it writes `[rules] off` in `srcly.toml`). Do not turn a rule off to make a count reach 0.
- `duplicate-type`: a local type copies one another file exports. Run `srcly refs <name>`, move the callers to the exported type, delete the copy and any casts that hid it, all in one change. Compare `srcly findings . --rule duplicate-type` before and after.
- `copied-type-cast`: a cast onto a same-name copy of the value's type (`fetchDoc(id) as Promise<DocDetail>`, `t.status as RunStatus` onto a local copy of a Prisma enum). Import the one declaration, delete the copy, drop the cast; tsc then checks the two sides. Fix it together with any `duplicate-type` hit on the same name.
- Import coupling and dependency graph density: dependency-boundary review targets.
- TODOs in complex files: maintenance markers worth validating.
- Low comment density only matters when paired with complexity, public API behavior, or non-obvious domain logic.
- Compare: `null` is unavailable, never zero. A file measured on one side only shows under `coverage` (lost or gained) and stays out of the metric totals; report coverage changes apart from real improvements or regressions. A file missing from a side's dependency graph has unknown `fan_in`/`fan_out`.

## Data Flow

`srcly report` runs the data-flow facts by default: the findings below, and the metrics `dataflow_impossible_defenses`, `dataflow_repeated_forks`, `dataflow_dropped_promises`, `dataflow_outside_writes` and `dataflow_io_sites`. `--no-dataflow` skips them. `--dataflow` also runs the TypeScript checker over every render path, from a prop, signal or local to the JSX that renders it. It adds:

- `dataflow.md`: ranked work packets with candidate edits and the risk queue, then the defensive ledger, repeated forks, prop relay, context relay and fan-out.
- A `## Data flow` section in `report.md` that lists each finding by line.
- The render-path metrics per TS/TSX file: `dataflow_relay_hops`, `dataflow_representation_changes`, `dataflow_path_depth` and `dataflow_fan_out`. The app colors the treemap and marks the code viewer from them while the files stay unchanged.

The finding rules:

- `impossible-defense`: a `??` or `?.` whose guarded value the types say is never null or undefined. Remove it only when the runtime contract agrees with the types (no external JSON, no unchecked cast, no SSR first render).
- `repeated-fork`: a component tests the same discriminant at several sibling branch sites (ternary, `&&`, Solid `<Show>` or `<Match>`). Split it into one sub-component per branch, and move each branch-only value into its sub-component.
- `context-relay`: a parent that reads a context hook passes context-like props (`settings`, `selection`, `on*` handlers and similar) to a child in the same feature. Let the child read them from context. The code viewer marks it under Prop Relay.
- `broad-prop-bundle`: the same, with three or more plain props.
- `dropped-promise`: a call returns a promise that nothing awaits, returns, stores or catches. A rejection there is lost. Await it, return it, or catch it on purpose. Pass one model, or read shared values from context.

Read `dataflow.md` in this order, and fix one slice at a time:

1. Pick the worst grounded ownership problem, not the highest-scored sink. Prefer prop relay, repeated shape changes across components, wide fan-out, broad prop bundles, and state that a feature store or context should own. Skip a compact local parser or style object next to JSX unless nothing larger is left.
2. Read **Feature Clusters**. Treat "Provider/Context audit" as work only when its Evidence column shows provider, context, feature-hook or same-feature relay evidence.
3. Prefer a **Grouped Recommendation** (such as `BarTick[]` or `BarRectangle[]`) to edits on each attribute sink.
4. Read the **Pack verdict** before you create or delete a render model. Keep a `normalization boundary` or `cohesive render model`. Split an `overpacked bag`, `mirror object` or `relay bag` by render responsibility.
5. Follow the **Extraction shape check**: build a cohesive repeated item, never a mirror singleton. A generic name such as `renderValue` or `ItemModel` is a reason to rename, not a design.
6. For repeated optional Solid prop defaults, use one `mergeProps(defaults, props)` boundary. Keep a caller-precedence fallback (`tooltip ?? user.name`) where it states the API's priority.
7. Keep SVG shell values (`width`, `height`, `viewBox`) inline or in a small local thunk; they are not fields of the repeated item. Use local aliases for repeated scalar geometry such as `size() / 2`.
8. Leave **Background Findings** alone: they are true paths, not cleanup work.
9. When you add or extend a feature Provider/Context, finish the job: convert children that receive context-owned state or actions through props to the feature hook. Check every Context Relay row and call it converted, a presentational leaf, or a follow-up.
10. Stop when the **Stop Recommendation** says `yes`. More local flattening after that is churn.

After a fix, run the project's checks, run `report --dataflow` again, and compare `dataflow.md` and the metrics with `uvx srcly compare --dataflow`.

### Trace from the terminal

Use these during a change, before you edit a function or a field.

- `srcly trace src/Card.tsx --symbol Card` shows where the values of `Card` come from and where they go. Add `:line:col` to anchor one expression, and `--direction back` or `forward` for one side.
- `srcly trace src/save.ts --symbol saveNote --effects` shows what the function reads, writes and calls. TypeScript only.
- `srcly impact src/format.ts --symbol formatPrice` lists the call sites and the ends that a change can reach.
- Read the status first. `ok` is proven. `partial` and `assumed` name each stop. Do not call a change safe when its trace is partial: check each place under "Not proven".

### Data-flow changes in a PR review

`uvx srcly compare <base> <head> --dataflow` adds a "Data-flow changes" section and writes `dataflow-changes.json`. It traces each changed function on both sides and lists what moved.

- Read "New boundary-to-boundary flows" first. Each line is a value from outside (environment, request, file, network, database) that now reaches a place where values leave (network, database, file, stdout, the DOM).
- Then read new flows, ends, origins, effects and reads. "became impure" means the function now writes state that outlives the call.
- Then read "Removed", and "Proof status and stops".
- Each line gives the file and line on both sides. Open both before you comment.
- `proven` is the engine's `ok`. Treat a line labelled **assumed** or **partial** as a lead, not as a fact.
- "Not measured" is N/A. It never means "no change". Python has no parameter reads or effects.
- Only changed functions are traced. Check the callers of a changed function yourself.
- The section has a cap. It says how many items it hid; the JSON file holds all of them.

## Response Pattern

When reporting back:

1. List the top 3-5 targets.
2. Include the metric evidence that made each target stand out.
3. Explain the likely maintenance risk in plain language.
4. Recommend the next action and the tests or verification needed.
5. If making edits, keep them small and behavior-preserving unless the user asks for a larger refactor.

## Safety Rules

- Do not claim srcly findings are bugs without reading the code.
- Do not paste large JSON artifacts into chat.
- Do not edit based only on metric rank; inspect implementation and tests first.
- After code changes, rerun the command. The saved analysis is checked against every file and rescanned when anything changed; `--refresh` forces a rescan and fresh lint and type checks.
