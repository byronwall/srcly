# srcly mutate

`srcly mutate` changes one function's branches, one at a time, and runs that function's tests on each change. A change that no test notices (a survivor) is behavior that no test checks. It is the one command in which srcly runs a test command.

```bash
cd app && srcly mutate --at src/lib/collections/query.ts:compareKeys -- pnpm vitest run
cd server && srcly mutate --at app/services/file_classes.py:classify -- uv run pytest -q
srcly mutate --at cli.ts:parseArgs --tests cli.test.ts -- node --experimental-strip-types --test
```

`--at` takes `<file>:<symbol>` (or `file::symbol`), relative to the current folder. `Outer.name` picks a method, and `name@line` picks one of several functions with the same name. The command after `--` runs in the copy's version of the current folder, with the test files appended.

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

1. srcly copies the Git checkout (tracked and untracked files, not ignored ones) to a temporary folder. It links each `node_modules`, `.venv` and `venv` to the checkout. srcly writes mutants only in the copy, and it plans from one read of the file: if the checkout changes before the copy is done, the run stops. A tool that caches into a linked `node_modules` or `.venv` can still write there. srcly turns off Vitest's results cache for this reason.
2. The unmutated tests run first (the baseline). If they fail, the run is N/A.
3. The control runs next. If the tests pass with a throw at the function's first line, they do not run the function, and the run is N/A.
4. Each mutant is written into the copy, the tests run, and the file is restored. Before each mutant, the copy's file must equal the checkout's, or the run stops. Ctrl+C and SIGTERM restore the file, kill the tests (SIGTERM, then SIGKILL, to the whole process group) and remove the copy. SIGKILL of srcly itself leaves them.

A run is N/A, with the reason, never "0 survivors", when no test file imports the file (pass `--tests`), when the baseline fails, or when the control survives. A function with no decision points of its own has no mutants; the output names its nested functions.

The default test list is the one `srcly refs` and `explain --at` give: the test files that import or mock the file. Test files or folders that the command names itself (`vitest run a.test.ts`, `pytest tests/x.py::t`) are the whole list instead; srcly stops if `--tests` names tests too. A filter that is not a path (`vitest run query`) is not read as a selection.

`pnpm test` or `pnpm run <name>`, from the package folder, whose script is a plain `vitest ...` command runs as `pnpm exec vitest ...`, so srcly can read Vitest's report and turn its cache off. Any other script runs as written, with the exit-code outcomes.

## Outcomes

| Outcome | Rule |
| --- | --- |
| killed | A test failed. The output names the first one. A Vitest run that fails with every test passing (an unhandled rejection) is killed too. |
| survived | Every listed test passed. |
| timeout | The run passed max(5 s, 10 × the baseline), or `--timeout`. srcly kills the whole process group. It counts as detected but is listed apart. |
| not a kill | The test files did not load, no test ran, or pytest exited with 2 to 5. |

A command that is not Vitest or pytest has two outcomes: exit 0 is survived, any other exit is killed.

## Runners

- **Cold** runs the command once per mutant. It works with any command. `--cold` forces it.
- **Warm Vitest**, when the command names `vitest` with no flag other than `run`: one Vitest instance loads once (Vitest 2, 3 or 4). For each mutant srcly invalidates the file and runs the test files again. On Visual Notes a mutant takes 0.04–0.09 s, against 0.8–1.8 s cold.
- **Warm pytest**, when the command names `pytest`: a fork server, started with the command's own interpreter. It loads pytest and the third-party modules that the tests reach, read with `ast`, never the project's code. It refuses to start if it holds a module from the project. Each mutant runs in a forked child.

The warm Vitest worker reads none of the command's flags, so `-t`, `--config` or `--project` sends the run cold, with a note. A warm worker that times out is killed, and starts again after the mutant is off the disk. If a warm worker does not start, or fails the baseline, the run goes on cold and says so.

The run sets `CI=1`, `UV_NO_SYNC=1` (so `uv run` does not reinstall the project into the linked `.venv`), `PYTHONDONTWRITEBYTECODE=1`, and puts the copy's folder first on `PYTHONPATH` (an editable install points at the checkout). Each write gets a later mtime, so a cache keyed on mtime and size cannot mistake one mutant for another.

## Limits

- Python `elif` and `x if c else y` get mutants only when the Python analyzer counts them as decision points.
- In a workspace where a package reaches the code through a linked `node_modules`, the tests may import the checkout's file, not the copy's. The control then survives and the run is N/A.
- An ignored file over 1 MB, or an ignored folder other than the dependency folders, is not in the copy. A test that needs one fails the baseline.
