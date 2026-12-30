# Command-line reference

srcly has an interactive command and headless commands for scripts, agents, and CI. Run `uvx srcly --help` or `uvx srcly <command> --help` to see options in the version you installed.

## Open the interactive app

```bash
uvx srcly
uvx srcly /path/to/repository
```

The server binds to `127.0.0.1` by default, selects an available port, and opens the browser. Use `--port` to select a port or `--host` to select another interface. Keep the server on a trusted local interface because the app reads repository files through it. Keep the terminal open while using the app; stop it with `Ctrl+C`.

## Scan and summarize

`scan` writes the raw analysis tree as JSON. Its default filename is `codebase_mri.json`:

```bash
uvx srcly scan . --out tree.json
```

`report` writes a Markdown summary and JSON artifacts. Choose an output directory and profile:

```bash
uvx srcly report . --out .srcly --profile frontend
```

Use `--stdout` for a bundled JSON payload, `--refresh` to rescan and rerun checks, and `--verbose` to print per-file progress to stderr. To include the full raw tree, use `--include-tree`; to include TypeScript and TSX imports, use `--include-dependencies`. Select the output format with `--format markdown`, `--format json`, or `--format both`. On a TypeScript project, `report` also runs the data-flow checks, which take about 5 seconds the first time. `--no-dataflow` skips them. `--dataflow` adds the render-path report, `dataflow.md`, which can take minutes on a large app (see [Data-flow analysis](../data-flow/)).

To use `report` as a CI gate, add `--fail-on high` or `--fail-on medium`: it exits nonzero when a finding has that priority or higher. `--focus <path>` ranks a folder higher, and `--deprioritize <path>` ranks it lower.

The findings profile and the top-table metric are different settings. Use `--profile` for the weighted findings queue; use `--metric` for top files and functions. For example:

```bash
uvx srcly report . --profile frontend --metric complexity --limit 30 --out .srcly
```

Add `--quadrant activity`, `blast_radius`, `component_weight`, `comment_noise`, or `findings` to add a 2×2 breakdown. Use `--quadrant-cohort file`, `function`, or `component` when the preset supports it.

## Rank or explain

`hotspots` ranks files or functions by one metric. The default metric is complexity and the default cohort is files:

```bash
uvx srcly hotspots . --metric complexity --cohort function --limit 20 --format json
```

`explain` summarizes a repository, folder, file, or symbol. Use a path relative to the analyzed root, `file::symbol`, or a `file::name@line` value when names repeat:

```bash
uvx srcly explain . --at src
uvx srcly explain . --at src/app.tsx
uvx srcly explain . --at "src/app.tsx::App"
```

`refs` lists every declaration of a name and the symbols that reference each one, from the symbol index. Run it before you move or delete a symbol, and again after, to see that no caller is left. A bare name shows every copy, so a type declared in three files shows three times. `file::symbol` picks one declaration:

```bash
uvx srcly refs DocDetail .
uvx srcly refs DocDetail . --no-tests
uvx srcly refs "src/services/docs.queries.ts::fetchDoc" . --format json
```

The output ends with the tests to run and the capabilities that claim those files.

You can also pass `explain --at` a `path:line name` Start at location printed by the report. `explain` reports scan provenance and checker coverage so you can see whether it reused a scan and what remains unmeasured.

`explain --packages` prints one row for each package: its entries, test runner, check scripts, TypeScript version and whether its dependencies are installed.

In a repo with a [capabilities map](https://github.com/byronwall/srcly/blob/main/docs/capabilities.md) (`docs/capabilities/*.yaml`), `report.md` has a **Capabilities** section, and `explain --capability` reads one capability: its promise, files, tests, test lines per 100 LOC, and top three refactor targets (`--format json` for the same facts):

```bash
uvx srcly explain . --capability <id>
```

## Test the tests

`mutate` makes one small change at a time in a scratch copy and runs your tests on each. A change that no test notices is behavior that no test checks. It is the only command that runs your tests, and only when you ask:

```bash
cd app && uvx srcly mutate --at src/lib/query.ts:compareKeys -- pnpm vitest run   # one function
uvx srcly mutate --changed --base main -- pnpm vitest run                         # what the branch changed
uvx srcly mutate --undo -- pnpm vitest run                                        # edits that no test needs
uvx srcly mutate --replay <id> --tests src/lib/query.test.ts                      # one survivor again
```

It runs Vitest, pytest, `node --test` and `bun test`. srcly picks the test files; name others with `--tests`, not in the command. See [Mutation testing](../mutation/) for how to read the result.

## Trace a value

`trace` shows where a value comes from, where it goes, and what stops the proof. `impact` shows what a change to a function, field or prop can reach, then the tests to run. Both need Node.js 18 or newer:

```bash
uvx srcly trace src/Card.tsx --symbol Card
uvx srcly trace src/save.ts:42:10 --direction back
uvx srcly trace src/save.ts --symbol saveNote --effects
uvx srcly impact src/format.ts --symbol formatPrice
```

The target is `path[:line[:col]]`. `--effects` lists what a TypeScript function reads, writes and calls. Each list shows 12 rows; `--limit` changes that and `--all` prints every row. Read the `status` first: `partial` means that some paths stop before the proof is complete. See [Data flow](../data-flow/#trace-from-the-terminal).

`path` starts from a function, or from the name of an MCP tool, and prints what it calls. Add a question to rank the call chains that match its words:

```bash
uvx srcly path notes_create "how is a note saved"
```

## Find implicit state

`state` looks for state in TypeScript that no code names: values that several functions write together, busy flags that one path never clears, and a slow old answer that can replace a newer one. It needs Node.js 18 or newer:

```bash
uvx srcly state .
```

## Map journeys and capabilities

A [journeys map](../journeys/) describes the jobs people do in your app, screen by screen:

```bash
uvx srcly journeys check       # problems, and maps whose code changed
uvx srcly journeys show        # the maps as text
uvx srcly journeys gestures    # the clicks, keys and drags that the code handles
```

The other journeys commands are `diff`, `stamp`, `record` and `files`.

A [capabilities map](https://github.com/byronwall/srcly/blob/main/docs/capabilities.md) ties each promise your product makes to its code and tests:

| Command | What it does |
| --- | --- |
| `capabilities check` | Fail on a stale path, new code that no capability claims, or a built capability with no test. |
| `capabilities suggest` | Propose an owner for each unclaimed code file. `--write` accepts them. |
| `capabilities claim <id> <folder>` | Add a folder's unclaimed files to one capability. |
| `capabilities footprint` | Count the files, lines and tests that depend on the symbols or capabilities you name. |
| `capabilities shape` | Say whether a change stays in one area or cuts across many. Needs `[layers]` in `srcly.toml`. |
| `describe` | Print a prompt for an agent to describe files that have no description. `--apply` stores its answers. |

## Compare refs

`compare` compares Git refs. By default it compares the merge base with the current working tree, including uncommitted edits. Give two refs to compare explicit revisions, or request JSON:

```bash
uvx srcly compare
uvx srcly compare main HEAD --json
uvx srcly compare main pr:42 --json
uvx srcly compare --dataflow
```

Add `--dataflow` to compare the data-flow metrics too, and to list the flows and effects that each changed function gained or lost. It writes them to `.srcly/dataflow-changes.json`.

Unavailable measurements stay null. If a file is measured on one side only, srcly records a coverage change and does not count the missing value as a zero delta. A file absent from one dependency graph has unknown fan-in and fan-out.

With a capabilities map, the output starts with **Capabilities touched** (`capabilities` in JSON): each one's promise, the share of its code the change edited, test lines per 100 LOC, and linked tests the change deleted. `changes` prints the same block.

## Review recent changes

`changes` prints the code chunks a window of Git history edited, as Markdown: the resolved base and head, the review buckets, then the chunks grouped by folder with before → after complexity. It is the text form of the app's **Changes** view.

```bash
uvx srcly changes
uvx srcly changes . --window 7d
uvx srcly changes . --window branch --mode net --json
uvx srcly changes . --window custom --base main --head my-branch
uvx srcly changes . --window custom --since 2026-11-01T00:00:00 --until 2026-11-08T00:00:00
```

`--window` is `branch` (the default: this branch against its merge base), `24h`, `7d`, or `custom` with `--base`/`--head` or `--since`/`--until`. `--mode touched` (the default) lists every chunk a commit changed, with reverted work; `--mode net` compares the base and head snapshots only. `--ref` picks the branch whose first-parent history is read. Uncommitted edits are included when the head is the checked-out commit; `--no-worktree` leaves them out. `--json` prints the same payload the app reads. See [Review changes](../changes/) for the window, chunk and bucket rules.

## List findings

`findings` prints each lint, type and srcly finding as `path:line rule message`, then a count per rule. Paths are relative to the analyzed folder. `--rule` filters by rule id (`duplicate-type`, `F401`, `TS2322`) and may be repeated:

```bash
uvx srcly findings . --rule duplicate-type
uvx srcly findings . --rule duplicate-type --rule await-in-loop --format json
```

It runs the same checks as `report` and shares their cache, so a second run on unchanged files is quick. The first run takes as long as all the checks, even with `--rule`. `--refresh` reruns them. `--summary` prints only the count per rule.

Without `--rule`, the text output prints the first 20 findings, bugs first. `--top N` changes that number, and `--all` prints every finding. The list does not hold the data-flow findings, such as `dropped-promise`: read those in `report.md` or the app's **Findings** view.

A count is N/A, with the reason, when a checker that could report the rule failed, timed out, was configured but not run (no `node_modules/.bin` binary, or over the project limit) or checked no file. In JSON, `count` is then `null` and `found` holds what the other checkers reported. Only the rule's own checkers matter: srcly's own rules and ast-grep rule ids are known, a `TS2322` rule belongs to tsc, an `F401` rule to ruff, and any other name to eslint. An ast-grep id may also name an eslint rule, so eslint must have run too. A ruff or eslint rule with no finding is N/A, because srcly cannot tell whether the project switches the rule on; run that linter with the rule selected to prove a zero. The total without `--rule` needs every checker. A misspelled rule is named in a note (`unknown_rules`). The exit code is 0 either way, so read the count.

## Turn rules off

`rules` lists every srcly rule, what it finds and whether it is on. All are on by default. `off` and `on` save the choice in `srcly.toml` at the Git root:

```bash
uvx srcly rules
uvx srcly rules off await-in-loop explicit-any
uvx srcly rules on explicit-any
```

A folder after the rules, or `--path`, picks another project, and `--format json` prints the list as JSON. See [Configuration](../configuration/#turn-rules-off).

## Fix and check

`fix` prints a diff of supported mechanical fixes. It applies changes only with `--write`:

```bash
uvx srcly fix .
uvx srcly fix . --write
```

Before `--write` saves anything, srcly applies the fixes in a scratch copy and runs each changed package's type check. It keeps only the fixes that add no error. `--no-verify` skips that step, and `--verify` adds it to a run without `--write`.

`fix` never deletes a file. A framework can load a file with no import, so srcly only lists unreachable files. Check each one before you delete it:

```bash
uvx srcly findings . --rule unreachable-file
```

`check` requires `--ratchet` and an existing size budget. Create that budget with `report`; the default report writes `.srcly/size_budget.json`:

```bash
uvx srcly report . --out .srcly
uvx srcly check . --ratchet
```

The budget tracks code files over 5,000 estimated tokens, based on file bytes divided by four. The baseline only goes down. The check exits nonzero when a tracked file grows above its baseline or a new file crosses the threshold. Use `--budget` to pass a budget from another report directory.

## List the commands

`commands --json` prints every command with its flags, for an agent:

```bash
uvx srcly commands --json
```

`srcly eval` is for work on srcly itself: it measures the findings against hand-made labels.

For supported settings see [Configuration](../configuration/). For the report artifacts and review order, see [Reports](../reports/).
