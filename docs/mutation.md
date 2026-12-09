# srcly mutate

`srcly mutate` changes one function's branches, one at a time, and runs that function's tests on each change. A change that no test notices (a survivor) is behavior that no test checks. It is the one command in which srcly runs a test command.

```bash
cd app && srcly mutate --at src/lib/collections/query.ts:compareKeys -- pnpm vitest run
cd server && srcly mutate --at app/services/file_classes.py:classify -- uv run pytest -q
srcly mutate --at cli.ts:parseArgs --tests cli.test.ts -- node --experimental-strip-types --test
```

`--at` takes `<file>:<symbol>` (or `file::symbol`), relative to the current folder. `Outer.name` picks a method, and `name@line` picks one of several functions with the same name. The command after `--` runs in the copy's version of the current folder, with the test files appended.

When the command names the runner (not a package script) and the current folder holds no config for it, the command runs from the nearest folder between the current folder and the file that does: `vitest.config.*`, `vite.config.*` or `vitest.workspace.*` for Vitest; `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini` or `conftest.py` for pytest; `package.json` for `node --test`. So `srcly mutate --at packages/explorEDA/src/x.ts:f -- pnpm vitest run` from a monorepo root with no Vitest config runs from `packages/explorEDA`. The report's `Ran from` line and a note say so.

## srcly picks the tests

srcly owns the test list: the files `--tests` names, or else the first of these lists whose control mutant dies (see [The run](#the-run)):

1. the test files that import or mock the file (the list `srcly refs` gives);
2. the test files that import a file of the function's callers (the references `srcly refs` lists), one hop up;
3. the same for the callers' callers, two hops up.

A list whose control survives never calls the function, so its tests can kill no mutant: the next list holds only its own new tests. The report names each list it tried (`Tried ...`), the list it chose (`Tests (N, from callers (2 hops))`) and the callers at that hop. The callers come from the symbol index of the run folder (about 11–16 s on explorEDA, built only when list 1 is empty or fails). Tests outside the run folder need their own package's runner: srcly leaves them out and names them in a note. The `Tests` line names the files that really ran a test in the baseline: runner config (a Vitest `include`, pytest `addopts = -k ...`) or a skip (`pytest.mark.skip`, `describe.skip`) can leave a listed file with no test that ran, and Vitest's path filter can run an unlisted one; a note names each (#718). srcly reads them from Vitest's report and from a small pytest plugin (`-p srcly_ran`, loaded from `PYTHONPATH`; not checked when an `env PYTHONPATH=` word or `python -I` hides it, or for `node --test`). On explorEDA, `logDomain` and `countNonpositive` get their tests two hops up and `splitColon` one hop up, with no `--tests`.

The command after `--` names the runner and its options only.

srcly runs three runners, because it must read the command to know which tests run:

| Runner | Forms srcly reads |
| --- | --- |
| Vitest | `vitest`, `vitest run` |
| pytest | `pytest`, `python -m pytest` |
| node:test | `node --test` (node's own flags may come first, such as `--experimental-strip-types`) |

The runner can come after `env A=b`, `corepack`, `pnpm` or `pnpm exec`, `npm exec --`, `npx` or `uv run` (not `uv run --directory`: the tests would run in another folder from the one srcly's paths start in). A package script runs as its own command: `pnpm test`, `pnpm run <name>`, `npm test` or `npm run <name>` (also after `corepack`) whose script is one plain command (no `&&`, `|`, `;` or `$`) runs as `pnpm exec <script>` or `npm exec -- <script>`, with leading `A=b` words as `env A=b`. The report's `Ran as` line shows it.

srcly stops before it runs anything when it cannot read the command ("srcly runs Vitest, pytest or node --test"), or when the command picks tests itself ("the command picks tests itself ... Name the tests with --tests"). These words pick tests:

- a path, glob or name filter after the runner (`vitest run src/zz/a`, `pytest tests/x.py::t`, a script's `node --test '*.test.*'`), and a Vitest mode other than `run` (`vitest related`);
- `--` after the runner (`pnpm test -- <file>`, which runs `vitest run -- <file>`);
- `-t`, `--testNamePattern`, `--exclude`, `--dir`, `--project`, `--shard`, `--changed` (Vitest); `-k`, `-m`, `--deselect`, `--ignore`, `--lf`, `--sw` (pytest); `--test-name-pattern`, `--test-skip-pattern`, `--test-only`, `--test-shard` (node:test).

Another runner (Playwright, `bun test`, `go test`, a shell script) needs support in srcly first: a reader for its words in `server/app/services/mutate/runners.py` (`runner_of`, `PICK_FLAGS`).

A flag's value that srcly does not know as one (`--maxWorkers 2`) reads as a path: write it as `--maxWorkers=2`.

Why one place: when the command and srcly each picked tests, the run used both lists. With `vitest run src/zz/a`, srcly added `b.test.ts` from its own list, and that file killed a mutant that the filter's tests let survive. The report then said "killed" for a test the user had left out. A command srcly cannot read can pick tests in the same way: an `npm test` script that ends in `'*.test.*'` ran every test file, not the one `--tests` named.

## R15's exception

R15 ([recommendations](research/metrics-2026-10-15/originals/recommendations.md), [reconciliation](research/metrics-2026-10-15/reconciliation.md)) says "do not launch mutation suites from Srcly". On 2026-12-06 Byron allowed one exception, with these limits:

- A person or an agent starts it, on one symbol. No scan, `report`, `findings`, `explain` or ranking runs it or reads its results.
- Survivors are leads. The output gives no mutation score and no survivor rate. A survivor can be equivalent: no input that callers can give tells it apart.
- The command after `--` is the user's. srcly does not choose, install or configure a test runner.

The rest of R15 stays: srcly accepts no imported mutation report, and nothing else in srcly runs tests.

## Mutants

The mutants come from the complexity markers that the analyzers already record (the decision points behind `explain`'s branch line). Only markers in the function count, not markers in a nested function: the rule srcly uses for CCN.

| Marker | Mutant |
| --- | --- |
| `if`, `while`, `?:` | negate: the condition becomes `!(c)` or `not (c)` |
| `if` with no `else` whose body ends in `return`, `throw`, `continue` or `break` | drop-guard: the condition becomes `false` |
| `<`, `<=`, `>`, `>=` in such a condition | off-by-one: `<` ↔ `<=`, `>` ↔ `>=` |
| `&&`, `\|\|`, `and`, `or` | swap-logic |
| the function body | control: a throw before the first statement |

`for`, `case`, `catch`, `except`, `with`, `match` and `??` get no mutant. The run order is the control, then off-by-one, drop-guard, swap-logic and negate: off-by-one survives most often and negate least. `--limit N` runs the control and the first N.

## The run

1. srcly copies the Git checkout (tracked and untracked files, not ignored ones) to a temporary folder. It links each `node_modules` to the checkout. Each `.venv` and `venv` in the copy is a folder of its own that links to each entry of the checkout's venv, so a tool that removes and recreates the venv (`uv run` does this when the venv's Python is gone, even with `UV_NO_SYNC=1`; #712) removes only the copy's links. So is any ignored venv one level down (direnv's `.direnv/python-3.x`, #732), and any venv in the checkout, at any depth, that a path in srcly's environment or a leading `env` word of the test command names (`.cache/envs/py314`, #739). If the copy can reach such a venv only through a link into the checkout (a submodule), srcly stops before it runs anything. srcly writes mutants only in the copy, and it plans from one read of the file: if the checkout changes before the copy is done, the run stops. A tool that caches into a linked `node_modules` or `.venv` can still write there. srcly turns off Vitest's results cache for this reason. Before the first test command, srcly reads the checkout's state: the links two levels down in each linked folder, the links in pnpm's `.pnpm/<id>/node_modules`, the bytes of each linked folder's top files, and `git status` (with each listed file's size and mtime). This takes about 0.1 s for 3,050 links on explorEDA. If a link already points into a `srcly-mutate-*` folder (an earlier run removed it), srcly stops before it runs anything. After the baseline and at the end, srcly reads the state again. If a link points into srcly's copy, or the links, top files or `git status` changed, srcly stops with an error. The error names what changed and prints the repair command from the folder that holds the lockfile, such as `pnpm install --offline --config.confirmModulesPurge=false`, `npm install --prefer-offline`, `yarn install --offline`, `bun install` or `uv sync`. A `git status` change can also come from your own edits during the run; the error says so.
2. The unmutated tests run first (the baseline). If they fail, the run is N/A.
3. The control runs next. If the tests pass with a throw at the function's first line, they do not run the function. srcly then tries the next test list (steps 2 and 3 again), and the run is N/A when no list is left.
4. Each mutant is written into the copy, the tests run, and the file is restored. Before each mutant, the copy's file must equal the checkout's, or the run stops. Ctrl+C and SIGTERM restore the file, kill the tests (SIGTERM, then SIGKILL, to the whole process group and to every descendant that left it, such as a test's helper that called `setsid`; #719) and remove the copy. A helper that forked away from its parent before the kill (a daemon) is not found. SIGKILL of srcly itself leaves them.

A run is N/A, with the reason, never "0 survivors", when no test file imports the file or a file of its callers up to two hops (pass `--tests`), when the baseline of a list fails, or when the control survives every list. A function with no decision points of its own has no mutants; the output names its nested functions.

A package script runs as its own command (see above), so srcly can read Vitest's report and turn its cache off. A package script (`pnpm`, `npm`, `yarn` or `bun`) runs only from the folder that holds its `package.json`: from a subfolder, the package manager runs it from that other folder, so srcly stops.

## Outcomes

| Outcome | Rule |
| --- | --- |
| killed | A test failed. The output names the first one. A Vitest run that fails with every test passing (an unhandled rejection) is killed too. |
| survived | Every listed test passed. |
| timeout | The run passed max(5 s, 10 × the baseline), or `--timeout`. srcly kills the whole process group and its descendants. It counts as detected but is listed apart. |
| not a kill | The test files did not load, no test ran, or pytest exited with 2 to 5. |

`node --test` has two outcomes: exit 0 is survived, any other exit is killed.

## Runners

- **Cold** runs the command once per mutant. It is the only runner for `node --test`. `--cold` forces it.
- **Warm Vitest**, when the command names `vitest` with no flag other than `run`: one Vitest instance loads once (Vitest 2, 3 or 4). For each mutant srcly invalidates the file and runs the test files again. On Visual Notes a mutant takes 0.04–0.09 s, against 0.8–1.8 s cold.
- **Warm pytest**, when the command names `pytest`: a fork server, started with the command's own interpreter. It loads pytest and the third-party modules that the tests reach, read with `ast`, never the project's code. It refuses to start if it holds a module from the project. Each mutant runs in a forked child.

The warm Vitest worker reads none of the command's flags, so a flag such as `--config` sends the run cold, with a note. It runs under the command's leading `env A=b` words, and finds `node` on the `PATH` they give, as the cold command does (#744). A warm worker that times out is killed, and starts again after the mutant is off the disk. If a warm worker does not start, or fails the baseline, the run goes on cold and says so, with the worker's whole error and its last stderr lines (40 at most).

The run sets `CI=1`, `UV_NO_SYNC=1` (so `uv run` does not reinstall the project into the linked `.venv`), `pnpm_config_verify_deps_before_run=false` (pnpm 11 checks the deps before `pnpm exec` or `pnpm vitest`, finds them out of date under `CI=1`, and installs in the copy, which re-points every link in the checkout's `node_modules` at the copy; #692), `PYTHONDONTWRITEBYTECODE=1`, and puts the copy's folder first on `PYTHONPATH` (an editable install points at the checkout). Each path in the environment that names a place in the checkout (a whole value, or one entry of a list such as `PATH`) names the same place in the copy, also when it reaches the checkout through a link. A `..`, or a link whose target spells the checkout in another case (macOS), counts too: srcly matches the checkout's folder by file identity (#738). So `VIRTUAL_ENV`, `CONDA_PREFIX` or `UV_PROJECT_ENVIRONMENT` that names the checkout's venv names the copy's, and `uv run --active` recreates only the copy's (#728). Each write gets a later mtime, so a cache keyed on mtime and size cannot mistake one mutant for another.

## Limits

- Python `elif` and `x if c else y` get mutants only when the Python analyzer counts them as decision points.
- In a workspace where a package reaches the code through a linked `node_modules`, the tests may import the checkout's file, not the copy's. The control then survives and the run is N/A.
- An ignored file over 1 MB, or an ignored folder other than the dependency folders, is not in the copy. A test that needs one fails the baseline.
- srcly reads the command, not the runner's config. A Vitest `include` that leaves out a listed file, or pytest `addopts` that add paths, can still change which tests run.
