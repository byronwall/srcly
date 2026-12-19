# srcly mutate

`srcly mutate` changes one function's branches, one at a time, and runs that function's tests on each change. A change that no test notices (a survivor) is behavior that no test checks. It is the one command in which srcly runs a test command.

```bash
cd app && srcly mutate --at src/lib/collections/query.ts:compareKeys -- pnpm vitest run
cd server && srcly mutate --at app/services/file_classes.py:classify -- uv run pytest -q
srcly mutate --at cli.ts:parseArgs --tests cli.test.ts -- node --experimental-strip-types --test
cd tools && srcly mutate --at src/slug.ts:slugify -- bun test
```

`--base main` tells srcly what the change is: survivors on lines it added or changed rank first, and a kill by a test it touched is claimed ([kill strength](#kill-strength-low-signal-survivors-and-ranking)). `--at` takes `<file>:<symbol>` (or `file::symbol`), or `<file>@<line>` for the innermost named function around that line (on `export function f() {`, the function the line opens). The file is relative to the current folder, else to the Git root, so the paths `srcly changes --json` and `git diff` print work as they are. [Mutants you write](#mutants-you-write) (`--patch`, `--replace`) run through the same checks, and `--replay <id>` runs one mutant again. `Outer.name` picks a method, and `name@line` picks one of several functions with the same name. The command after `--` runs in the copy's version of the current folder, with the test files appended.

When the command names the runner (not a package script) and the current folder holds no config for it, the command runs from the nearest folder between the current folder and the file that does: `vitest.config.*`, `vite.config.*` or `vitest.workspace.*` for Vitest; `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini` or `conftest.py` for pytest; `package.json` for `node --test`; `bunfig.toml` or `package.json` for `bun test`. So `srcly mutate --at packages/explorEDA/src/x.ts:f -- pnpm vitest run` from a monorepo root with no Vitest config runs from `packages/explorEDA`. The report's `Ran from` line and a note say so.

## A whole diff in one session

```bash
cd server && srcly mutate --changed --base origin/main --tests tests/test_adapter.py -- ../.venv/bin/python -m pytest -q
srcly mutate --at src/a.py:load --at src/b.py:save --tests tests/test_io.py -- uv run pytest -q
```

`--changed` mutates every code function the diff changed under the current folder, as `srcly changes --mode net` lists them: against `--base` (to `HEAD`, with the working tree's edits, which the copy holds), else this branch against its base. `--base` also does what it does for one function: each function's survivors on the change's lines rank first, and a kill by a test the change touched is claimed. Each changed chunk is found by its lines, not its name: the first line in it whose innermost named function starts in it (a decorator line holds none). Several `--at` run the same way. `--max-functions N` keeps the N functions with mutants that the diff added the most lines to, and lists the rest in `changed.skipped`. `--changed` takes no `--at`, `--patch`, `--replace` or `--replay`; `--list` prints every function's mutants and runs nothing.

The run is one session: one copy, one runner start, one baseline (for the warm pytest session, one coverage run over every file), then one control per function, all in one warm batch, then the mutants of every function whose control died, in one batch, so the session's children and the cold confirmations span functions. A function whose control does not die is N/A, with its control, as in a run of its own. A diff of one changed function is still a whole-diff run (the receipt has `functions` with one entry and no top-level `rows`). The command must run every file from one folder: run `--changed` from each package's folder, with that package's runner. With a pytest command, the warm session swaps the Python files; a TypeScript function in the same diff runs cold (its control decides whether the tests run it). The test list is `--tests`, else the test files that import any changed file (`srcly refs`'s first list); a whole-diff run does not follow callers.

With the same `--tests`, each function's verdicts equal those of a run of its own: each mutant runs with its own function's control and its own file's coverage, and a mutant keeps its ID. Without `--tests`, one function's test list is the union for every file, so a function can get more tests (and kills) than its own `srcly refs` list gives, and none from callers.

## srcly picks the tests

srcly owns the test list: the files `--tests` names, or else the first of these lists whose control mutant dies (see [The run](#the-run)):

1. the test files that import or mock the file (the list `srcly refs` gives);
2. the test files that import a file of the function's callers (the references `srcly refs` lists), one hop up;
3. the same for the callers' callers, two hops up.

A list whose control survives never calls the function, so its tests can kill no mutant: the next list holds only its own new tests. The report names each list it tried (`Tried ...`), the list it chose (`Tests (N, from callers (2 hops))`) and the callers at that hop. The callers come from the symbol index of the run folder (about 11–16 s on explorEDA, built only when list 1 is empty or fails). Tests outside the run folder need their own package's runner: srcly leaves them out and names them in a note. The `Tests` line names the files that really ran a test in the baseline: runner config (a Vitest `include`, pytest `addopts = -k ...`) or a skip (`pytest.mark.skip`, `describe.skip`) can leave a listed file with no test that ran, and Vitest's path filter can run an unlisted one; a note names each (#718). srcly reads them from Vitest's report and from a small pytest plugin (`-p srcly_ran`, loaded from `PYTHONPATH`; not checked when an `env PYTHONPATH=` word or `python -I` hides it, or for `node --test`). On explorEDA, `logDomain` and `countNonpositive` get their tests two hops up and `splitColon` one hop up, with no `--tests`.

The command after `--` names the runner and its options only.

srcly runs four runners, because it must read the command to know which tests run:

| Runner | Forms srcly reads |
| --- | --- |
| Vitest | `vitest`, `vitest run` |
| pytest | `pytest`, `python -m pytest` |
| node:test | `node --test` (node's own flags may come first, such as `--experimental-strip-types`) |
| Bun | `bun test` (Bun's own flags may come first, such as `--smol`; not `--cwd`, which would run the tests in another folder) |

The runner can come after `env A=b`, `corepack`, `pnpm` or `pnpm exec`, `npm exec --`, `npx`, `bunx` or `uv run` (not `uv run --directory`: the tests would run in another folder from the one srcly's paths start in). A package script runs as its own command: `pnpm test`, `pnpm run <name>`, `npm test` or `npm run <name>` (also after `corepack`) whose script is one plain command (no `&&`, `|`, `;` or `$`) runs as `pnpm exec <script>` or `npm exec -- <script>`, with leading `A=b` words as `env A=b`. `bun run <name>` runs as `bunx <script>`, or as the script itself when it starts with `bun` or `bunx`. `bun test` is Bun's test runner, never the package's `test` script. The report's `Ran as` line shows it.

srcly stops before it runs anything when it cannot read the command ("srcly runs Vitest, pytest or node --test"), or when the command picks tests itself ("the command picks tests itself ... Name the tests with --tests"). These words pick tests:

- a path, glob or name filter after the runner (`vitest run src/zz/a`, `pytest tests/x.py::t`, a script's `node --test '*.test.*'`), and a Vitest mode other than `run` (`vitest related`);
- `--` after the runner (`pnpm test -- <file>`, which runs `vitest run -- <file>`);
- `-t`, `--testNamePattern`, `--exclude`, `--dir`, `--project`, `--shard`, `--changed` (Vitest); `-k`, `-m`, `--deselect`, `--ignore`, `--lf`, `--sw` (pytest); `--test-name-pattern`, `--test-skip-pattern`, `--test-only`, `--test-shard` (node:test); `-t`, `--test-name-pattern`, `--only`, `--todo`, `--path-ignore-patterns` (Bun).

Another runner (Playwright, `go test`, a shell script) needs support in srcly first: a reader for its words in `server/app/services/mutate/runners.py` (`runner_of`, `PICK_FLAGS`).

A flag's value that srcly does not know as one (`--maxWorkers 2`) reads as a path: write it as `--maxWorkers=2`.

Why one place: when the command and srcly each picked tests, the run used both lists. With `vitest run src/zz/a`, srcly added `b.test.ts` from its own list, and that file killed a mutant that the filter's tests let survive. The report then said "killed" for a test the user had left out. A command srcly cannot read can pick tests in the same way: an `npm test` script that ends in `'*.test.*'` ran every test file, not the one `--tests` named.

## R15's exception

R15 ([recommendations](research/metrics-2026-10-15/originals/recommendations.md), [reconciliation](research/metrics-2026-10-15/reconciliation.md)) says "do not launch mutation suites from Srcly". On 2026-12-06 Byron allowed one exception, with these limits:

- A person or an agent starts it, on one symbol or on the functions one diff changed (widened from one symbol on 2026-12-10). No scan, `report`, `findings`, `explain` or ranking runs it or reads its results.
- Survivors are leads. The output gives no mutation score and no survivor rate. A survivor can be equivalent: no input that callers can give tells it apart.
- The command after `--` is the user's. srcly does not choose, install or configure a test runner.

The rest of R15 stays: srcly accepts no imported mutation report, and nothing else in srcly runs tests.

## Mutants

Two kinds of operator, each run one mutant at a time. Branch operators come from the complexity markers that the analyzers already record (the decision points behind `explain`'s branch line). Statement operators come from the function's syntax tree. Both follow the rule srcly uses for CCN: only the function's own code counts, not a nested function's.

| Operator | Where | Mutant | Real gaps on the benchmark |
| --- | --- | --- | --- |
| control | the function body | a throw before the first statement | — |
| regex | the pattern of `re.compile` and its kin, `new RegExp`, or a `/regex/` | drop a leading `^` or trailing `$`, drop one item of a class, a class to `[\w\W]`, an unnegated class, `+` ↔ `*`, drop a `?` | 12 of 20 |
| drop-guard | an `if` with no `else` whose body ends in `return`, `throw`, `continue` or `break` | the condition becomes `false` | 15 of 49 |
| return-value | `return x` | `None` or `undefined`; `True` ↔ `False` | 10 of 47 |
| drop-kwarg | a Python keyword argument | removed | 22 of 115 |
| string-literal | a string | `"abc"` → `""`, `""` → `"srcly"` | 16 of 87 |
| empty-except | an `except` or `catch` body | `pass` or `{}` | 2 of 13 |
| delete-call | a call statement (`f(x)`, `await f(x)`) | `pass` or `;` | 6 of 41 |
| swap-constant | an integer or boolean | 0 → 1, 1 → 0, n → n + 1, `True` ↔ `False` | 5 of 37 |
| off-by-one | `<`, `<=`, `>`, `>=` in a condition | `<` ↔ `<=`, `>` ↔ `>=` | none planned |
| swap-logic | `&&`, `\|\|`, `and`, `or` | swapped | 5 of 55 |
| swap-eq | `==`, `!=`, `===`, `!==`; Python `is`, `in` | `==` ↔ `!=`, `===` ↔ `!==`, `is` ↔ `is not`, `in` ↔ `not in` | 3 of 38 |
| swap-quantifier | Python `any(`, `all(`; `.some(`, `.every(` | swapped | 0 of 2 |
| negate | `if`, `while`, `?:` | the condition becomes `!(c)` or `not (c)` | 0 of 90 |
| drop-await | `await x` | `x` (Python: not a whole statement, which delete-call covers) | 0 of 19 |

swap-constant, string-literal and regex also change a module-level constant the function reads by name, such as `_BARE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")` read by `_login_name`. A name counts when the function reads it free: not a parameter, not assigned in the function, not an attribute (`x.LIMIT`), and not only inside a log call or a raise. Its mutants run with that function's control and tests, and show the constant's line.

srcly writes no mutant whose only effect is on what a person or a log reads, because such a survivor is noise (Google's "arid" nodes, the replay benchmark's largest noise class):

- nothing in a log or telemetry call: `print`, a call on a receiver named `log`, `logger`, `logging`, `logfire`, `console`, `span`, `tracer`, `telemetry`, `statsd`, `warnings`, `stderr` or `stdout`; a telemetry method (`incr`, `gauge`, `timing`, `observe`, `set_attribute`, ...) on `metrics`, `stats` or `trace`; a log method (`info`, `warning`, ...) on a receiver with the word `log` in its name; or a function named with `log`, `telemetry` or `metric` and a verb such as `emit`, `record` or `event` (`emit_runtime_log`, not `log_in` or `math.log`). No assignment to a log or span field either (`span.outcome = ...`);
- nothing in a `raise`, `throw` or `assert`, or in an exception's constructor (`ValueError("...")`, `new Error("...")`);
- no string that is a sentence for a person: three or more words with a leading capital or punctuation, and no SQL;
- no docstring, type, JSX, decorator, f-string or template string;
- no swap-constant or drop-kwarg on a duration: a name with the word `timeout`, `sleep`, `delay`, `interval`, `ttl`, `wait`, `backoff`, `seconds` or `ms`, or an argument to such a call.

Nor does srcly write a mutant another operator already makes: no swap-eq on a comparison that is a whole condition (negate), no swap-constant `n` → `n + 1` after `<` or `>=` in a condition (off-by-one), no empty-except on a body that is one call (delete-call) or that only passes or logs, no drop-await in Python on a whole statement (delete-call). A TypeScript `await (f)()` keeps its `await`, since without it the line can join the one above. A regex mutant must compile when the original does, and a pattern in a plain string with a backslash gets none: its text is not the pattern. `for`, `case`, `with`, `match` and `??` get no mutant; an `except` or `catch` without one is counted with them in the report's "no mutant for" list.

The run order is the table's order: the control, then the operators whose survivors were most often real gaps on the replay benchmark (the last column: survivors judged real, out of mutants run, over 35 changed functions in six PRs of a private Python and TypeScript app at srcly 2f9dd90e). Raw survival ranks a little differently, since string-literal and swap-constant survivors are often noise or equivalent. off-by-one had no mutant there and sits by swap-constant, its literal twin; swap-quantifier had two and sits by swap-eq. `--limit N` runs the control and the first N.

## Mutants you write

```bash
cd server && srcly mutate --patch no-restate.diff --patch first-epoch.diff --tests tests/test_adapter.py -- ../.venv/bin/python -m pytest -q
srcly mutate --replace 'src/query.ts:a >= b && flag::a >= b' -- pnpm vitest run
srcly mutate --at src/query.ts:compareKeys --replace 'src/query.ts:return 0;::return 1;' -- pnpm vitest run
```

A reviewer (break-it, the review gate's skill) writes the mutants a branch operator cannot: drop a call, pass another argument, restate a value. srcly runs them with the same copy, baseline, control, timeout and checkout checks as its own, so no hand harness has to.

- `--patch <diff>` is one mutant: a unified diff of one file (`git diff` or `diff -u` output; paths relative to the current folder or the Git root, `a/` and `b/` allowed). Each hunk's old side (context and `-` lines) must occur once in the file; when it occurs more than once, the hunk's `@@ -<line>` picks the one that starts on that line, and srcly stops when none does.
- `--replace <file>:<old>::<new>` is one mutant: `old` must occur exactly once. The file ends at the first `:`, and `old` at the next `::` that no third `:` follows, so `if x:::if y:` replaces `if x:` with `if y:`. Text that holds `::` itself (a slice, a C++ name) needs `--patch`.
- Repeat either flag for more mutants. Every mutant in one run changes one file; with `--at`, that file is `--at`'s, and the run has both srcly's mutants and yours.
- The control is a throw at the first statement of the named function around each mutant (an anonymous callback gives way to the named function around it). srcly places a mutant by its smallest change, read in the mutated file: a line added at the end of a body is in that function, a line added above `def` is not, and a change to the `def` line itself is. The first one picks the test list, as `--at`'s does. Each other function gets its own control with that list: when its control survives, the tests do not run that function, and its mutants are not a kill, without a run. A mutant outside any function has no control, and the report says so.
- A mutant that does not compile (Python) or parse (TypeScript, JavaScript) is not a kill, and does not run: it can only fail every test.

## Mutant IDs and --replay

Every mutant has an ID, `m` and 11 hex digits: a hash of the file, the operator, the line, the column and the text it changes for srcly's own; for yours, the smallest change each edit makes (line, column, old text, new text). The same mutant gets the same ID on any machine, and a `--patch` and a `--replace` that make the same change share one. An ID holds a line, so it lasts while the file above the mutant does not change.

Each run records each mutant it planned, however the run ends (an N/A or stopped run too), under `$SRCLY_CACHE_DIR/mutants/<id>/` (default `~/.cache/srcly/mutants/`), one record per checkout: the folder it ran from, the file and its hash, the edits with their context and line, the command and the tests. `--list` records nothing. `srcly mutate --replay <id>` runs that one mutant again, with its function's control, from that folder, with the recorded command and tests unless the call gives others (`srcly mutate --replay m3f2a9c01b7d --tests tests/test_new.py`, to check that a new test kills it). `--tests` and `--receipt` paths are relative to the folder you call from. When the mutant ran in several checkouts (worktrees of one repo), replay picks the one you call from inside, and stops when you are in none of them.

When the file changed since the run:

- srcly's own mutant is found again by its operator and text when they occur once in the function; else srcly stops.
- your mutant is found again by its context. When its old text occurs more than once (the hunk's line picked one), srcly stops: the line may now hold the other one.
- a mutant found at another line gets a new ID; the receipt keeps `replay` (the old ID) and adds `replayed_as` (the new one), and a note says so.

## The receipt

`--format json` prints the receipt, and `--receipt <file>` writes it as well as the report, before the report is formatted and through a temporary file, so a report that fails (or a run that is killed while printing) leaves a whole receipt; the failure message names its path, and a run with no `--receipt` saves one in the system temp folder. Every run writes it, however it ends: `end` names the `reason` (`finished`, `na`, `planned` for `--list`, `stopped` with the message as `why`, `interrupted` for Ctrl+C or SIGTERM, `error` with the exception as `why`) and the `state` the run last worked in (`plan`, `copy`, `baseline` or `mutate`). It holds `schema` (1: a new field keeps it, a changed or removed one raises it), the srcly version, `srcly_commit` and `srcly_dirty` (the commit the running srcly was built from and whether its checkout had uncommitted changes; the commit comes from the checkout srcly runs from or a Git install's record, and is `null` for an index wheel; the text report prints it on its second line), the checkout (`top`, `head`, `dirty`), when the run started and how long it took, the command and how it ran (`ran_as`, `run_from`), the tests and where they came from, every test list tried, the runner, the copy, start and baseline times, the timeout, the control (`control`) and the other functions' controls (`controls`), and per mutant: `id`, `kind`, `source` (`srcly`, `patch` or `replace`), `name`, `function`, `line`, `old`, `new`, `outcome`, `why`, `secs` and `failed`, the tests that failed, in each runner's own words (pytest node ids, Vitest `<file> > <test>`, node --test names). A warm pytest kill stops at its first failure, so its `failed` names that test. The warm pytest session adds `jobs`, `selection` (`covering tests` or `every test`), `cold_baseline_s`, `cold_timeout_s`, `mutants_s` (the warm children's wall time), `checks_s` (the kill checks') and `confirm_s` (the cold runs' wall time), and per mutant: `runner` (`warm` or `cold`: whose verdict `outcome` is), `tests_run` (how many tests the warm child ran), `coverage` (`none` when no test ran its lines), `warm` (the warm verdict a cold run replaced: `survived`, `timeout`, or `killed` when its check did not back the kill), `cold` (the cold run's `outcome`, `why` and `secs`) and `went_cold` (why the session did not run it). A mutant you wrote also has `edits`, each edit's smallest change (`line`, `col`, `old`, `new`): a mutant of several hunks shows only its first in `line`, `old` and `new`. The warm Vitest worker adds `jobs`, `selection`, `cold_baseline_s`, `cold_timeout_s`, `checks_s` (the unmutated run that backs its kills) and `confirm_s`, and per mutant `runner`, `warm`, `cold` and `went_cold`, as the pytest session's.

A whole-diff run (`--changed`, or several `--at`) keeps the session in the run's receipt (`checkout`, `command`, `tests`, `runner`, `baseline`, the timeouts, `notes`, and the times `copy_s`, `startup_s`, `baseline_s`, `mutants_s`, `checks_s`, `confirm_s`, once), `counts` summed over the functions, `changed` for `--changed` (`base`, `base_sha`, `head_sha`, `includes_worktree`, `functions`, and `skipped`, each with `file`, `symbol` and `why`), and `functions`: one receipt per function in the one-function shape (`file`, `symbol`, `lines`, `decision_points`, `mutants`, `control`, `rows`, `counts`, `na`, and the session's `command`, `tests`, `runner`, `baseline`, timeouts and `jobs`; not its times), with `changed` (the chunk's lines and counts) for `--changed`. It has no top-level `rows`.

[Kill strength and ranking](#kill-strength-low-signal-survivors-and-ranking) add, per mutant: `evidence` (on a pytest kill: each failure's `test`, `when`, `kind`, `exc`, `where`, `msg` and `touched`, plus `probe` on one an evidence run found, `after_failure` on one that came after another failure in a cold run, and `seen`, the kind it had, when srcly set `uncovered`), `strength` (`strong` or `weak`, on a kill with evidence), `claimed` (with `--base`, on a kill with evidence), `tags` and `tag_why` (on a low-signal mutant, also in `planned`), and on a survivor `rank` (1 is first), `rank_reasons` and `lead` (`false` when tagged). The run adds `leads` (survivors with no tag), `weak_kills`, `tag_counts` (per tag: `killed`, `survived`, `other`), `evidence_s` (the evidence runs' wall time), `stop` (how far a warm kill ran), and with `--base`: `base`, `merge_base`, `changed_lines` (the file's changed lines as `[first, last]` ranges) and `touched_tests` (the test node ids the change touched).

## The run

1. srcly copies the Git checkout (tracked and untracked files, not ignored ones) to a temporary folder. Each `node_modules` in the copy is a folder of its own with a link to each package of the checkout's (and to `.bin`, `.pnpm` and `.modules.yaml`); a workspace package links to the checkout's folder, whose ignored build (`dist`) the copy does not hold, and tool caches (`.vite`, `.vite-temp`, `.cache`) are the copy's own, so Vite and Vitest write them in the copy, never the checkout (#797). A folder that another tool removes or rebuilds while srcly copies (a venv rebuild, an install) stops the run with that reason (#824). Each `.venv` and `venv` in the copy is a folder of its own that links to each entry of the checkout's venv, so a tool that removes and recreates the venv (`uv run` does this when the venv's Python is gone, even with `UV_NO_SYNC=1`; #712) removes only the copy's links. So is any ignored venv one level down (direnv's `.direnv/python-3.x`, #732), and any venv in the checkout, at any depth, that a path in srcly's environment or a leading `env` word of the test command names (`.cache/envs/py314`, #739). If the copy can reach such a venv only through a link into the checkout (a submodule), srcly stops before it runs anything. srcly writes mutants only in the copy, and it plans from one read of the file: if the checkout changes before the copy is done, the run stops. A tool that caches into a linked `node_modules` or `.venv` can still write there. srcly turns off Vitest's results cache for this reason. Before the first test command, srcly reads the checkout's state: the links two levels down in each linked folder, the links in pnpm's `.pnpm/<id>/node_modules`, the bytes of each linked folder's top files, and `git status` (with each listed file's size and mtime). This takes about 0.1 s for 3,050 links on explorEDA. If a link already points into a `srcly-mutate-*` folder (an earlier run removed it), srcly stops before it runs anything. After the baseline and at the end, srcly reads the state again. If a link points into srcly's copy, or the links, top files or `git status` changed, srcly stops with an error. The error names what changed and prints the repair command from the folder that holds the lockfile, such as `pnpm install --offline --config.confirmModulesPurge=false`, `npm install --prefer-offline`, `yarn install --offline`, `bun install` or `uv sync`. A `git status` change can also come from your own edits during the run; the error says so.
2. The unmutated tests run first (the baseline). If they fail, the run is N/A.
3. The control runs next. If the tests pass with a throw at the function's first line, they do not run the function. srcly then tries the next test list (steps 2 and 3 again), and the run is N/A when no list is left.
4. Each mutant is written into the copy, the tests run, and the file is restored; the warm pytest session instead changes the function in memory and writes only the mutants it runs cold (see [Runners](#runners)), into the copy or into another copy made for a parallel cold run. Before each mutant, the copy's file must equal the checkout's, or the run stops. Ctrl+C and SIGTERM restore the file, kill the tests (SIGTERM, then SIGKILL, to the whole process group and to every descendant that left it, such as a test's helper that called `setsid`; #719) and remove the copy. A helper that forked away from its parent before the kill (a daemon) is not found. SIGKILL of srcly itself (or a closed terminal) cannot be caught: a reaper process beside srcly, in its own session, learns each test process group srcly starts, and when srcly dies without ending its run it kills those groups the same way and removes the copy (#800). Each copy's `owner` file names its srcly; a run's start removes any `srcly-mutate-*` folder whose srcly is gone, for when the reaper died too.

A run is N/A, with the reason, never "0 survivors", when no test file imports the file or a file of its callers up to two hops (pass `--tests`), when the baseline of a list fails, or when the control survives every list. A function with no statement an operator can change has no mutants; the output names its nested functions.

A package script runs as its own command (see above), so srcly can read Vitest's report and turn its cache off. A package script (`pnpm`, `npm`, `yarn` or `bun`) runs only from the folder that holds its `package.json`: from a subfolder, the package manager runs it from that other folder, so srcly stops.

## Outcomes

| Outcome | Rule |
| --- | --- |
| killed | A test failed. The report names every test that failed (`failed` in the receipt): pytest's node ids (failures and errors), Vitest's `<file> > <describe> > <test>`, node --test's test names. A Vitest run that fails with every test passing (an unhandled rejection) is killed too. |
| survived | Every listed test passed. With the warm pytest session: no test ran the mutant's lines in the baseline (`coverage: none`, not run), or the warm child's covering tests passed and the cold run of every listed test agreed. |
| timeout | The run passed max(5 s, 10 × the baseline), or `--timeout`. srcly kills the whole process group and its descendants. It counts as detected but is listed apart. |
| not a kill | The test files did not load, no test ran, pytest exited with 2 to 5, the mutant does not compile or parse, or the control of its function survived. |

`node --test` reports a test file with no test in it as one passing test named after the file, and a file that does not load (a syntax error, a missing import, a throw at the top) as one failing test named after it, so its exit code alone would count a file that did not load as a kill. srcly reads its default reporters (spec, and TAP before Node 23): a failing test that is not a file is killed; a failing file is not a kill ("a test file failed to load"); a run in which no test passed or failed (only files, or every test skipped or todo) is not a kill ("no test ran"). With a reporter srcly cannot read (`--test-reporter=dot`), exit 0 is survived and any other exit is killed.

For every runner, a mutant whose run passes with no test run (each listed test skipped) is not a kill.

## Kill strength, low-signal survivors and ranking

A kill by a test that never checks the result reads as coverage, and a survivor in a log line reads like a gap in a guard. srcly tells them apart on pytest runs, with the pytest plugin it already loads (cold) and inside the warm session.

**Evidence.** Each failing test gets one kind, from its exception:

| Kind | Rule | Strong | Claims |
| --- | --- | --- | --- |
| `assert` | An `AssertionError` or `pytest.fail`, whose innermost project frame (the deepest frame under the checkout's Git root, in srcly's copy, that is not in `site-packages`, `dist-packages` or a venv) is a test file: a plain `assert`, unittest's `assertEqual`, numpy's `assert_array_equal` called from the test. | yes | yes |
| `through` | The traceback, an explicit `raise ... from` cause, or a member of an exception group passes through a function the mutant changed (implicit `__context__` is not followed). | yes | no |
| `in-test` | Any other exception whose innermost project frame is a test file: the test choked on the result in its own code. Weak, like any error raised after the function returned: in one benchmark case a test that reads `entry.op` from every appended row crashed on an extra settings row that none of its assertions checks. | no | no |
| `timeout` | pytest-timeout's own message, or raised inside `pytest_timeout`. | no | no |
| `xpass` | A strict `xfail` passed. | no | no |
| `downstream` | Anything else: an error in a later helper, a fixture or a library. | no | no |
| `uncovered` | Set by srcly: the test never ran the mutant's lines in the coverage baseline, so its failure is an order effect or a flake. It replaces the kind the test had (kept in `seen`). | no | no |

A kill is `strong` when one of its counted failures is strong, else `weak`. With `--base`, it is `claimed` when a test the change touched (a test function whose lines, decorators included, the change added or changed) failed with `assert` in the test itself (not in a fixture's setup). A kill with no evidence (Vitest, `node --test`, a pytest run without srcly's plugin) gets no strength.

**How far a kill runs.** The warm child that gives a kill its verdict still stops at its first failure, as in M3, so `outcome`, `failed`, `tests_run` and the timings stay what they were, and the verdicts still equal a cold run's. When that first failure is not strong, or `--base` names touched covering tests and none of them has checked the result, srcly starts a fresh child with the same mutant on the covering tests after that failure (touched ones only, while the claim is open) and stops at its first failure again; up to three rounds per kill. A fresh child each time, so a failure's leftover state reaches no later test, and a strong failure found this way counts only when the same tests pass unmutated in another child (`probe: true`). A timeout or crash in an evidence run ends the search. Running on past the first failure in the verdict child would be cheaper, but a timeout there turns a kill into a timeout, skipping tests breaks pytest's fixture teardown, and a failure that leaves state behind makes the next failure look strong. A cold run runs every test, so only its first failure counts; the rest are kept with `after_failure: true`. A cold kill's evidence is not checked unmutated, and without the warm session's coverage map nothing marks it `uncovered`, so a flaky first failure can read strong.

**Low-signal tags.** A mutant gets a tag, and its survivor ranks below every untagged one, when the syntax says what it changes is unlikely to matter. A tag never removes a mutant; the report counts how many of each tag the tests killed, so a tag the tests often kill shows it.

| Tag | Rule |
| --- | --- |
| `observability` | The change reaches only a log level (`level=LogLevel.*` or `logging.*`, or `level=` on a log call), the arguments of a call that opens a trace span (`with Span(name=...)`, `tracer.start_span(...)`), a field such as `span.outcome`, an `if` whose every branch only logs or sets span fields (`print` and `stdout` are output, not logs), or an argument that the callee (in the same file) reads only in log calls or exception messages. |
| `message` | Text a person reads: the string of a `hint=`, `message=`, `msg=`, `description=`, `help=` or `note=` argument to a log call, an exception or a same-file function that only logs it (or that argument dropped); a placeholder for hidden text such as `"[redacted SQL]"` (not one the code compares); or the message an exception class passes to `super().__init__`. |
| `fallback` | The string after `or`, `\|\|` or `??`: it matters only when the left side is empty. A number (`args.port or 8080`) is not tagged. |
| `threshold` | The end of a `[:N]` slice, N 10 or more, moved by one: a display cap. Other slice bounds are offsets. |
| `cycle-guard` | `seen.add(id(x))` or `visited.add(id(x))` deleted: it matters only on a cycle or a shared reference. |
| `empty-match` | A trailing `.+` and `.*` swapped in a pattern used only to replace text: they differ only when nothing follows. |

**Ranking.** Survivors are ordered by stated reasons, never a score: leads (no tag) before low-signal ones; then a survivor on a line the change added or changed (`--base`); then a mutant you wrote (`--patch`, `--replace`: a defense the change claims); then a mutant of a guard that returns or raises; ties keep srcly's plan order. `rank_reasons` names the reasons that applied. One run mutates one function, so whether it is reachable from an entry point is the caller's to order across runs.

`--base <branch or commit>` names the change: srcly diffs the working tree against the merge base of that ref and `HEAD`, so uncommitted edits count, and a file Git does not track counts as all new. It reads the target file's changed lines and the listed test files' changed lines.

## Runners

- **Cold** runs the command once per mutant. It is the only runner for `node --test` and `bun test`. `--cold` forces it.
- **`bun test`** gets each test file as `./<path>`: Bun reads a bare word as a substring filter on every test path, so `a.test.ts` would also run `lib/a.test.ts`. srcly adds `--reporter=junit --reporter-outfile=<scratch file>` and reads each test's result from it, with Bun's summary (`N pass`, `N fail`, `N error`). Bun counts a test file that does not load as one failed test and one error, and leaves it out of the report (with no report at all when it is the only file): srcly reads that run as not a kill, as for the other runners. A filter that matches no file also exits 1, and a run that stops before Bun prints its summary (the code under test calls `process.exit` while loading) writes neither: both are not a kill. An error with every listed file loaded and every test passing (an error between tests) is a kill, as Vitest's unhandled errors are. Bun starts in about 0.1 s, so there is no warm Bun runner.
- **Warm Vitest**, when the command names `vitest` with no flag other than `run`: one Vitest instance loads once (Vitest 2, 3 or 4). For each mutant srcly writes it into the copy, invalidates every module in Vitest's module graphs (so each plugin's `resolveId`, `load` and `transform` run again, as in a cold run, and a module a plugin builds from a mutated file is built again), clears the last run's results and runs the test files again; the report holds only this run's files. On Visual Notes a mutant takes 0.04–0.09 s, against 0.8–1.8 s cold; on a larger React client whose tests start jsdom per file, about 0.6 s against 0.85 s.
- **Warm pytest**, when the command names `pytest`: one pytest session, started with the command's own interpreter and arguments, collects the tests once, `conftest.py` and the project's imports included. Then it forks a child per mutant, and the child swaps the code object of each function the mutant changes, in memory: nothing is written to disk. On a 300-line write-path method (143 tests, about 7 s of imports before the first test) a mutant takes 0.3–0.8 s, against about 11 s cold.

The warm pytest session:

1. **Baseline with coverage.** The baseline runs every test in one child with coverage.py on the target file, one coverage context per test, with no data file. It gives the tests that ran each line, each test's seconds and the test files that ran. coverage.py comes from the test environment, or else from srcly's own install, loaded only in that child. With neither (or with pytest-cov already measuring), every mutant runs every test, and a note says why.
2. **A cold baseline beside it, and parallel probes.** The command runs cold once, in the same copy, while the session starts; if it fails there, it runs once more alone. Both must pass with the same number of tests, or the run goes cold (`warm pytest failed the baseline (...)`). The cold baseline's time sets the cold runs' timeout (`cold_timeout_s`). Beside the warm baseline, `jobs - 1` children run every test unmutated at the same time: when one of them fails (or the baseline fails and passes alone), the tests collide side by side (a fixed port, a lock file, one database), so the mutants and the cold runs go one at a time, and a note says why.
3. **Covering tests only.** A mutant runs the tests that ran its lines in the baseline, in collection order, and stops at its first failure. Its lines: the statement that holds the changed text, for srcly's own mutants (coverage credits a multi-line call or string to the lines its bytecode names, so a mutant on a plain string line below an f-string would otherwise look unrun); a mutant on the `def` line, a decorator or module-level code, which ran at import, runs every test; for a drop-guard, the guard's body (only a test that enters the body can tell `False` apart); the whole function for a control and for a mutant you wrote. A mutant whose lines no test ran is `survived` with `coverage: "none"` and `tests_run: 0`, and does not run: no test reaches it. A control whose function no test runs runs every test, so it survives as it does cold. Both the warm verdicts and "no coverage" count only once the function's control died in memory: when it did not (the tests run the function in a subprocess, or reload its module, where neither the swap nor coverage reaches), every mutant of that function runs cold.
4. **The swap.** The child compiles the mutated file and swaps each changed function's code object into every live function that runs it (a method, an imported name, a decorator's wrapped function: they share the one function object). The swap is refused, and the mutant runs cold, when it would not give the mutant's behaviour: module-level or class-level code differs (a constant, a default argument, a decorator); a changed function ran before the tests, at import or collection (so what it computed then stays; watched with `sys.monitoring` on Python 3.12 and later, else with `sys.setprofile` until the tests are collected); a changed function has no live object, or its live code is not a fresh compile of the file (rewritten at import); its free variables change; or the tests import the file only while they run. A note counts each reason.
5. **In parallel.** Up to `--jobs N` children run at once (default half the cores, at most 8). Each runs in its own process group; at the timeout srcly's session kills the group and every descendant that left it (#719). pytest's `tmp_path` folders go under srcly's scratch folder (`PYTEST_DEBUG_TEMPROOT`, unless set), since a child exits without pytest's clean-up.
6. **Kill checks.** A warm kill counts only when its failing test passes unmutated with the same tests before it, in the same order, in another child: a test that leans on a test outside the covering set, or on running alone, fails there too, and the mutant runs cold.
7. **Cold confirmation.** Every warm survivor, every warm timeout, every kill its check did not back and every mutant the session refused or could not run then runs cold, with the mutant written to a copy's file, and the cold verdict stands. Cold runs go up to `--jobs` at once, each in its own copy of the checkout (made when needed, about 1.5 s each). A survivor that the cold run kills gets a note: the swap missed something, or a test is flaky. Warm kills are not rerun.

On the same write-path method (34 mutants and the control): 28 s in all, against 459 s cold, with every verdict the same: copy 1.5 s, session start 8.7 s, baseline 3.1 s, 35 mutants 2.7 s with 7 jobs, and two survivors confirmed cold together in 11 s.

The warm Vitest worker's verdicts count as cold ones would only where the two cannot differ:

1. **Refused setups.** srcly runs cold, with a note, when a Vitest project keeps modules between test files (`isolate: false`, also per pool in Vitest 2 and 3; a `vmThreads` or `vmForks` pool; `singleFork` or `singleThread`; a pool other than `forks` or `threads`), has a `globalSetup` (it runs once for the worker and once per cold run), runs in a browser, has a plugin other than Vite's and Vitest's own with a hook that runs once per server (`buildStart`, `configureServer`, `watchChange`, `handleHotUpdate`, `hotUpdate`: what it builds from a source file would not follow a mutant), or when a file the run mutates is one the config itself imports (it loads once, with the config). A plugin that caches what `load` or `transform` built and ignores Vite's invalidation would be stale in watch mode too; srcly assumes plugins honor it.
2. **Two baselines.** The command runs cold once while the worker starts; the warm and cold baselines must pass the same tests, compared by file and name, or the run goes cold.
3. **Controls.** A function whose control survives warm is run cold at once: when the cold control dies, the worker does not see the file the tests run, and every mutant of that function runs cold.
4. **Kills.** After the controls, and again after the mutants, one unmutated warm run must pass the baseline's tests; when it does not, every warm kill since the last such run runs cold, and so does a kill made before the worker restarted (after a timeout). A control's verdict is final before its function's mutants run. A kill does not need its own check: each test file runs in a fresh worker with fresh modules, so a kill cannot lean on another mutant's state.
5. **Everything else is confirmed cold**: every warm survivor, timeout and not-a-kill runs cold, up to `--jobs` at once, each in its own copy, and the cold verdict stands. Before the first parallel cold runs, every copy runs the tests unmutated at once; when one fails, the tests collide side by side (a fixed port, a file) and the cold runs go one at a time.

The warm Vitest worker reads none of the command's flags, so a flag such as `--config` sends the run cold, with a note. It runs on Node, so `bunx --bun vitest run`, which runs Vitest on Bun, runs cold too. It runs under the command's leading `env A=b` words, and finds `node` on the `PATH` they give, as the cold command does (#744). A warm Vitest worker that times out is killed, and starts again after the mutant is off the disk. If a warm worker does not start, or fails the baseline, the run goes on cold and says so, with the worker's whole error and its last stderr lines (40 at most). The pytest session does not start under pytest-xdist (`-n`), or when collection fails.

The run sets `CI=1`, `UV_NO_SYNC=1` (so `uv run` does not reinstall the project into the linked `.venv`), `pnpm_config_verify_deps_before_run=false` (pnpm 11 checks the deps before `pnpm exec` or `pnpm vitest`, finds them out of date under `CI=1`, and installs in the copy, which re-points every link in the checkout's `node_modules` at the copy; #692), `PYTHONDONTWRITEBYTECODE=1`, and puts the copy's folder first on `PYTHONPATH` (an editable install points at the checkout). Each path in the environment that names a place in the checkout (a whole value, or one entry of a list such as `PATH`) names the same place in the copy, also when it reaches the checkout through a link. A `..`, or a link whose target spells the checkout in another case (macOS), counts too: srcly matches the checkout's folder by file identity (#738). So `VIRTUAL_ENV`, `CONDA_PREFIX` or `UV_PROJECT_ENVIRONMENT` that names the checkout's venv names the copy's, and `uv run --active` recreates only the copy's (#728). Each write gets a later mtime, so a cache keyed on mtime and size cannot mistake one mutant for another.

A command whose leading `env` words undo one of these (`env UV_NO_SYNC=0 ...`) is refused before anything runs (#823). Between the baseline and the end, srcly checks the checkout's linked dependency folders (their links two levels down, pnpm's `.pnpm` packages, their top files, and each venv's installed packages in `lib/python*/site-packages` by name, so an install or a sync through the copy's `lib` link shows) and `git status`. A link re-pointed into srcly's copy can only be the test command, and the stop says so; any other change is named without blame, since an install in another terminal looks the same (#814). Either way srcly stops and prints the repair command.

## Limits

- Python `elif` and `x if c else y` get mutants only when the Python analyzer counts them as decision points.
- An ignored file over 1 MB, or an ignored folder other than the dependency folders, is not in the copy. A test that needs one fails the baseline.
- In a workspace where a package reaches the code through a linked `node_modules`, the tests may import the checkout's file, not the copy's. The control then survives and the run is N/A.
- srcly reads the command, not the runner's config. A Vitest `include` that leaves out a listed file, or pytest `addopts` that add paths, can still change which tests run.
