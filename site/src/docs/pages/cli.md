# Commands

`uvx srcly` opens the app. Every other command prints its answer in the terminal, for you, a script or a coding agent. The tables here come from the program itself, so they match `srcly <command> --help`.

| To do this | Run |
| --- | --- |
| Open the app on this repository | `uvx srcly` |
| Get the worst files, with the evidence | [`report`](#report) |
| Rank files or functions by one metric | [`hotspots`](#hotspots) |
| Look into one folder, file or function | [`explain`](#explain) |
| See what a branch or a week of work edited | [`changes`](#changes) |
| Compare two revisions, or a pull request | [`compare`](#compare) |
| List what the checks found | [`findings`](#findings) |
| Apply the safe fixes | [`fix`](#fix) |
| Turn a rule off | [`rules`](#rules) |
| Stop big files from growing, in CI | [`check`](#check) |
| Find every use of a name | [`refs`](#refs) |
| Learn what a change can break, and which tests to run | [`impact`](#impact) |
| Follow a value | [`trace`](#trace) |
| Find the call chain behind a behavior | [`path`](#path) |
| Find stuck flags and late answers | [`state`](#state) |
| Learn whether tests check the code | [`mutate`](#mutate) |

A command reads the Git repository around the current folder, unless you give it a path. Commands share one [cache](../scan/#the-cache) with the app, so the second one is quick. With `--format json`, `--json` or `--stdout`, stdout holds only the JSON. Progress goes to stderr.

## Open the app

```bash
uvx srcly                       # this repository
uvx srcly ~/code/notes          # another folder
uvx srcly --port 8080
```

srcly picks a free port, opens your browser and runs until you press `Ctrl+C`. It listens on `127.0.0.1`. The server can read the files of the repository, so give `--host` another address only on a network that you trust.

## Look at a codebase

### report

Writes `report.md` and JSON files for an agent or a build. [Agents and CI](../reports/) says what each file is for.

```bash
uvx srcly report . --out .srcly
uvx srcly report . --out .srcly --profile frontend --focus src/editor
uvx srcly report . --out .srcly --fail-on high      # exit 1 on a high finding
uvx srcly report . --stdout                         # one JSON document
```

`--profile` sets the weights behind the findings queue. `--metric` sets the metric behind the top files and functions. They are separate rankings.

<!-- flags: report -->

### hotspots

Ranks files or functions by one metric, worst first.

```bash
uvx srcly hotspots . --cohort function --limit 5
```

```text
1. 135 CCN viz/deps/viewModel.ts::buildViewModel:135-515
2. 77 CCN navigation/location.ts::parseLocation:217-283
3. 69 CCN compare/graphModel.ts::buildCompareGraph:109-293
```

<!-- flags: hotspots -->

### explain

Reads one place: the repository, a folder, a file or a function. Any `Start at` value that srcly prints works as `--at`.

```bash
uvx srcly explain .                                  # worst folders, then worst files
uvx srcly explain . --at src/editor
uvx srcly explain . --at "src/app.tsx::App"
uvx srcly explain . --at "src/app.tsx::save@42"      # when two functions share a name
uvx srcly explain . --packages                       # entries, test runner and scripts of each package
```

For a function, it splits the complexity into statements and operators, names the deepest lines, and lists the tests that name it. A name match is not coverage.

<!-- flags: explain -->

### scan

Writes the whole analysis tree as JSON. Use it when you want to do your own analysis.

```bash
uvx srcly scan . --out tree.json
```

<!-- flags: scan -->

## Review a change

### changes

Prints the functions that a branch or a time window edited, with complexity before and after. It is the text form of the [Changes view](../changes/).

```bash
uvx srcly changes                                     # this branch
uvx srcly changes . --window 7d --mode net
uvx srcly changes . --window custom --base main --head my-branch
uvx srcly changes . --window custom --since 2026-11-01T00:00:00 --until 2026-11-08T00:00:00
```

<!-- flags: changes -->

### compare

Compares two revisions: the changed files, how each metric moved, and the import edges that came or went. With no revisions, it compares the merge base with your working tree.

```bash
uvx srcly compare
uvx srcly compare main HEAD
uvx srcly compare main pr:42 --json
uvx srcly compare --dataflow       # also the flows and effects that each function gained or lost
```

A file that srcly could measure on one side only is a coverage change. It has no delta, so lost measurement never looks like an improvement.

<!-- flags: compare -->

### check

Fails when a big file gets bigger. A file is big at more than 5,000 tokens (bytes divided by 4). The limit for each file only goes down. Create the budget with `report`, and commit it if CI must read it.

```bash
uvx srcly report . --out .srcly          # writes .srcly/size_budget.json
uvx srcly check . --ratchet              # exit 1 when a big file grew, or a new one appeared
```

<!-- flags: check -->

## Work through findings

### findings

Lists what the lint, type and srcly checks found, bugs first. See [Work through findings](../findings/).

```bash
uvx srcly findings .
uvx srcly findings . --rule duplicate-type --rule await-in-loop --all
uvx srcly findings . --summary           # only the count of each rule
uvx srcly findings . --starter shop/duration.py:1   # a property test to start from
```

A count is `N/A` when a check that could report the rule did not run. The exit code is 0 either way, so read the count. A Ruff or ESLint rule with no finding is also `N/A`, because srcly cannot tell whether your project has that rule on.

<!-- flags: findings -->

### fix

Prints a diff of the safe fixes. `--write` applies them. srcly first tries them in a scratch copy, runs each package's type check, and keeps only the fixes that add no error.

```bash
uvx srcly fix .
uvx srcly fix . --write
```

It drops an `export` that nothing else uses, and moves a cleanup that Solid ignores into `onCleanup`. It never deletes a file.

<!-- flags: fix -->

### rules

Lists [srcly's rules](../rules/), and turns one off or on. It saves the choice in `srcly.toml`.

```bash
uvx srcly rules
uvx srcly rules off await-in-loop explicit-any
uvx srcly rules on explicit-any
```

<!-- flags: rules -->

## Follow code

### refs

Lists every declaration of a name, what uses each one, and the tests to run. Use it before you move or delete something, and again after.

```bash
uvx srcly refs DocDetail .
uvx srcly refs DocDetail . --no-tests
uvx srcly refs "src/services/docs.ts::fetchDoc" .     # one declaration, when a name repeats
```

<!-- flags: refs -->

### impact

Prints what a change to a function, field or prop can reach, then the tests to run. It needs Node.js 18 or newer, as do `trace` and `state`. See [Trace a value](../data-flow/).

```bash
uvx srcly impact src/format.ts --symbol formatPrice
```

<!-- flags: impact -->

### trace

Prints where a value comes from, where it goes, and where srcly loses track of it. The target is `path[:line[:column]]`.

```bash
uvx srcly trace src/Card.tsx --symbol Card
uvx srcly trace src/save.ts:42:10 --direction back
uvx srcly trace src/save.ts --symbol saveNote --effects    # what it reads, writes and calls
```

<!-- flags: trace -->

### path

Starts from a function or an MCP tool, and prints what it calls. Add a question to rank the call chains that match its words.

```bash
uvx srcly path notes_create "how is a note saved"
```

<!-- flags: path -->

### state

Finds state in TypeScript that no code names: values that several functions write together, busy flags that one path never clears, and a slow old answer that can replace a newer one.

```bash
uvx srcly state .
```

<!-- flags: state -->

## Test the tests

### mutate

Makes one small change at a time in a scratch copy, and runs your tests on each. It is the only command that runs your tests. See [Test your tests](../mutation/).

```bash
uvx srcly mutate --changed --base main -- pnpm vitest run
uvx srcly mutate --at src/lib/query.ts:compareKeys -- pnpm vitest run
uvx srcly mutate --undo -- pnpm vitest run
```

<!-- flags: mutate -->

## Map journeys

These commands read the YAML maps in `docs/journeys/`. See [Map user journeys](../journeys/).

### journeys show

<!-- flags: journeys show -->

### journeys check

<!-- flags: journeys check -->

### journeys gestures

<!-- flags: journeys gestures -->

### journeys diff

<!-- flags: journeys diff -->

### journeys stamp

<!-- flags: journeys stamp -->

### journeys record

<!-- flags: journeys record -->

### journeys files

<!-- flags: journeys files -->

## Map capabilities

These commands read the YAML files in `docs/capabilities/`. See [Map capabilities](../capabilities/).

### capabilities check

<!-- flags: capabilities check -->

### capabilities suggest

<!-- flags: capabilities suggest -->

### capabilities claim

<!-- flags: capabilities claim -->

### capabilities footprint

<!-- flags: capabilities footprint -->

### capabilities shape

<!-- flags: capabilities shape -->

### describe

Prints a prompt that asks an agent to describe the files that have no description. `--apply` stores the answers in srcly's cache.

<!-- flags: describe -->

## List the commands

### commands

Prints every command and its flags. An agent can read this in one call. The list has one more command, `srcly eval`, which is for work on srcly itself.

```bash
uvx srcly commands --json
```

<!-- flags: commands -->
