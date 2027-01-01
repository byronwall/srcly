# srcly

srcly maps a codebase as a treemap. It reads a repository into folders, files, functions and nested scopes, measures size, complexity, change history, findings and data flow, and shows where the code needs a look. It runs on your machine: no account, no upload.

```bash
uvx srcly
```

That scans the enclosing Git repository and opens the app in your browser. It needs [uv](https://docs.astral.sh/uv/); uv fetches Python 3.13 if you lack it. Pass a path (`uvx srcly ~/code/app`) or `.` to scan only the current folder. `--port`, `--host` and `--no-open` change how the local server starts.

[Website](https://byronwall.github.io/srcly/) · [Get started](https://byronwall.github.io/srcly/docs/get-started/) · [CLI guide](https://byronwall.github.io/srcly/docs/cli/) · [Changelog](https://byronwall.github.io/srcly/docs/changelog/) · [Project page](https://byroni.us/projects/srcly)

![The treemap of srcly's own repository beside the explorer tree](site/public/screenshots/treemap.jpg)

## A tour of the views

Every screenshot is srcly scanning its own repository.

### Treemap and Hot Spots

Tile area is lines of code. Color follows the metric you pick in the **Color** picker at the top of the map, and it is calm by default: in each folder or file, only the hottest few units get a color. Red marks the hottest 3% of the weight, yellow the next 5%, and a value must also pass a floor, so a clean folder shows no color. N/A (the metric does not apply, or its tool did not run) has its own gray and is never shown as 0. The explorer on the left holds the same tree with sortable columns. **Hot Spots** ranks files and functions by the metrics you choose. Click selects a tile and shows its numbers in the inspector, double-click zooms in, and ⌘-click (or Ctrl-click) opens the code, with the lines that set the colored metric marked.

![Hot Spots ranking srcly's files beside the treemap](site/public/screenshots/hotspots.jpg)

### 2×2

Plots two metrics against each other in named quadrants (Activity, Blast radius, Component weight, Comment noise and Findings), so you can find complex code that also changes often. Drag a cut-off line to move items between quadrants.

![The Activity 2×2 with the Hot mess quadrant selected](site/public/screenshots/quadrant.jpg)

### Graph: imports, symbols and data flow

The Graph view has three modes. **Imports** draws TypeScript and Python imports, with `tsconfig` aliases resolved. **Symbols** centers one function, class or component and shows what refers to it and what it refers to. **Data flow** traces how a value moves through calls in TypeScript, JavaScript and Python. Pick where to start from the start list (routes, entry points and files with exports), then read the outcome and the places the trace stops. Data flow needs Node.js 18 or newer; without it the mode says N/A with the reason, and the rest of srcly works.

![A data-flow trace from a route, with where the trace stops](site/public/screenshots/data-flow.jpg)

### Changes and Compare

**Changes** shows the code chunks that a branch or a time window edited, with before → after complexity and what to review first. **Compare** diffs two refs, a PR (`pr:<n>`) or a worktree, and says which risk metrics got worse or better. A file measured on one side only is a coverage change, never an improvement.

![The Changes view over the last 30 commits, with BodyWalker.expr_Call selected](site/public/screenshots/changes.jpg)

![Compare mode: risk metrics and changed files](site/public/screenshots/compare.jpg)

### Flows

A grid of every entry function against the files its static call tree reaches. A full column is shared code. A lone square is a file one flow needs.

![The Flows grid: entry functions against the files they read](site/public/screenshots/flows.jpg)

### Journeys

A journey map is a YAML file in `docs/journeys/` that names an app's screens, the moves between them and the jobs people do on them. srcly draws it, scores each step, and checks it against the code it links. A `part_of` field frames a screen's parts inside its page. `srcly journeys check` fails when a linked file changed since the map was stamped.

For an app with several panes, a map can also describe the whole window. **States** shows each window as a screenshot with the move into it, and **Controls** shows what each gesture does in each pane. `srcly journeys gestures` lists the clicks, keys and drags that a React or Solid app handles, and `check` names the ones whose code changed. See the [journeys guide](https://byronwall.github.io/srcly/docs/journeys/) and [docs/journeys/README.md](docs/journeys/README.md).

![The Journeys view of srcly's own screens](site/public/screenshots/journeys.jpg)

### Capabilities

When a repo has `docs/capabilities/*.yaml`, the Capabilities view maps each product promise to the code and tests behind it. `srcly capabilities check` fails on a stale pointer, an unclaimed new file or a built capability with no test. See [docs/capabilities.md](docs/capabilities.md).

## Findings

The **Findings** view lists every finding of the scan in one ranked list, in the same order as `srcly findings`. A rule list groups the rules as Bug, Dead and Style, with a true count on each. Each row shows the file, the line and the full message. Click a row to open the code at that line. Pick a rule and the tree gets a column for it, where each finding counts once, so the folder counts match `srcly findings --summary` for the rules it prints. Data-flow findings appear in the same list, but not in `srcly findings`. Reach the view from the view switch, from a Hot Spots row, from the 2×2 and from the code view.

![The Findings view of srcly's own scan](site/public/screenshots/findings.jpg)

A finding comes from a checker or from srcly's own rules. srcly runs `tsc` and `eslint` when the project has them, `ruff` for Python (bundled), and its own rules for dead exports, unreachable files, duplicate types and helpers, import cycles and unsafe TypeScript. On a TypeScript project, `report` and the app also run data-flow facts and implicit-state checks (Node.js 18 or newer; `report --no-dataflow` skips them). A checker that is missing, fails or times out leaves its files N/A with the reason, never 0.

```bash
uvx srcly findings . --summary            # a count per rule
uvx srcly findings . --rule duplicate-type  # path:line rule message
uvx srcly rules                          # every rule; `srcly rules off <rule>` turns one off
uvx srcly fix .                           # diff of the safe fixes; --write applies them
```

Each finding has a confidence tier (`high`, `medium` or `low`). `fix` never deletes a file, touches only `high` findings, and `--write` checks each fix with the package's own type check first.

## Mutation testing

```bash
cd server && uvx srcly mutate --at app/services/file_classes.py:classify -- uv run pytest -q
```

`mutate` changes one function's code one small step at a time (negate a condition, drop a guard, `<` to `<=`, `&&` to `||`) in a scratch copy and runs its tests on each. A change no test notices is behavior no test checks. It is the only command that runs your tests, and only when you ask. It works with Vitest, pytest, `node --test` and `bun test`.

```bash
uvx srcly mutate --changed --base main -- pnpm vitest run   # only the statements your branch touches
uvx srcly mutate --undo -- pnpm vitest run                  # which of your edits does no test need?
uvx srcly mutate --replay <id> --tests <new test>           # does the new test catch that survivor?
uvx srcly mutate --in src/cart.py --probe 'uv run python probe.py' -- uv run pytest -q   # a whole file: where are its tests weakest?
uvx srcly mutate --against                                  # what do the new tests catch that the old ones missed?
```

Start with the [mutation testing guide](https://byronwall.github.io/srcly/docs/mutation/). [docs/mutation.md](docs/mutation.md) is the full reference.

## For coding agents

Every view has a headless command that shares the app's cache. Machine-readable output is the only thing on stdout.

```bash
uvx srcly report . --out .srcly       # report.md, findings.json, hotspots.json, tree.summary.json, ...
uvx srcly explain . --at client/src   # one folder, file or file::symbol at a time
uvx srcly hotspots . --metric complexity --limit 25
uvx srcly changes . --window 7d
uvx srcly compare main pr:42
uvx srcly check . --ratchet           # fail when a file over the size budget grows
uvx srcly refs <name>                 # every declaration of a name and what references it
uvx srcly trace <file> --symbol <name>   # where a value comes from and goes
uvx srcly impact <file> --symbol <name>  # what a change can reach, and the tests to run
uvx srcly path <function> "<question>"   # the call chains that match a question
uvx srcly state .                     # implicit state: stuck flags, late answers
uvx srcly journeys check              # lint the journey maps
uvx srcly commands --json             # every command and its flags
```

`uvx srcly --help` lists every command. Skills for agents are in [skills/](skills): `srcly-code-quality`, `srcly-capabilities` and `srcly-journeys`. The site also publishes [llms.txt](https://byronwall.github.io/srcly/llms.txt).

The site has the full reference: [commands](https://byronwall.github.io/srcly/docs/cli/), [rules](https://byronwall.github.io/srcly/docs/rules/), [metrics](https://byronwall.github.io/srcly/docs/metrics/), [configuration](https://byronwall.github.io/srcly/docs/configuration/) and [how a scan works](https://byronwall.github.io/srcly/docs/scan/).

## Develop

```bash
git clone https://github.com/byronwall/srcly && cd srcly
(cd server && uv sync)
(cd client && pnpm install)
(cd engine && pnpm install)   # the data-flow engine
./dev.sh                      # API on :8000, Vite on :5173
```

`AGENTS.md` describes the layout. `docs/CODE_MAP.md` maps the code to its parts. The site in `site/` has its own README.

Releases use [release-please](https://github.com/byronwall/srcly/actions/workflows/release-please.yml): give a PR a Conventional Commit title such as `fix: correct scan progress`, then squash merge it. Merging the release PR tags the release and publishes it to PyPI. See [docs/releases.md](docs/releases.md).

## License

[MIT](LICENSE)
