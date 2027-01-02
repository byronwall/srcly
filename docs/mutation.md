# srcly mutate

`srcly mutate` makes one small change to your code at a time (a mutant) and runs the tests on each. A change that no test notices (a survivor) is behavior that no test checks. srcly works in a scratch copy, so your files do not change. It is the one command in which srcly runs a test command.

## From survivors to tests

A library's `loans.py` has two functions, and two tests that pass:

```python
def late_fee(days, member):
    """What a late book costs, in cents."""
    if days <= 0:
        return 0
    if member and days <= 3:
        return 0
    return min(days * 50, 1000)


def can_renew(loans, reserved, owed):
    """A reader may keep a book for longer."""
    if reserved:
        return False
    return loans < 5 and owed == 0
```

### 1. Run the file, with a probe

A probe is a small script of yours that calls the code on many inputs and prints one case on each line. It has no expected values, so it takes a minute to write:

```python
# probe.py
from loans import can_renew, late_fee

for days in range(-1, 25):
    for member in (True, False):
        print(f"late_fee({days}, {member}) = {late_fee(days, member)}")
for loans in range(8):
    for reserved in (True, False):
        for owed in (0, 50):
            print(f"can_renew({loans}, {reserved}, {owed}) = {can_renew(loans, reserved, owed)}")
```

```bash
srcly mutate --in loans.py --probe 'uv run python probe.py' -- uv run pytest -q
```

```text
24 mutants: 12 killed, 12 survived, 0 timed out, 0 not a kill.

Where the tests are weakest:
  function            mutants run  survived  proven  no test runs the line
  loans.py:late_fee            16         9       8                      3
  loans.py:can_renew            8         3       3                      2

Probe (uv run python probe.py): of 12 survivors, 11 proven to change the output, 1 with the same output (still leads). 56 runs in 0.7 s.
Self-check: the probe noticed 8 of 8 changes that the tests catch, each on a line it runs.

Survivors in 7 statements: leads, not bugs. …
loans.py:3 in late_fee
  drop-guard "days <= 0" → "False" [mdae90bee73c] (no test runs it; PROVEN: output line 2: "late_fee(-1, False) = 0" → "late_fee(-1, False) = -50")
  off-by-one "<=" → "<" [m8e5bf13d54a] (same output, still a lead)
loans.py:14 in can_renew
  swap-constant "5" → "6" [m3b8a1486f01] (PROVEN: output line 75: "can_renew(5, False, 0) = False" → "can_renew(5, False, 0) = True")
…
This run is r20270101-123400-a28c. After new tests, srcly mutate --against r20270101-123400-a28c says what they catch.
```

Read it from the top. The table says where to start: `late_fee`. **PROVEN** means that the change gives a real caller another answer, and the line shows which: without the first guard, a book returned a day early costs −50 cents, and no test fails. "Same output" means that the probe saw no difference. That is still a lead, not proof. The self-check says how far to trust it: the probe noticed all 8 of the changes that the tests catch.

### 2. Decide, and write down what you decided

At 0 days late, `<` and `<=` both give 0, so no test can tell them apart. Say so once, and later reports list it last, with your reason, until `late_fee` changes:

```bash
srcly mutate --judge m8e5bf13d54a harmless --why "0 days late costs 0 either way"
```

### 3. Write tests for the proven ones

The report's line has the input and the right answer, so each proven survivor is almost a test. Name the behavior, not the mutant, and check the value at the limit and next to it. One test often catches several. Here are two of the five that this file needed:

```python
def test_a_reader_with_five_books_cannot_renew():
    assert [can_renew(loans, False, 0) for loans in (4, 5)] == [True, False]


def test_nobody_pays_for_a_book_that_is_not_late():
    assert [late_fee(days, False) for days in (-1, 0, 1)] == [0, 0, 50]
```

Is the clean output itself wrong? Then you have found a bug. Fix the code before you write a test that keeps it.

### 4. Compare

```bash
srcly mutate --against r20270101-123400-a28c
```

```text
Against r20270101-123400-a28c (2027-01-01 12:34):
  Since then: test_loans.py changed.
  11 newly caught (11 had been proven by a probe)
  1 still survives
  0 no longer caught
  12 caught both times

1 survivor judged harmless or noise before:
  loans.py:3 off-by-one "<=" → "<" [m8e5bf13d54a] (judged harmless on 2027-01-01: 0 days late costs 0 either way)
```

For a file that is too big for one sitting, add [`--budget`](#a-whole-file-or-folder---in) and go on later with [`--resume`](#carry-on-with---resume). To learn whether the new tests are good or only fit the list, start with [`--hold-out 20`](#are-the-new-tests-good-or-do-they-fit-the-list---hold-out). The sections on [the table](#where-the-tests-are-weakest), [`--probe`](#does-a-survivor-change-anything---probe), [`--judge`](#remember-what-you-decided---judge) and [`--against`](#did-the-new-tests-help---against) have the rules.

## What to mutate

One function, several, the functions a diff changed, or [every function of a file or folder](#a-whole-file-or-folder---in):

```bash
cd app && srcly mutate --at src/lib/collections/query.ts:compareKeys -- pnpm vitest run
cd server && srcly mutate --at app/services/file_classes.py:classify -- uv run pytest -q
srcly mutate --at cli.ts:parseArgs --tests cli.test.ts -- node --experimental-strip-types --test
cd tools && srcly mutate --at src/slug.ts:slugify -- bun test
```

`--base main` tells srcly what the change is: srcly's own mutants run only on [the statements it touches](#only-the-change), and a kill by a test it touched is claimed ([kill strength](#kill-strength-low-signal-survivors-and-ranking)). `--at` takes `<file>:<symbol>` (or `file::symbol`), or `<file>@<line>` for the innermost named function around that line (on a line that opens a function, such as `export function f() {` or `"/api/run": (body) => run(body),`, that function). The file is relative to the current folder, else to the Git root, so the paths `srcly changes --json` and `git diff` print work as they are. [Mutants you write](#mutants-you-write) (`--patch`, `--replace`) run through the same checks, and `--replay <id>` runs one mutant again. `Outer.name` picks a method, and `name@line` picks one of several functions with the same name. The command after `--` runs in the copy's version of the current folder, with the test files appended.

When the command names the runner (not a package script) and the current folder holds no config for it, the command runs from the nearest folder between the current folder and the file that does: `vitest.config.*`, `vite.config.*` or `vitest.workspace.*` for Vitest; `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini` or `conftest.py` for pytest; `package.json` for `node --test`; `bunfig.toml` or `package.json` for `bun test`. So `srcly mutate --at packages/explorEDA/src/x.ts:f -- pnpm vitest run` from a monorepo root with no Vitest config runs from `packages/explorEDA`. The report's `Ran from` line and a note say so.

## A whole diff in one session

```bash
cd server && srcly mutate --changed --base origin/main --tests tests/test_adapter.py -- ../.venv/bin/python -m pytest -q
srcly mutate --at src/a.py:load --at src/b.py:save --tests tests/test_io.py -- uv run pytest -q
```

`--changed` mutates every code function the diff changed under the current folder, as `srcly changes --mode net` lists them: against `--base` (to `HEAD`, with the working tree's edits, which the copy holds), else this branch against its base. Only [the statements the change touches](#only-the-change) are mutated, and a kill by a test the change touched is claimed. With `--base`, the functions come from the same merge base as the changed lines, so one that only the base branch changed is not listed. Each changed chunk is found by its lines, not its name: the first line in it whose innermost named function starts in it (a decorator line holds none). Several `--at` run the same way. `--max-functions N` keeps the N functions with mutants that the diff added the most lines to, and lists the rest in `changed.skipped`. `--changed` takes no `--at`, `--patch`, `--replace` or `--replay`; `--list` prints every function's mutants and runs nothing.

The run is one session: one copy, one runner start, one baseline (for the warm pytest session, one coverage run over every file), then one control per function, all in one warm batch, then the mutants of every function whose control died, in one batch, so the session's children and the cold confirmations span functions. A function whose control does not die is N/A, with its control, as in a run of its own. A diff of one changed function is still a whole-diff run (the receipt has `functions` with one entry and no top-level `rows`). The command must run every file from one folder: run `--changed` from each package's folder, with that package's runner. With a pytest command, the warm session swaps the Python files; a TypeScript function in the same diff runs cold (its control decides whether the tests run it). The test list is `--tests`, else the test files that import any changed file (`srcly refs`'s first list); a whole-diff run does not follow callers.

With the same `--tests`, each function's verdicts equal those of a run of its own: each mutant runs with its own function's control and its own file's coverage, and a mutant keeps its ID. Without `--tests`, one function's test list is the union for every file, so a function can get more tests (and kills) than its own `srcly refs` list gives, and none from callers.

## A whole file or folder (`--in`)

```bash
cd server && srcly mutate --in app/services/cart.py --budget 1800 -- uv run pytest -q
srcly mutate --in src/lib --in src/api.ts -- pnpm vitest run
```

For code whose tests you don't trust yet. `--in <path>` mutates every named function of a file, or of each code file that Git lists under a folder, in one session, as [several `--at`](#a-whole-diff-in-one-session) do: one copy, one baseline, a control per function, the test files that import any of the files (or `--tests`). With the warm pytest session, each mutant, and each control, runs only the tests that ran its lines, so each function has its own tests. Another runner has no coverage map: each mutant runs every listed test file, so give it one file at a time.

- **Nothing is left out silently.** A function that no test notices is N/A with its control, as in any run. Files that are not code, and code files with no function, have a `Left out` line, and so does code that no mutant touches: branches outside any function, and functions with no name (a callback) that hold branches. The receipt lists each in `within.skipped`, with `file`, `symbol` (`@<line>`), `reason` (`not-code`, `language`, `no-function`, `module-level` or `no-name`) and `why`.
- **A budget is shared.** With `--budget`, every control runs first, then the next mutant always comes from the function that has had the least time so far, so neither the first function nor a slow one uses it all. Without one, the functions run in file order, and Ctrl+C leaves the first ones complete.
- **Look first.** `--in <path> --list` prints every mutant and runs nothing: srcly's own `comment_noise.py`, 279 lines, has over 200. [`--resume`](#carry-on-with---resume) goes on with a run that did not finish.
- A module-level constant that several functions read gets its mutants in each of them, with the same ID.

## Only the change

With a base (`--base`, or the one `--changed` finds for the branch), srcly plans and runs its own mutants only on statements the change touches. On 146 saved runs, 67% of the survivors were on other lines, and reviewers wrote a test for about 0.7% of those.

- A mutant is in scope when the change adds or edits one of its statement's own lines, or deletes one of them (an operand of a long condition, the last call of a chain, its `else`). A statement owns the lines that hold its own text, not those of a statement inside it: every line of a long condition counts for the `if`, and no line of its body does. So `a || b` runs when the change edits `c === d` two lines below it in the same condition. An `elif`, a one-line arrow in a table of handlers and a `{...}` in JSX count as statements. `delete-call` removes a whole call, so a change anywhere in that call, a callback's body too, puts it in scope.
- `--whole-function` runs every mutant of each function, as a run with no base does. The report's `Scope` line says which of these ran, and how many mutants were left out.
- Mutants you write (`--patch`, `--replace`) and `--replay` always run.
- A function whose changed lines hold no mutant is N/A, never a pass: `change-not-mutable` when no operator can change those lines, `no-changed-line` when the change only deletes whole statements in it (a deleted line has no mutant; `--whole-function` tests what is left).
- The lines come from `git diff` against the merge base, uncommitted edits included. When Git cannot give them, the run stops.

## The report

The report counts the killed mutants and groups the survivors by statement, leads first ([ranking](#kill-strength-low-signal-survivors-and-ranking)). It prints the first 15 statements in full, then one line for each other statement, so every statement with a survivor is named. A mutant you wrote, or replayed, has its own line when it is killed, with the tests that failed. Weak kills, timeouts and runs that are not a kill have one line per reason. `--format json` and `--receipt` hold every mutant.

## Where the tests are weakest

A run over several functions (`--in`, `--changed`, several `--at`) starts its list of survivors with a table, so you know which function to write tests for first:

```text
Where the tests are weakest:
  function          mutants run  survived  proven  no test runs the line
  cart.py:price              22         9       6                      0
  cart.py:shipping           14         8       1                      5
  and 6 functions with no survivor
Kinds of change that survived: swap-constant 7 (of 15 run), off-by-one 4 (of 6 run), drop-guard 2 (of 5 run).
```

The functions with the most [proven](#does-a-survivor-change-anything---probe) survivors come first, then those with the most survivors. Survivors [judged](#remember-what-you-decided---judge) harmless or noise have a column of their own and do not move a function up. After [`--no-confirm`](#leave-the-cold-runs-out---no-confirm), "no verdict yet" counts the mutants that no cold run has judged: they are not survivors, and a function that has one is not "with no survivor". "No test runs the line" is known only in the warm pytest session, and "not known" elsewhere. The kinds are the operators of [Mutants](#mutants): many off-by-one survivors say that no test tries the exact limits. A constant that two functions read counts once there.

These are counts, with no share and no score: a function with more code has more mutants. A function that is N/A is not in the table. Read its line above it, since "no test fails when it throws" is the weakest of all. The receipt has the whole table in `weakest` (`functions`, `without_survivor`, `kinds`).

## Does a survivor change anything? (`--probe`)

```bash
cd server && srcly mutate --in app/services/cart.py --probe 'uv run python probe.py' -- uv run pytest -q
srcly mutate --resume --probe 'uv run python probe.py' --probe-limit 50      # the newest run's results, now with a probe
```

A survivor says that no test noticed a change. It does not say that the change matters. `--probe` takes a command of yours that runs the code on many inputs and prints what comes out, in a fixed order:

```python
from shop import price

for total in (1, 99, 100, 101, 500):
    for member in (False, True):
        print(total, member, price(total, member))
```

srcly runs it on clean code and then once for each survivor, and compares standard output, byte for byte, and the exit code. The report lists the proven survivors first, each with the first line that differs:

```text
Probe (uv run python probe.py): of 9 survivors, 5 proven to change the output, 2 with the same output (still leads), 2 not reached by the probe. 35 runs in 1.4 s.
Self-check: the probe noticed 6 of 8 changes that the tests catch, each on a line it runs.
```

| Verdict | Rule |
| --- | --- |
| proven | The output or the exit code differs, twice the same way, and the clean probe still prints the clean output afterwards. The change does something: a test can catch it. |
| crashed | The probe died from a signal or an exception that nobody caught, twice. |
| same | The output and the exit code are the same. It is still a lead: the probe may not try the input that shows the change. srcly never says that a change is equivalent. When only standard error differs, the report says so. |
| not reached | The clean probe never runs the line, never enters the guard's body, or never loads the file, so the mutant did not run. Give the probe an input that gets there. |
| timeout | It ran past ten times the clean probe (5 seconds at least), and again when it ran alone. |
| unstable | Two runs with the change disagree, or the clean probe no longer printed the clean output after it. It proves nothing. |
| not probed | `--probe-limit`, `--probe-only`, the time budget or an interrupt left it out. The report says which. |

- **The probe proves itself first.** Before any test runs, the clean probe runs twice. srcly stops when it fails, prints nothing, or prints two different things (a time, a random value, the order of a set). Each copy of the checkout also runs it clean before its first survivor, after every ten, and after its last. When that output changes, every verdict since the last good clean run is taken back.
- **It is tried on changes that the tests catch.** srcly runs the probe on up to eight mutants that the tests kill, each on a line the probe runs and, on pytest, caught by a test's own assertion. They come from the survivors' functions first, and their IDs decide the rest, so the choice is stable. "The probe noticed 5 of 8" says how far to trust the same output. When it notices none, the report warns that the probe cannot tell good code from bad. When there is no such mutant, it says that the self-check was not done. The receipt has them in `probe.self_check`.
- **The command** starts as your tests do: `uv run python probe.py` beside `uv run pytest`. It runs with no shell, from the copy's version of the current folder, in a fresh process each time, several at once (`--jobs`). Put pipes and redirects in a script. The probe imports the changed code from the copy. A script that Git ignores is not in the copy, so srcly copies the files that the command names there, and the report says so. A file that the script itself opens is not copied when Git ignores it. A script outside the repository runs from where it is.
- **It runs for real.** srcly changes the code under your probe, so give it no side effect outside the checkout: no database, no network write, no e-mail.
- **Which survivors.** `--probe-limit N` probes the N most useful ones: leads before low-signal ones, and one survivor of each statement before the second of any. `--probe-only <id> ...` names them. Survivors that the probe never reaches do not count for the limit.
- **After [`--no-confirm`](#leave-the-cold-runs-out---no-confirm)** srcly probes the unconfirmed mutants too. One that is proven changes the output, but it stays under "Passed in memory, not confirmed": a full run of the tests may still catch it.
- **Which lines the probe runs.** For Python, srcly notes the lines that the clean probe runs, in child Python processes too. When the probe starts another program, those lines are not certain, so srcly calls none unreached. Then, and for other languages, a throw at the function's first line decides: when the probe prints the same with it, the function's survivors are "not reached". A mutant you wrote always runs.
- **Its results** are on each survivor's row in the receipt (`probe`: `verdict`, `why`, `diff`, `stderr`, `secs`), with the run's own `probe` (`command`, `counts`, `reach`, `copied`, `runs`, `secs`, `notes`), and in `probes.jsonl` in the run's record. A resumed run never reuses them, because a probe can read anything. `--resume` with a new probe script keeps every recorded test result.

How it can still mislead: a proven difference can be trivial (a word in a message, the last digit of a float), so read the line that the report shows. A probe that prints too little proves nothing about what it does not print.

## Remember what you decided (`--judge`)

```bash
srcly mutate --judge m7b53b2305f5 harmless --why "a full basket never costs that"
srcly mutate --judge m18bb7b3e56b matters --why "members would pay the wrong price"
srcly mutate --judge m7b53b2305f5 forget                              # take it back
srcly mutate --share                                                  # keep them in the repository from now on
```

Somebody reads a survivor and decides. `--judge` keeps the decision, so the next reader of a report doesn't start over. It takes an ID from a report or from `--list`, one of three verdicts and a reason, and runs nothing. Repeat `--judge` to give several survivors the same reason.

| Verdict | Use it when | In later reports |
| --- | --- | --- |
| matters | A test should catch this. | First, with the reason. |
| harmless | The change can't do damage, or does nothing. | At the end, in a list of their own. |
| noise | Nobody would write a test for it (a log line, a label). | At the end, in the same list. |

- **It hides nothing.** A judged survivor is still a survivor: it is counted and listed. A survivor that you judged harmless and that a [probe](#does-a-survivor-change-anything---probe) proves shows both, because one of the two needs another look.
- **It belongs to the code.** srcly stores a hash of the function's text with each judgment. The judgment follows the function when it moves in its file. When any character of the function changes, its judgments are dropped, and the report says how many and where. Undo the edit and they hold again. For a change outside a function (a module constant), the text is that one statement.
- **Where they are.** In your cache (`$SRCLY_CACHE_DIR/judgments/`, else `~/.cache/srcly/judgments/`), one file per repository, so all of its worktrees share them. `--share` makes `.srcly/judgments.jsonl` in the repository, with the judgments of your cache in it, and from then on `--judge` writes there. Commit that file to share it. The reasons in it are then as public as the repository.
- **The newest one counts.** Each judgment is one line, added at the end. A merge that keeps both sides is right, and a line that isn't a judgment (a conflict marker) is skipped.
- **In the receipt**, a survivor's row has `judgment` (`verdict`, `why`, `when`), the run has `judgments` (`shown`, and `dropped` by function), and each row has `code` (`text`, the hash, and `at`, the byte offset in that text).

## Did the new tests help? (`--against`)

```bash
srcly mutate --in src/cart.py -- uv run pytest -q      # the report ends with this run's ID, such as r20270101-101500-3f2a
# write tests
srcly mutate --against r20270101-101500-3f2a
```

`--against <run>` runs the mutants of an earlier run again, with the tests as they are now, and puts the two side by side:

```text
Against r20270101-101500-3f2a (2027-01-01 10:15):
  Since then: test_cart.py changed.
  9 newly caught (4 had been proven by a probe; 1 weakly: no test checked the result)
  5 still survive (1 had been proven by a probe)
  1 no longer caught:
    cart.py:41 swap-eq "==" → "!=" [m3f2a9c01b7d]
  62 caught both times
  8 not comparable: 8, the code changed since (cart.py:shipping)
  Held out then, and not listed here either: 20 ran, 14 caught, 6 survived. When the listed ones are caught now and these are not, the new tests fit the list.
```

These are counts, with no score. The rest of the report is this run's own, so the survivors that are left are listed as always.

- **It is a run of its own**, with the earlier one's functions, command and options, so that record stays as it was and the next round can compare with either. Without an ID it takes this checkout's newest run. Give only `--tests`, `--budget`, `--jobs`, `--timeout`, `--no-confirm`, `--probe`, `--format` or `--receipt` with it. An ID from another worktree of the repository works: the mutants then run in the worktree you are in.
- **New test files.** srcly finds them as in any run. When the earlier run named its tests with `--tests`, name the new file too.
- **"Since then"** names every file, package or setting that the tests can read and that differs, as [`--resume`](#carry-on-with---resume) does. When something besides a test is in that line, the tests may not be the reason for a difference. When the tests read something that srcly has no hash of (a program they start, a connection, a file somewhere else), a second line says so.
- **Pairs.** A mutant is paired by the change it makes and the text of its function, so a function that moved in its file still compares. "Not comparable" has the reason: the function's code changed, it is gone, renamed or N/A now, or one of the two runs had no clear result (it did not run, gave no result because tests skipped, say, or crashed for a reason srcly could not pin on the change). None of these counts as better or worse. A mutant that the earlier run did not get to has a line of its own.
- **No verdict.** With [`--no-confirm`](#leave-the-cold-runs-out---no-confirm), a mutant that only passed in memory is not one that the tests missed, so it is never newly caught, still surviving or no longer caught. Those of this run have a line with the command that finishes them and compares again (`--resume`). Those of the earlier run have a line that says how many are caught now. So confirm a run before you write tests: a cold run that `--confirm` made after any change that the tests could read speaks for the new tests, and `--against` does not take it as a "before".
- **Caught** is killed, timed out, or crashed because of the change. The line says how many of the newly caught had no failing test, and how many are [weak kills](#kill-strength-low-signal-survivors-and-ranking).
- **Held-out mutants** run too. They have no "before" and stay unnamed, in the report, the receipt and the record, so the next round can use them again.
- **In the receipt**, `against` has these counts, `lost` (the mutants no longer caught), `inputs`, `inputs_unknown` and `held_out`; each paired row has `before`, its earlier outcome.

## Which of my edits does no test notice? (`--undo`)

```bash
cd server && srcly mutate --undo -- uv run pytest -q                  # the uncommitted change
cd app && srcly mutate --undo --base main -- pnpm vitest run          # the branch, uncommitted edits included
srcly mutate --undo HEAD -- pnpm vitest run                           # one commit
```

`--undo` puts each edit of a change back to its old text, one at a time, in the scratch copy, and runs the tests. Tests fail: the edit is protected. Tests pass: no test that ran needs the edit, so add a test or delete it. `--undo <commit>` needs the files to be as that commit left them. Like `--changed`, it looks at code files under the current folder, and only at the language the runner runs. A deleted file is not looked at.

An edit is one `git diff -U0` hunk, cut so that each function, class, constant or import that the change adds whole is an edit of its own. The steps:

1. **Skip what no test could notice.** An edit is skipped when the file has the same run-time tokens without it: comments, docstrings, types, formatting, a log call, a sentence for a person, a `className`, or a `..._VERSION` number. A test can still check a style, a message or a version: srcly does not try those. A type on a class field or a decorated Python function counts, because frameworks read it. An edit that only removed code nothing names now, or that is one half of a move, is skipped too.
2. **Group.** Undoing an edit that adds a module-level or local name (a function, an import, a parameter) also undoes the edits that use the name: in the same file, or in a file that imports it. Undoing an edit whose old text uses a name the change removed also undoes the removal. In Python, undoing a changed parameter list (or a class's `__init__`, or the typed fields of a dataclass or model) also undoes the calls that changed with it, and undoing such a call also undoes the list when the old call does not fit the new one: one half alone is a `TypeError`, which a web route turns into a 500, and a test then seems to need the edit. When the file does not parse, the nearest edits join. The link goes one way: a new helper goes with its call, and the call is tried alone first. When a test needs the call, the helper is protected too, without a run of its own. When a run fails only because a name is gone (`NameError`, `ImportError`, `is not a function`), the edits that share that name join and the tests run again. When nothing is left to join, the edit "could not be undone alone": it is counted, never called protected or missed. This also holds when the test itself imports the name, and when the old text imports a file that the change renamed or deleted, which `--undo` does not put back.
3. **Baseline.** The test files the change touched (or `--tests`; or, with neither, the first related files) run on the change as it is. A test that already fails or skips can prove nothing: failures are compared by name, and the report counts both. When the runner's count of failures and the names differ, srcly stops with no verdict.
4. **Control.** The whole change is undone, and the tests must fail. When they pass, the next related files are tried. When none fails, the report is one N/A line: these tests do not cover this change.
5. **Each group, then the wider tests.** A survivor also runs the other related test files, eight at a time, each step with its own baseline. They import a changed file, or a file that imports it, up to three levels. Files that name the function, class or constant that a survivor changes run first; the rest start with the direct importers. This goes on for `--budget` seconds (default 300, 0 for none). A step slower than 20 seconds is cut into its files, which run last. The report names what ran and counts the files that did not. A run of a wider test gets the time that is left of the budget and no more. When the budget ends it, the edit stays "not needed by these tests" (never "timed out": the edit did not cause it), and its test files count as not run. The first tests run outside the budget.
6. **All survivors at once.** Two edits can protect the same behavior, so each alone looks unneeded. When the tests fail with all of them undone, the report says so.
7. **Report by place.** Survivors that one missing test most likely explains are listed together: they share an edit, one names what another adds, or no edit of their file is noticed. The report shows the first two edits of a place and lists the rest by line. Each edit was still tried on its own or with its group.

The report says only what ran: "these tests pass without this edit". A survivor can still be right to keep (a speed-up, a guard for a case that cannot be tested here). Each survivor has an ID: `srcly mutate --replay <id> --tests <new test>` checks that a new test needs the edit. A package of the same repository that the tests load by name (a `node_modules` link, an editable install in the checkout's venv) is the copy's own, so an edit in it is undone for them too. When its entry is a build, srcly does not build it again, and each survivor in it is marked "not certain" (`built` and `why` in the receipt, `not_certain` on the survivor): a test of another package may need it. srcly reads the entries that a test can load (`main`, `module`, `exports`; not `types`, `bin` or `files`), and the `*` of an export stands for any path, as in Node. A package that the built one lists as a dependency is marked too, because the build can hold a copy of it. When every test passes with the whole change undone and such a package is in the change, the N/A line says that srcly cannot tell whether the tests cover it, and names the build. A failure counts only from a test that ran with the whole group undone. When a group holds an edit in a built package and an edit in another package, a test outside the built package saw the second edit undone and the first one not (a rename across both then fails for no reason of its own): the group is `unclear`, never protected. A test of the built package itself loads the source, so its failure counts. When the only test that fails with the whole change undone saw a part of it, the run goes on only for the edits that a test sees whole (`control.status` is then `unclear`); when no test needs one of those, the N/A line says that srcly cannot tell, and names the build. Every run is cold (the warm sessions swap one function's code, and an edit can be anywhere), so an edit costs one run of the tests.

## srcly picks the tests

srcly owns the test list: the files `--tests` names, or else the first of these lists whose control mutant dies (see [The run](#the-run)):

1. the test files that import or mock the file (the list `srcly refs` gives);
2. the test files that import a file of the function's callers (the references `srcly refs` lists), one hop up;
3. the same for the callers' callers, two hops up.

To find them, srcly reads the imports of every file in the repository that is in the language of the files you mutate, Python or TypeScript and JavaScript. It keeps them until a file changes, so the first run after an edit starts a little later than the next one.

A module can also call the function while it loads, as in `DEFAULT = label(0)`. A control that throws there keeps pytest from collecting any test, so srcly runs it once more and lets it throw only while a test runs. When a test then fails, the function is checked like any other. Its mutants run cold, because the warm session loaded the module with the old code, and the notes say how many. A mutant that breaks the loading itself is "not a kill": no test ran. When no test fails, only the loading calls the function, and it stays N/A.

A list whose control survives never calls the function, so its tests can kill no mutant: the next list holds only its own new tests. The report names each list it tried (`Tried ...`), the list it chose (`Tests (N, from callers (2 hops))`) and the callers at that hop. The callers come from the symbol index of the run folder (about 11–16 s on explorEDA, built only when list 1 is empty or fails). Tests outside the run folder need their own package's runner: srcly leaves them out and names them in a note. The `Tests` line names the files that really ran a test in the baseline: runner config (a Vitest `include`, pytest `addopts = -k ...`) or a skip (`pytest.mark.skip`, `describe.skip`) can leave a listed file with no test that ran, and Vitest's path filter can run an unlisted one; a note names each (#718). srcly reads them from Vitest's report and from a small pytest plugin (`-p srcly_ran`, loaded from `PYTHONPATH`; not checked when an `env PYTHONPATH=` word or `python -I` hides it, or for `node --test`). On explorEDA, `logDomain` and `countNonpositive` get their tests two hops up and `splitColon` one hop up, with no `--tests`.

The command after `--` names the runner and its options only.

srcly runs four runners, because it must read the command to know which tests run:

| Runner | Forms srcly reads |
| --- | --- |
| Vitest | `vitest`, `vitest run` |
| pytest | `pytest`, `python -m pytest` (Python's own `-W`, `-X`, `-B`, `-b`, `-u`, `-q` and `-s` may come first and hold in every run; not `-O`, which removes the asserts, nor `-X pycache_prefix`, whose cached bytecode could stand in for a mutant) |
| node:test | `node --test` (node's own flags may come first, such as `--experimental-strip-types`) |
| Bun | `bun test` (Bun's own flags may come first, such as `--smol`; not `--cwd`, which would run the tests in another folder) |

The runner can come after `env A=b`, `corepack`, `pnpm` or `pnpm exec`, `npm exec --`, `npx`, `bunx` or `uv run` (not `uv run --directory`: the tests would run in another folder from the one srcly's paths start in). A package script runs as its own command: `pnpm test`, `pnpm run <name>`, `npm test` or `npm run <name>` (also after `corepack`) whose script is one plain command (no `&&`, `|`, `;` or `$`) runs as `pnpm exec <script>` or `npm exec -- <script>`, with leading `A=b` words as `env A=b`. `bun run <name>` runs as `bunx <script>`, or as the script itself when it starts with `bun` or `bunx`. `bun test` is Bun's test runner, never the package's `test` script. The report's `Ran as` line shows it.

srcly stops before it runs anything when it cannot read the command ("srcly runs Vitest, pytest, node --test or bun test"), or when the command picks tests itself ("the command picks tests itself ... Name the tests with --tests"). These words pick tests:

- a path, glob or name filter after the runner (`vitest run src/zz/a`, `pytest tests/x.py::t`, a script's `node --test '*.test.*'`), and a Vitest mode other than `run` (`vitest related`);
- `--` after the runner (`pnpm test -- <file>`, which runs `vitest run -- <file>`);
- `-t`, `--testNamePattern`, `--exclude`, `--dir`, `--project`, `--shard`, `--changed` (Vitest); `-k`, `-m`, `--deselect`, `--ignore`, `--lf`, `--sw` (pytest); `--test-name-pattern`, `--test-skip-pattern`, `--test-only`, `--test-shard` (node:test); `-t`, `--test-name-pattern`, `--only`, `--todo`, `--path-ignore-patterns` (Bun).

Another runner (Playwright, `go test`, a shell script) needs support in srcly first: a reader for its words in `server/app/services/mutate/runners.py` (`runner_of`, `PICK_FLAGS`).

A flag's value that srcly does not know as one (`--maxWorkers 2`) reads as a path: write it as `--maxWorkers=2`.

Why one place: when the command and srcly each picked tests, the run used both lists. With `vitest run src/zz/a`, srcly added `b.test.ts` from its own list, and that file killed a mutant that the filter's tests let survive. The report then said "killed" for a test the user had left out. A command srcly cannot read can pick tests in the same way: an `npm test` script that ends in `'*.test.*'` ran every test file, not the one `--tests` named.

## R15's exception

R15 ([recommendations](research/metrics-2026-10-15/originals/recommendations.md), [reconciliation](research/metrics-2026-10-15/reconciliation.md)) says "do not launch mutation suites from srcly". On 2026-12-06 Byron allowed one exception, with these limits:

- A person or an agent starts it, on one symbol, on the functions one diff changed (widened from one symbol on 2026-12-10), on every function of the files or folders they name (`--in`, widened on 2027-01-01), or on the edits of one change (`--undo`). No scan, `report`, `findings`, `explain` or ranking runs it or reads its results.
- The person or agent names the files of `--in`. srcly never picks them and never starts such a run by itself.
- Survivors are leads. The output gives no mutation score and no survivor rate, for a file or a folder either: it prints counts, with what did not run and what it left out. A survivor can be equivalent: no input that callers can give tells it apart.
- The command after `--` is the user's. srcly does not choose, install or configure a test runner.

The rest of R15 stays: srcly accepts no imported mutation report, and nothing else in srcly runs tests.

## Mutants

Two kinds of operator, each run one mutant at a time. Branch operators come from the complexity markers that the analyzers already record (the decision points behind `explain`'s branch line). Statement operators come from the function's syntax tree. Both follow the rule srcly uses for CCN: only the function's own code counts, not a nested function's.

| Operator | Where | Mutant |
| --- | --- | --- |
| control | the function body | a throw before the first statement |
| regex | the pattern of `re.compile` and its kin, `new RegExp`, or a `/regex/` | drop a leading `^` or trailing `$`, drop one item of a class, a class to `[\w\W]`, an unnegated class, `+` ↔ `*`, drop a `?` |
| drop-guard | an `if` with no `else` whose body ends in `return`, `throw`, `continue` or `break` | the condition becomes `false` |
| return-value | `return x` | `None` or `undefined`; `True` ↔ `False` |
| drop-kwarg | a Python keyword argument | removed |
| string-literal | a string | `"abc"` → `""`, `""` → `"srcly"` |
| empty-except | an `except` or `catch` body | `pass` or `{}` |
| delete-call | a call statement (`f(x)`, `await f(x)`) | `pass` or `;` |
| swap-constant | an integer or boolean | 0 → 1, 1 → 0, n → n + 1, `True` ↔ `False` |
| off-by-one | `<`, `<=`, `>`, `>=` in a condition | `<` ↔ `<=`, `>` ↔ `>=` |
| swap-logic | `&&`, `\|\|`, `and`, `or` | swapped |
| swap-eq | `==`, `!=`, `===`, `!==`; Python `is`, `in` | `==` ↔ `!=`, `===` ↔ `!==`, `is` ↔ `is not`, `in` ↔ `not in` |
| swap-quantifier | Python `any(`, `all(`; `.some(`, `.every(` | swapped |
| negate | `if`, `while`, `?:` | the condition becomes `!(c)` or `not (c)` |
| drop-await | `await x` | `x` (Python: not a whole statement, which delete-call covers) |
| table-part | a third of a module-level table (Python) | its entries go; or, in a dict or a list that the function indexes, each value becomes the next one |
| swap-entry | two neighbors of a table in the function (Python) | exchanged: the values of two keys, or two items of a list that the function indexes |
| swap-chars | two neighbors in a string that is indexed, `"kMG"[i]` (Python) | exchanged |
| drop-clause | `a and b`, `a or b`, `0 <= x < 10` (Python) | `a`, `b`; `0 <= x`, `x < 10`: three at most for one chain |
| drop-raise | `raise X`, `raise` (Python) | `return`: the caller gets None in place of the error |
| drop-operand | `a + b` and the other arithmetic operators, `\|` and `&` (Python) | `a`; not for `x + 1`, which swap-constant covers |
| none-arg | the last argument a function of the project needs, and `str(x)` (Python) | `None` |

swap-constant, string-literal and regex also change a module-level constant the function reads by name, such as `_BARE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")` read by `_login_name`. A name counts when the function reads it free: not a parameter, not assigned in the function, not an attribute (`x.LIMIT`), and not only inside a log call or a raise. Its mutants run with that function's control and tests, and show the constant's line.

The three table operators are for data that looks tested because every mutant on its line is caught: blanking a whole table breaks the first test that reads it, and one wrong entry breaks only the test for that entry. A table is a dict, list, tuple or set with three entries or more. table-part breaks a module-level table that the function reads by name a third at a time, so a survivor names several entries that no test checks. In a table of the function itself, where string-literal and swap-constant change each entry, swap-entry exchanges two entries at its end and two in its middle. Nothing is exchanged where the order means nothing: a set, or a list that the function only loops over or tests with `in`. A mutant of a module-level table runs cold, as every change to module-level code does.

drop-clause asks whether each clause of a condition matters by itself. It leaves a clause that only keeps the next one from failing, such as `x is not None` in `x is not None and x.price > 3` or `n != 0` before a division by `n`, and a fallback to an empty value, such as `or []`.

drop-raise asks whether a test expects the error. It leaves `raise NotImplementedError`.

drop-operand asks whether a test would notice that one side of a sum, a path or a set operation is missing. It keeps the left side only.

none-arg asks whether a test looks at what a call was given. srcly reads the called function in the same file or in the file it is imported from, and leaves an argument that the function never reads.

srcly writes no mutant whose only effect is on what a person or a log reads, because such a survivor is noise (Google's "arid" nodes, the replay benchmark's largest noise class):

- nothing in a log or telemetry call: `print`, a call on a receiver named `log`, `logger`, `logging`, `logfire`, `console`, `span`, `tracer`, `telemetry`, `statsd`, `warnings`, `stderr` or `stdout`; a telemetry method (`incr`, `gauge`, `timing`, `observe`, `set_attribute`, ...) on `metrics`, `stats` or `trace`; a log method (`info`, `warning`, ...) on a receiver with the word `log` in its name; or a function named with `log`, `telemetry` or `metric` and a verb such as `emit`, `record` or `event` (`emit_runtime_log`, not `log_in` or `math.log`). No assignment to a log or span field either (`span.outcome = ...`);
- nothing inside a `raise`, `throw` or `assert`, or in an exception's constructor (`ValueError("...")`, `new Error("...")`);
- no string that is a sentence for a person: three or more words with a leading capital or punctuation, and no SQL;
- no docstring, type, JSX, decorator, f-string or template string;
- no swap-constant or drop-kwarg on a duration: a name with the word `timeout`, `sleep`, `delay`, `interval`, `ttl`, `wait`, `backoff`, `seconds` or `ms`, or an argument to such a call.

Nor does srcly write a mutant another operator already makes: no swap-eq on a comparison that is a whole condition (negate), no swap-constant `n` → `n + 1` after `<` or `>=` in a condition (off-by-one), no empty-except on a body that is one call (delete-call) or that only passes or logs, no drop-await in Python on a whole statement (delete-call). A TypeScript `await (f)()` keeps its `await`, since without it the line can join the one above. A regex mutant must compile when the original does, and a pattern in a plain string with a backslash gets none: its text is not the pattern. `for`, `case`, `with`, `match` and `??` get no mutant; an `except` or `catch` without one is counted with them in the report's "no mutant for" list.

Run the control first, then the operators in table order. `--limit N` selects the first N operators.

## Mutants you write

```bash
cd server && srcly mutate --patch first.diff --patch second.diff --tests tests/test_adapter.py -- ../.venv/bin/python -m pytest -q
srcly mutate --replace 'src/query.ts:a >= b && flag::a >= b' -- pnpm vitest run
srcly mutate --at src/query.ts:compareKeys --replace 'src/query.ts:return 0;::return 1;' -- pnpm vitest run
```

A reviewer (break-it, the review gate's skill) writes the mutants a branch operator cannot: drop a call, pass another argument, restate a value. srcly runs them with the same copy, baseline, control, timeout and checkout checks as its own, so no hand harness has to.

- `--patch <diff>` is one mutant: a unified diff of one file (`git diff` or `diff -u` output; paths relative to the current folder or the Git root, `a/` and `b/` allowed). Each hunk's old side (context and `-` lines) must occur once in the file; when it occurs more than once, the hunk's `@@ -<line>` picks the one that starts on that line, and srcly stops when none does.
- `--replace <file>:<old>::<new>` is one mutant: `old` must occur exactly once. The file ends at the first `:`, and `old` at the next `::` that no third `:` follows, so `if x:::if y:` replaces `if x:` with `if y:`. Text that holds `::` itself (a slice, a C++ name) needs `--patch`.
- Repeat either flag for more mutants. When some of them cannot be made (the text is not in the file, or is there more than once), srcly stops before anything runs and lists each of them with its reason. Every mutant in one run changes one file; with `--at`, that file is `--at`'s, and the run has both srcly's mutants and yours.
- The control is a throw at the first statement of the named function around each mutant (an anonymous callback gives way to the named function around it). srcly places a mutant by its smallest change, read in the mutated file: a line added at the end of a body is in that function, a line added above `def` is not, and a change to the `def` line itself is. The first one picks the test list, as `--at`'s does. Each other function gets its own control with that list: when its control survives, no test fails when that function throws, and its mutants are not a kill, without a run. A control that times out leaves that unknown, and srcly says so. A mutant outside any function has no control, and the report says so.
- A mutant that does not compile (Python) or parse (TypeScript, JavaScript) is not a kill, and does not run: it can only fail every test.

### See what each edit changes

Give a [probe](#does-a-survivor-change-anything---probe) with the edits, and the report shows what each one does to a real call, before and after, whether a test catches it or not. One `python -c` is enough:

```bash
srcly mutate \
  --replace 'loans.py:days * 50::days * 60' \
  --replace 'loans.py:loans < 5::loans < 9' \
  --replace 'loans.py:days <= 3::days <= 2' \
  --replace 'loans.py:days <= 0::days < -1' \
  --probe "uv run python -c 'from loans import *; print(late_fee(3, True), late_fee(10, False)); print(can_renew(5, False, 0))'" \
  -- uv run pytest -q
```

```text
Killed (the tests that failed):
loans.py:7 killed … "days * 50" → "days * 60" [me01e7217bda]: test_loans.py::test_late_fee; output line 1: "0 500" → "0 600"
loans.py:14 killed … "loans < 5" → "loans < 9" [m8b29a3eccf2]: test_loans.py::test_a_reader_with_five_books_cannot_renew; output line 2: "False" → "True"
loans.py:5 killed … "days <= 3" → "days <= 2" [m4204b35d6b8]: test_loans.py::test_a_member_has_three_free_days; output line 1: "0 500" → "150 500"
loans.py:3 killed … "days <= 0" → "days < -1" [mb856cf8348a]: test_loans.py::test_nobody_pays_for_a_book_that_is_not_late; the probe prints the same
```

An edit that survives has the same before and after in the list of survivors. The line shown is the first that differs, so print one case on each line.

In the receipt, each edit's row has `probe`, and the run's `probe.edits` counts the verdicts of the ones that are no survivors. An edit that hangs, crashes or makes tests skip has its before and after too. `--probe-limit` takes the survivors first.

## Mutant IDs and --replay

Every mutant has an ID, `m` and 11 hex digits: a hash of the file, the operator, the line, the column and the text it changes for srcly's own; for yours, the smallest change each edit makes (line, column, old text, new text). The same mutant gets the same ID on any machine, and a `--patch` and a `--replace` that make the same change share one. An ID holds a line, so it lasts while the file above the mutant does not change.

Each run records each mutant it planned, however the run ends (an N/A or stopped run too), under `$SRCLY_CACHE_DIR/mutants/<id>/` (default `~/.cache/srcly/mutants/`), one record per checkout: the folder it ran from, the file and its hash, the edits with their context and line, the command and the tests. `--list` records a mutant too, when no run has: it never replaces a run's record, and `--replay` of a mutant that was only listed needs the test command after `--` unless the listing had it. `srcly mutate --replay <id>` runs that one mutant again, with its function's control, from that folder, with the recorded command and tests unless the call gives others (`srcly mutate --replay m3f2a9c01b7d --tests tests/test_new.py`, to check that a new test kills it). `--tests` and `--receipt` paths are relative to the folder you call from. When the mutant ran in several checkouts (worktrees of one repo), replay picks the one you call from inside, and stops when you are in none of them.

When the file changed since the run:

- srcly's own mutant is found again by its operator and text when they occur once in the function; else srcly stops.
- your mutant is found again by its context. When its old text occurs more than once (the hunk's line picked one), srcly stops: the line may now hold the other one.
- a mutant found at another line gets a new ID; the receipt keeps `replay` (the old ID) and adds `replayed_as` (the new one), and a note says so.

## The receipt

`--list --format json` prints the mutants without running them, in `planned` (per function when several are listed), each with the `id` that `--replay` takes and the `span` of the text it changes, so two `<` on one line can be told apart.

`--format json` prints the receipt, and `--receipt <file>` writes it as well as the report, before the report is formatted and through a temporary file, so a report that fails (or a run that is killed while printing) leaves a whole receipt; the failure message names its path, and a run with no `--receipt` saves one in the system temp folder. Every run writes it, however it ends: `end` names the `reason` (`finished`, `na`, `budget` or `disk` when the time or the disk space [ran out](#a-run-that-ends-early), `planned` for `--list`, `stopped` with the message as `why`, `interrupted` for Ctrl+C or SIGTERM, `error` with the exception as `why`) and the `state` the run last worked in (`plan`, `copy`, `baseline` or `mutate`). It holds `schema` (2: a new field keeps it, a changed or removed one, or a new outcome, raises it), the srcly version, `srcly_commit` and `srcly_dirty` (the commit the running srcly was built from and whether its checkout had uncommitted changes; the commit comes from the checkout srcly runs from or a Git install's record, and is `null` for an index wheel; the text report prints it on its second line), the checkout (`top`, `head`, `dirty`), when the run started and how long it took, the command and how it ran (`ran_as`, `run_from`), the tests and where they came from, every test list tried, the runner, the copy, start and baseline times, the timeout, the control (`control`) and the other functions' controls (`controls`), the `scope` (`mutants`: `changed lines` or `function`; with a base, `left_out`, the mutants on other lines, and per function `changed_lines` and `without_mutant`, the changed lines in it and those no mutant sits on; with none, `why`), and per mutant: `id`, `kind`, `source` (`srcly`, `patch` or `replace`), `name`, `function`, `line`, `statement` (its statement's first line), `on_change` (with a base: whether the change touches its statement), `span` (where the changed text is: `start` and `end`, byte offsets in the file, end exclusive; `line`, `col`, `end_line` and `end_col` as an editor counts them, from 1 and in characters), `old`, `new`, `outcome`, `why`, `secs` and `failed`, the tests that failed, in each runner's own words (pytest node ids, Vitest `<file> > <test>`, node --test names). A warm pytest kill stops at its first failure, so its `failed` names one test. The warm pytest session adds `jobs`, `selection` (`covering tests` or `every test`), `cold_baseline_s`, `cold_timeout_s`, `mutants_s` (the warm children's wall time), `checks_s` (the kill checks') and `confirm_s` (the cold runs' wall time), `left_out` (also on cold pytest runs: the tests that fail with nothing changed, each with `test`, `why` and `runs`), and per mutant: `runner` (`warm` or `cold`: whose verdict `outcome` is), `tests_run` (how many tests the warm child ran), `coverage` (`none` when no test ran its lines), `warm` (the warm verdict a cold run replaced: `survived`, `timeout`, `crashed`, or `killed` when its check did not back the kill), `cold` (the cold run's `outcome`, `why` and `secs`) and `went_cold` (why the session did not run it) and, when its warm child crashed, `warm_crash`. A kill srcly checked has `alone`, and `passed_over` names the failing tests that did not hold up (see [A kill holds up alone](#a-kill-holds-up-alone)). A mutant with the outcome `crashed` has `crash`: `signal` (or null), `exit`, `test`, `output` and `cause` (see [Crashes](#crashes)). A mutant you wrote also has `edits`, each edit's smallest change (`line`, `col` in bytes from 0, `old`, `new`): a mutant of several hunks shows only its first in `line`, `old` and `new`. The warm Vitest worker adds `jobs`, `selection`, `cold_baseline_s`, `cold_timeout_s`, `checks_s` (the unmutated run that backs its kills) and `confirm_s`, and per mutant `runner`, `warm`, `cold` and `went_cold`, as the pytest session's.

A run of several functions (`--changed`, `--in`, or several `--at`) keeps the session in the run's receipt (`checkout`, `command`, `tests`, `runner`, `baseline`, the timeouts, `notes`, and the times `copy_s`, `startup_s`, `baseline_s`, `mutants_s`, `checks_s`, `confirm_s`, once), `counts` summed over the functions, `within` for `--in` (`paths`, `files`, `functions` and `skipped`), `changed` for `--changed` (`base`, `base_sha`, `head_sha`, `includes_worktree`, `functions`, and `skipped`, each with `file`, `symbol`, `reason` (`deleted`, `not-code` for a test, `language`, `no-file`, `no-named-function`, `same-function` or `max-functions`), `why`, and the `id`, `startLine` and `endLine` that `srcly changes` gives the function), and `functions`: one receipt per function in the one-function shape (`file`, `symbol`, `lines`, `decision_points`, `mutants`, `control`, `rows`, `counts`, `na`, and the session's `command`, `tests`, `runner`, `baseline`, timeouts and `jobs`; not its times), with `changed` (the chunk's `id`, lines and counts) for `--changed`, so its rows join `srcly changes --json` on `id`. A function with no result has `na_reason` (`no-mutation-sites`, `change-not-mutable`, `no-changed-line`, `control-survived`, `control-timeout`, `control-crashed`, `control-not-run` or `control-not-a-kill`), and `na_reasons` counts them for the run. It has no top-level `rows`.

[Kill strength and ranking](#kill-strength-low-signal-survivors-and-ranking) add, per mutant: `evidence` (on a pytest kill: each failure's `test`, `when`, `kind`, `exc`, `where`, `msg` and `touched`, plus `probe` on one an evidence run found, `after_failure` on one that came after another failure in a cold run, and `seen`, the kind it had, when srcly set `uncovered`), `strength` (`strong` or `weak`, on a kill with evidence), `evidence_left` (on a weak kill: the covering tests after the last one srcly looked at, when its search stopped first), `claimed` (with `--base`, on a kill with evidence), `tags` and `tag_why` (on a low-signal mutant, also in `planned`), and on a survivor `rank` (1 is first), `rank_reasons`, `lead` (`false` when tagged) and `finished` (`false` when tests are left out of every run). The run adds `leads` (survivors with no tag), `weak_kills`, `tag_counts` (per tag: `killed`, `survived`, `other`, and `no_verdict` with `--no-confirm`), `evidence_s` (the evidence runs' wall time), `stop` (how far a warm kill ran), and with `--base`: `base`, `merge_base`, `changed_lines` (the file's changed lines as `[first, last]` ranges) and `touched_tests` (the test node ids the change touched).

## The run

1. srcly copies the Git checkout (tracked and untracked files, not ignored ones) to a temporary folder. Each `node_modules` in the copy is a folder of its own with a link to each package of the checkout's (and to `.bin`, `.pnpm` and `.modules.yaml`); a workspace package links to the checkout's folder, whose ignored build (`dist`) the copy does not hold, and tool caches (`.vite`, `.vite-temp`, `.cache`) are the copy's own, so Vite and Vitest write them in the copy, never the checkout (#797). A folder that another tool removes or rebuilds while srcly copies (a venv rebuild, an install) stops the run with that reason (#824). Each `.venv` and `venv` in the copy is a folder of its own that links to each entry of the checkout's venv, so a tool that removes and recreates the venv (`uv run` does this when the venv's Python is gone, even with `UV_NO_SYNC=1`; #712) removes only the copy's links. So is any ignored venv one level down (direnv's `.direnv/python-3.x`, #732), and any venv in the checkout, at any depth, that a path in srcly's environment or a leading `env` word of the test command names (`.cache/envs/py314`, #739). If the copy can reach such a venv only through a link into the checkout (a submodule), srcly stops before it runs anything. srcly writes mutants only in the copy, and it plans from one read of the file: if the checkout changes before the copy is done, the run stops. A tool that caches into a linked `node_modules` or `.venv` can still write there. srcly turns off Vitest's results cache for this reason. Before the first test command, srcly reads the checkout's state: the links two levels down in each linked folder, the links in pnpm's `.pnpm/<id>/node_modules`, the bytes of each linked folder's top files, and `git status` (with each listed file's size and mtime). This takes about 0.1 s for 3,050 links on explorEDA. If a link already points into a `srcly-mutate-*` folder (an earlier run removed it), srcly stops before it runs anything. After the baseline and at the end, srcly reads the state again. If a link points into srcly's copy, or the links, top files or `git status` changed, srcly stops with an error. The error names what changed and prints the repair command from the folder that holds the lockfile, such as `pnpm install --offline --config.confirmModulesPurge=false`, `npm install --prefer-offline`, `yarn install --offline`, `bun install` or `uv sync`. A `git status` change can also come from your own edits during the run; the error says so.
2. The unmutated tests run first (the baseline). A pytest test that fails there is [left out by name](#tests-that-fail-with-nothing-changed); with another runner, a failing baseline makes the run N/A.
3. The control runs next. If the tests pass with a throw at the function's first line, they do not call the function, something catches the throw, or a test accepts any error, and `reach` is `no-failure`. A control that times out proves neither, so the reason says "timed out" and `reach` is `unknown`. srcly then tries the next test list (steps 2 and 3 again), and the run is N/A when no list is left.
4. Each mutant is written into the copy, the tests run, and the file is restored; the warm pytest session instead changes the function in memory and writes only the mutants it runs cold (see [Runners](#runners)), into the copy or into another copy made for a parallel cold run. Before each mutant, the copy's file must equal the checkout's, or the run stops. Ctrl+C and SIGTERM restore the file, kill the tests (SIGTERM, then SIGKILL, to the whole process group and to every descendant that left it, such as a test's helper that called `setsid`; #719) and remove the copy. A test process that ends by itself can leave processes too: srcly stops what is left of its group, and each process that left the group, lost its parent and works in that test's copy (read from libproc on macOS and `/proc` on Linux; never one below srcly or with a controlling terminal). The run's end, the reaper and the start-up removal of an old copy do the same over the whole scratch folder. A helper that moved to a folder outside before its parent ended is not found, and in the warm pytest session one in its own session stays until the next cold run or the run's end. SIGKILL of srcly itself (or a closed terminal) cannot be caught: a reaper process beside srcly, in its own session, learns each test process group srcly starts, and when srcly dies without ending its run it kills those groups the same way and removes the copy (#800). Each copy's `owner` file names its srcly; a run's start removes any `srcly-mutate-*` folder whose srcly is gone, for when the reaper died too.

A run is N/A, with the reason, never "0 survivors", when no test file imports the file or a file of its callers up to two hops (pass `--tests`), when the baseline of a list fails (pytest: when no test is left), or when the control survives every list. A function with no statement an operator can change has no mutants; the output names its nested functions.

A package script runs as its own command (see above), so srcly can read Vitest's report and turn its cache off. A package script (`pnpm`, `npm`, `yarn` or `bun`) runs only from the folder that holds its `package.json`: from a subfolder, the package manager runs it from that other folder, so srcly stops.

## Outcomes

| Outcome | Rule |
| --- | --- |
| killed | A test failed. The report names every test that failed (`failed` in the receipt): pytest's node ids (failures and errors), Vitest's `<file> > <describe> > <test>`, node --test's test names. A Vitest run that fails with every test passing (an unhandled rejection) is killed too. |
| survived | Every listed test passed. With the warm pytest session: no test ran the mutant's lines in the baseline (`coverage: none`, not run), or the warm child's covering tests passed and the cold run of every listed test agreed. |
| timeout | The run passed max(5 s, 10 × the baseline), or `--timeout`. srcly kills the whole process group and its descendants. A mutant that timed out cold, and not in the warm session too, runs [once more](#a-timeout-runs-once-more) before it counts. With pytest, when a test had already failed by then, the mutant is [killed](#a-test-that-failed-before-the-time-ran-out). It counts as detected but is listed apart. |
| crashed | The test process died from a signal (a segmentation fault, an abort) or ended with no result (`os._exit`, a runner that wrote no report), and no test had failed by then. It says nothing about the mutant until someone looks: see [Crashes](#crashes). |
| not run | The run [ended early](#a-run-that-ends-early), or this mutant filled the disk. It is never counted with the survivors. |
| unconfirmed | Only with [`--no-confirm`](#leave-the-cold-runs-out---no-confirm): the tests that reach the mutant passed in memory, and no cold run said whether it survives. |
| needs a cold run | Only with `--no-confirm`: nothing the session saw in memory counts as a verdict, and no cold run gave one. |
| not a kill | The test files did not load, no test ran, pytest exited with 2 to 5, the mutant does not compile or parse, or the control of its function survived. |

srcly has no limit on how many tests a mutant runs. A survivor ran every test that reaches its lines, and then every listed test in a cold run; only a kill stops early. Where something else kept a mutant from a test, the report says "not finished":

- Tests that are [left out](#tests-that-fail-with-nothing-changed) of every run because they fail with nothing changed. srcly cannot know which survivors they would catch, so the count reads "survived (not finished)", a line names the tests, and each such survivor (or unconfirmed mutant) has `finished: false` in the receipt.
- A kill that must [hold up alone](#a-kill-holds-up-alone): srcly tries at most five of the failing tests. When more failed, the mutant is not a kill, and its reason says how many it did not try.
- The search for a [stronger failure](#kill-strength-low-signal-survivors-and-ranking), which never changes an outcome: a kill that is still weak when that search stops is reported as "weak so far".

`node --test` reports a test file with no test in it as one passing test named after the file, and a file that does not load (a syntax error, a missing import, a throw at the top) as one failing test named after it, so its exit code alone would count a file that did not load as a kill. srcly reads its default reporters (spec, and TAP before Node 23): a failing test that is not a file is killed; a failing file is not a kill ("a test file failed to load"); a run in which no test passed or failed (only files, or every test skipped or todo) is not a kill ("no test ran"). With a reporter srcly cannot read (`--test-reporter=dot`), exit 0 is survived and any other exit is killed.

### Copies of the checkout

Cold runs go side by side, each in a copy of its own. On macOS (APFS) the copies are clones: they share the checkout's disk blocks until one side writes, so a copy takes almost no disk, and a write to a copy never reaches the checkout. srcly clones each file of the checkout once, keeps one clone of that copy in which nothing ever runs, and clones it whole for each further copy, so every copy is the checkout as it was when the run started. Each file is new as of the run, as for a plain copy.

Where the system cannot clone (Linux, a temp folder on another volume than the checkout), srcly copies the bytes. `SRCLY_MUTATE_COPY=bytes` does that everywhere. The results are the same.

While tests run, the folder around that unused clone is closed, and srcly checks each new copy of the source against the checkout before it writes a mutant there. It never writes through a link: when a test has put one in the place of the source or its folder, the run stops.

### A run that is stopped

A test process that is killed, because it ran past a limit, or that dies cleans up nothing. A lock file or half a database that it leaves in its copy could fail the tests of the next mutant, which would then count as killed. So before srcly judges another mutant in that copy with a cold run, the tests must pass there with nothing changed. When they don't, a new copy takes its place, and the tests must pass there too; a note says so. When they fail in the new copy as well, what the stopped run left is outside the copies (a shared database, a fixed port), and the run ends with the results it has. A control that runs with no warm session has no other copy to go to, so there the run ends at once. Each check costs one run of the tests, and only after a run that was stopped or a kill by a test that [cannot be judged alone](#a-kill-holds-up-alone).

A test that fails cleans up nothing either, when it has no `finally` or fixture for it. So after the last mutant the tests run once more with nothing changed, in each copy where a mutant died cold. When they fail there, each mutant that died in that copy runs again, after the tests have passed, and a note says so. What a test leaves that makes a later mutant survive, and fails nothing by itself, stays unseen.

### Disk space

A test process that srcly kills, and a forked child, clean up nothing. So each test run gets a temp folder of its own (`TMPDIR`, and the root of pytest's `tmp_path` unless you set `PYTEST_DEBUG_TEMPROOT`), and srcly removes it when the run ends. A `--basetemp` in the command applies to cold runs only. The folders are in srcly's scratch folder. Where that path is too long for a socket (macOS allows 104 bytes, and multiprocessing binds one in the temp folder), the tests get it through a short link, `/tmp/srcly-<id>`, which goes with the run. A warm worker process has one such folder for its whole life.

srcly also stops before the disk is full. The floor is 1 GB free, or `SRCLY_MUTATE_MIN_FREE_MB` (0 for none), and never more than half of what was free when the run started. Under it, the warm session stops the child that wrote the most temporary files and goes on when that gives the space back. When it does not, the run [ends early](#a-run-that-ends-early) with the results it has.

### Tests that fail with nothing changed

A test that fails or hangs on the unchanged code would seem to catch every mutant. So before the mutants, srcly runs the pytest tests with nothing changed, the way the mutants run (in a forked child for the warm session, in a fresh pytest for cold runs), and leaves out each test that fails, takes the process down, or runs longer than `--timeout` (120 seconds without it). It then runs the rest again until they pass. A note and `left_out` in the receipt name each test and why:

- `runs: "none"`: the test fails cold, so no run has it.
- `runs: "cold only"`: the test passes cold and fails only in a forked child (a thread that does not survive a fork, for example). The warm session leaves it out and the cold runs keep it. A mutant that no test of the warm session reaches then runs cold, because that test may reach it.

The run is N/A only when no test is left. srcly gives up on the warm session, and runs cold, when more than three tests hang in a forked child, or when more tests fail only there than pass. When tests fail only beside other copies of themselves, none is left out: they run one at a time. A test file that does not load, and a command whose pytest does not load srcly's plugin, still make the run N/A, as does a failing baseline with Vitest, `node --test` or Bun, and `--undo` keeps its own count of failing tests.

### Cold runs side by side

Without a warm session (`node --test`, `bun test`, `--cold`, a setup the warm session refuses, `--confirm`), each mutant is a cold run. Up to `--jobs` of them run at once, each in its own copy of the checkout, when there are enough of them to pay for the copies. The verdicts stay the ones a run alone gives:

- Before the first ones, every copy runs the unmutated tests at the same time. When one fails, the tests collide (a fixed port, a file, a database), and the mutants run one at a time. They also do when the copies together are no faster, because the tests use many cores already.
- Mutants beside others get a longer time limit: as many times longer as the unmutated tests took beside each other. So several mutants that hang wait together, once.
- A mutant that crashed beside others runs again alone, and that answer counts. So does one that a test caught beside others when no test then failed by itself, and one that finished only in the longer time.
- After each part, the unmutated tests run side by side once more. When they fail now, the whole part runs again alone, survivors too, and the rest of the run goes one at a time.
- When one copy's run ends in an error, srcly stops the others.

A collision that needs a mutant on both sides (two tests that share a file outside the copies, say, and clash only when one fails) passes the unmutated runs, so srcly cannot see it. Use `--jobs 1` for tests that share such a thing.

A note says when srcly went one at a time and why. `--jobs 1` always does. The `Runner` line and `cold_jobs` in the receipt say how many ran at once.

### pytest's cache

A project can have `--lf` in its `addopts`. pytest then runs only the tests that failed last, and between two mutants that is the other mutant's doing: the run would skip the one test that catches this mutant. So each cold pytest run gets an empty cache folder of its own (`cache_dir`), and every listed test runs. A command that turns pytest's cache plugin off keeps it off.

### A test that failed before the time ran out

One test can fail because of a mutant, and a later one hang. A cold pytest run that goes past its limit keeps the failure it saw by then, and srcly checks it like the one in any other cold kill: the test has to fail [by itself](#a-kill-holds-up-alone) with the mutant, too. First the tests have to pass with nothing changed, because a run that was stopped cleans up nothing. The mutant is then killed, `why` names the test and says that the tests then ran past the limit, and nothing runs once more. When the failure does not hold by itself, the mutant is a timeout.

Only srcly's pytest plugin tells which tests had failed. With Vitest, Bun and `node --test`, and when the plugin is off, a run past its limit stays a timeout. `--undo` compares whole lists of failures, so there such a run is a timeout too.

### A timeout runs once more

A busy machine can stop for some seconds, and a test run that waits it out looks like a mutant that hangs. So a mutant whose only cold run timed out runs again, with twice the limit, or with your `--timeout` when you gave one. That happens after the last mutant, when a short stall is over. Those mutants first run side by side, so the ones that hang wait together, once; they stay timeouts, and `why` gives both times. One that ends there then runs alone, and that result counts. A note says how many ran again and how they ended, and `first_try` in the row keeps what the first run said.

- A mutant that timed out in the warm session and then cold has two runs that agree, and does not run a third time.
- A control runs again at once, because its end decides whether its function's mutants run.
- After a run that was stopped, srcly runs the tests with nothing changed before the next mutant. When that check times out, it runs again too, before srcly takes it for something left behind.
- When `--budget` ended the run, nothing runs again, and a note says how many timed out only once.

### A kill holds up alone

Some tests fail only after many others ran in the same process: a mutant makes one test leave a list or a cache behind, and a later test, which checks something else, trips over it. So srcly runs the test that killed a mutant again, by itself, with the mutant applied.

- It fails alone: the kill counts (`alone: "fails"`).
- It passes alone: the kill does not count on that test (`passed_over`). srcly tries the next failing test, five at most in a run, and the first one that fails alone carries the kill. When more failed, the reason says how many it did not try.
- None fails alone: the mutant is not a kill, and the reason names the test. It is not a survivor either, because a test did fail.
- It hangs or crashes alone: that is no answer (`no_answer`), neither a pass nor a fail. srcly tries the next failing test. When none of them fails alone, the mutant is not a kill, and the reason says how the run alone ended.
- It fails alone with nothing changed too: it needs the tests before it, so it cannot be judged alone. The kill counts when it passes without the mutant after the same tests (`alone: "needs others"`). In a cold run such a failure can also come from something the kill left behind, such as a lock file, so the tests must pass with nothing changed in that copy before its next mutant.

In the warm pytest session these are extra forked children, and a kill by the first test that runs was alone already. A cold kill costs one more start of pytest, which runs the one test. With Bun, which runs every test file in one process, srcly reruns the failing test's file alone. Vitest and `node --test` give each test file a process of its own, so srcly reruns nothing there, and a test that leans on an earlier test of its own file still counts. The same holds for pytest when srcly's plugin does not load.

### Crashes

A crash is not a kill (no test failed) and not a survivor. The report lists each crash with its signal or exit code, the test that was running (pytest) and the last output lines, and says what srcly saw when it ran the tests twice more, cold, once with the mutant and once without:

| `crash.cause` | What srcly saw |
| --- | --- |
| `mutant` | The process crashed each time with the mutant, and the same tests pass without it: look at what the mutant breaks. |
| `unmutated` | The tests crash with nothing changed too, so the crash says nothing about the mutant. srcly does not check later crashes of the run again. |
| `unsteady` | The second run with the mutant finished (`crash.again` says how). |
| `unclear` | Without the mutant the tests failed some other way. |

A forked child can crash because of the fork alone (some system libraries are not safe after one), so a crash in the warm pytest session is never a verdict. The mutant runs cold, the cold verdict stands, and a note says when the two differ. A mutant that crashed warm and cold has crashed twice, so srcly skips the second run with it. `os._exit(0)` in the code under test ends pytest with exit code 0 and no failure: srcly reads it as a crash, not a pass, because pytest never reached its own end. When a test failed before the process died, the mutant is killed by that test.

With Vitest, a worker process that died is a crash. With `node --test`, srcly reads node's abort report or the signal in the TAP output; the spec reporter does not name a segmentation fault, which then reads as a file that did not load. pytest-xdist reports a worker that died as a failed test, so there it is a kill.

For every runner, a mutant whose run passes with no test run (each listed test skipped) is not a kill. Nor is it a survivor when some tests skipped or were never collected because of the mutant: fewer passed than with nothing changed, and nobody knows what the others would have said. The reason has both counts.

## Leave the cold runs out (`--no-confirm`)

```bash
srcly mutate --in app/prices.py --no-confirm -- pytest -q
```

Most mutants die in memory, and that verdict is final. Each of the others then runs [cold](#runners): a new test process, the mutant on disk, every listed test. On a large file or a slow test suite the cold runs take most of the time. `--no-confirm` leaves them out, so you see the whole list first. A mutant that would have run cold has no verdict, and two outcomes of their own say so:

- **`unconfirmed`**: the tests that reach it passed in memory. A cold run often agrees, but it can still kill the mutant: a test started another process, or the code reads its own file.
- **`needs-cold`**: the session could not run it (it changes code that runs at import, say), or it timed out, crashed, or had a kill that did not hold up. `why` has the reason.

The report lists them in sections of their own and never calls them survivors. They are not in `counts.survived`, in `leads` or in the exit code, and the counts still add up to the mutants. `survived` is left to the mutants that no test reaches, which never need a cold run. Controls still run cold when they must, because every other answer leans on them. The receipt has `no_confirm`, and `confirmation` with the counts (`unconfirmed`, `needs_cold`, `unconfirmed_leads`).

With a runner that has no warm session (`node --test`, `bun test`), or when the session does not start, every mutant needs a cold run, so `--no-confirm` gives you only the controls. It does not go with `--cold`, `--undo` or `--replay`.

### Confirm them later (`--confirm`)

```bash
srcly mutate --confirm --top 20               # this checkout's newest run with --no-confirm
srcly mutate --confirm r20270101-101502-3f2a  # every mutant of that run without a verdict
srcly mutate --confirm --id m9eb0de0011       # one of them; repeat --id for more
srcly mutate --confirm --needs-cold           # only those that nothing in memory judged
```

`--confirm` gives the chosen mutants their cold runs, with that run's command and at least its tests (a file that the chosen functions' own list would leave out still runs): one baseline, one control for each function with a chosen mutant, then the cold runs, up to `--jobs` at once. It starts no warm session. `--top` takes the first unconfirmed ones in the order the report prints them. The report holds the chosen mutants only, and says how many of that run still have no verdict.

The verdicts go into that run's record, one `--confirm` or `--resume` of a run at a time, so a mutant is confirmed once, and `--confirm` for one that has its verdict says what it was. `srcly mutate --resume <run> --no-confirm` prints the whole list with the new verdicts in it. They are for the code and the tests as they are now: when something changed since the run, the report names it, each of these rows in the record has it in `since`, and a mutant that is no longer in the code where that run had it is counted as gone. With `--budget`, the mutants it did not get to stay without a verdict. In the receipt, `confirmed` has the `run`, how many were `chosen` and `settled`, those `gone`, what `changed`, and what is `left`. A verdict that could not be written there (a full disk) is in the report but counts as `unsaved`, not as settled. `finished` is false when that run itself stopped before all its mutants ran: those have no row yet, and `--resume` runs them.

`--resume` on such a run without `--no-confirm` gives all of those mutants their cold runs (`resumed.unconfirmed` counts them), unless you give it `--no-confirm` too.

## A run that ends early

A run of many mutants can take hours, so it keeps what it has. srcly runs the mutants a few at a time (a part is fitted to about 20 seconds) and writes each finished row, the controls too, as one JSON line to the run's record: `$SRCLY_CACHE_DIR/mutate-runs/<run id>/rows.jsonl` (default `~/.cache/srcly/mutate-runs/`), beside `run.json`, which holds what was asked. The newest 50 records stay. A run that takes over a minute says on stderr how far it is and where the rows are.

- `--budget <seconds>` starts no new mutant once that many seconds have passed since the run began, the copy and the baseline included. The part that runs then still finishes. When the tests with nothing changed haven't passed once by then, srcly stops them: every mutant is `not run`, `why` says that it ended there, and there is no record to carry on. A longer budget or fewer `--tests` helps. A resumed run's baseline runs to its end, because it passed before. (With `--undo`, `--budget` is the time for the [wider tests](#which-of-my-edits-does-no-test-notice---undo).)
- Ctrl+C and SIGTERM end the run at once; the part that was running is lost.
- A disk that is almost full ends the run ([Disk space](#disk-space)).
- A stop while the mutants run (the file changed in the checkout) and a complaint of the last checkout check come after the report, not in place of it.

All of them say it the same way. The report covers the mutants that finished, counts the others as `not run`, so the counts add up to the mutants (of an N/A function, none runs or is counted), and a `Not run` line says why, how many they are and in which functions. Nothing is known about those: they are never counted as survived, and a function whose control did not run yet is "not reached", never N/A. In the receipt, `run` is the record's `id` and its `rows` file, `unfinished` has the `reason` (`budget`, `disk`, `interrupted` or `stopped`), `why` in words, `mutants`, `functions` and `secs`, each mutant that did not run has a row with the outcome `not-run`, and `end.reason` is the same reason. The record keeps finished rows only, and not a crash whose cause srcly had no disk space to look for. An interrupted run still exits with 130.

### Carry on with --resume

```bash
srcly mutate --resume r20270101-101502-3f2a        # the ID the cut run printed
srcly mutate --resume --budget 3600                # this checkout's newest run, for one more hour
```

`--resume` goes on with a recorded run from its own folder, with its functions, command and tests; only `--budget`, `--jobs`, `--timeout`, `--format` and `--receipt` can be given again. It makes a fresh copy, and the baseline and every control run again. Then it keeps every recorded result, if the tests can read exactly what they could read before, and runs the rest in the same record. The report's `Resumed` line says how many were reused and how many had not run; the receipt has the same in `resumed`, and `reused: true` on each row it kept.

It also keeps the `--jobs` that the run was given, unless you give a new one.

If anything the tests can read is different, no result is kept: every mutant runs again, and the `Resumed` line names what changed (`app/prices.py changed`, `the variable TZ changed`). A wrong result that is kept is worse than one that runs again, and srcly cannot prove which results a changed helper or package leaves alone. So after you change the tests, `--resume` runs the same mutants again from the start. Each of these counts:

| Input | What srcly compares |
| --- | --- |
| every file of the copy: code, tests, `conftest.py`, data, documents, lock files, small ignored files such as `.env` | the bytes, the executable bit, and where a link points |
| what the copy's links lead to (each `node_modules` package, a workspace package with its build, a venv, a submodule), every folder on the tests' Python `sys.path`, each editable install, and the Python itself | each file's path, mode, size and times. The change time moves with every write, so an edit always shows; installing the same version again shows too |
| the words of the command that are programs, and `node` | the file each one is on `PATH` |
| the environment variables | the value, except `PWD`, `OLDPWD`, `SHLVL`, `_`, the names terminals give their windows (`TERM_SESSION_ID`, `ITERM_SESSION_ID`, `WINDOWID`, `TMUX_PANE`), and `SRCLY_MUTATE_MIN_FREE_MB`, which the tests do not get |
| the operating system, srcly's own code and packages, the list of tests, `--timeout` | the version, the code, the value |
| the tests [left out](#tests-that-fail-with-nothing-changed) because they fail with nothing changed, found anew each time | which they are, and whether they still run cold |

The record holds hashes only, made with a random key in srcly's cache folder (`mutate-key`): no value of a variable and no content of a file. A receipt that `--receipt` writes into the checkout does not count as a change. Any other new file there does, so send a log or a redirected report somewhere else.

srcly also keeps no result of a run whose inputs moved under it: a package installed while it started, or a file edited between its copy and a later copy for parallel runs. Python results need the pytest plugin that srcly loads; when it did not load (`python -I`), srcly cannot tell which packages the tests import and keeps nothing.

With pytest, srcly also watches what else the tests read while nothing is changed: a file outside the checkout, the imports and the system's folders, a database file, a connection, a program that they start. It has no hash of those, so it keeps no result of such a run, and the `Resumed` line names every program, the first connection and the first file.

Some system programs are an exception, because they read nothing of the project. The tests must start the system's own one directly, not through a shell:

| Program | With |
| --- | --- |
| `uname`, `sw_vers`, `nproc`, `whoami` | any arguments |
| `file` (`platform.platform()` on a Mac) | only `-b` and the Python that runs the tests |
| `ifconfig`, `ip` (`uuid.getnode()`) | only none, `-a` or `-av`; only `link` |
| `ldconfig` (`ctypes.util.find_library()` on Linux) | only `-p` |

It cannot see the clock, a flaky test, something that a test reads only with a mutant in place, or, with the other runners, any of the things above. After a change there, start a new run.

## Are the new tests good, or do they fit the list? (`--hold-out`)

```bash
srcly mutate --in src/cart.py --hold-out 20 -- uv run pytest -q   # write tests from this report
srcly mutate --against                                            # the listed ones before and after, and counts for the held-out ones
srcly mutate --held-out                                           # the held-out ones, by name
```

Tests written from a list of survivors can match that list and nothing else. `--hold-out <percent>` sets a sample of srcly's own mutants aside. They do not run, and the report, `--list` and the receipt give only how many they are (`held_out`; per function, `aside`). `--held-out <run>` runs only those, with that run's functions and command, as a run of its own. Without an ID it takes this checkout's newest run that held some out. When the first run named its tests with `--tests`, name the new test files too.

When the listed survivors are killed now and the held-out ones still survive, the new tests fit the list. [`--against`](#did-the-new-tests-help---against) shows both in one report and keeps the held-out ones unnamed; `--held-out` lists them. srcly prints counts and no rate.

The sample follows from each mutant's ID, so the same code gives the same sample on any machine, and 20 percent holds all that 10 percent does. A mutant that moves to another line has a new ID: after an edit to the mutated file, the held-out run says how many are no longer in the code. The run's record keeps the IDs of the held-out mutants only, and a hash of each that a moved line does not change (`--against` finds them by it), but the operators are public and the code is there: this keeps a person or an agent from writing tests to the list by accident, not from looking on purpose.

## Kill strength, low-signal survivors and ranking

A kill by a test that never checks the result reads as coverage, and a survivor in a log line reads like a gap in a guard. srcly tells them apart on pytest runs, with the pytest plugin it already loads (cold) and inside the warm session.

**Evidence.** Each failing test gets one kind, from its exception:

| Kind | Rule | Strong | Claims |
| --- | --- | --- | --- |
| `assert` | An `AssertionError` or `pytest.fail`, whose innermost project frame (the deepest frame under the checkout's Git root, in srcly's copy, that is not in `site-packages`, `dist-packages` or a venv) is a test file: a plain `assert`, unittest's `assertEqual`, numpy's `assert_array_equal` called from the test. | yes | yes |
| `through` | The traceback, an explicit `raise ... from` cause, or a member of an exception group passes through a function the mutant changed (implicit `__context__` is not followed). | yes | no |
| `in-test` | Any other exception whose innermost project frame is a test file: the test choked on the result in its own code. Weak, like any error raised after the function returned. | no | no |
| `timeout` | pytest-timeout's own message, or raised inside `pytest_timeout`. | no | no |
| `xpass` | A strict `xfail` passed. | no | no |
| `downstream` | Anything else: an error in a later helper, a fixture or a library. | no | no |
| `uncovered` | Set by srcly: the test never ran the mutant's lines in the coverage baseline, so its failure is an order effect or a flake. It replaces the kind the test had (kept in `seen`). | no | no |

A kill is `strong` when one of its counted failures is strong, else `weak`. With `--base`, it is `claimed` when a test the change touched (a test function whose lines, decorators included, the change added or changed) failed with `assert` in the test itself (not in a fixture's setup). A kill with no evidence (Vitest, `node --test`, a pytest run without srcly's plugin) gets no strength.

**How far a kill runs.** The warm child that gives a kill its verdict still stops at its first failure, as in M3, so `outcome`, `failed`, `tests_run` and the timings stay what they were, and the verdicts still equal a cold run's. When that first failure is not strong, or `--base` names touched covering tests and none of them has checked the result, srcly starts a fresh child with the same mutant on the covering tests after that failure (touched ones only, while the claim is open) and stops at its first failure again; up to three rounds per kill. A fresh child each time, so a failure's leftover state reaches no later test, and a strong failure found this way counts only when the same tests pass unmutated in another child (`probe: true`). A timeout or crash in an evidence run ends the search. When tests are left, `evidence_left` counts them, and the report says "weak kill so far", not that no test checks the result. Running on past the first failure in the verdict child would be cheaper, but a timeout there turns a kill into a timeout, skipping tests breaks pytest's fixture teardown, and a failure that leaves state behind makes the next failure look strong. A cold run runs every test, so only its first failure counts; the rest are kept with `after_failure: true`. A cold kill's evidence is not checked unmutated, and without the warm session's coverage map nothing marks it `uncovered`, so a flaky first failure can read strong.

**Low-signal tags.** A mutant gets a tag, and its survivor ranks below every untagged one, when the syntax says what it changes is unlikely to matter. A tag never removes a mutant; the report counts how many of each tag the tests killed, so a tag the tests often kill shows it.

| Tag | Rule |
| --- | --- |
| `observability` | The change reaches only a log level (`level=LogLevel.*` or `logging.*`, or `level=` on a log call), the arguments of a call that opens a trace span (`with Span(name=...)`, `tracer.start_span(...)`), a field such as `span.outcome`, an `if` whose every branch only logs or sets span fields (`print` and `stdout` are output, not logs), or an argument that the callee (in the same file) reads only in log calls or exception messages. |
| `message` | Text a person reads: the string of a `hint=`, `message=`, `msg=`, `description=`, `help=` or `note=` argument to a log call, an exception or a same-file function that only logs it (or that argument dropped); a placeholder for hidden text such as `"[redacted SQL]"` (not one the code compares); or the message an exception class passes to `super().__init__`. |
| `fallback` | The string after `or`, `\|\|` or `??`: it matters only when the left side is empty. A number (`args.port or 8080`) is not tagged. |
| `threshold` | The end of a `[:N]` slice, N 10 or more, moved by one: a display cap. Other slice bounds are offsets. |
| `cycle-guard` | `seen.add(id(x))` or `visited.add(id(x))` deleted: it matters only on a cycle or a shared reference. |
| `empty-match` | A trailing `.+` and `.*` swapped in a pattern used only to replace text: they differ only when nothing follows. |

**Ranking.** Survivors are ordered by stated reasons, never a score: leads (no tag) before low-signal ones; then a survivor in a statement the change touches (`--base` with `--whole-function`); then a mutant you wrote (`--patch`, `--replace`: a defense the change claims); then a mutant of a guard that returns or raises; ties keep srcly's plan order. `rank_reasons` names the reasons that applied. One run mutates one function, so whether it is reachable from an entry point is the caller's to order across runs.

`--base <branch or commit>` names the change: srcly diffs the working tree against the merge base of that ref and `HEAD`, so uncommitted edits count, and a file Git does not track counts as all new. It reads the target file's changed lines and the listed test files' changed lines.

## Runners

- **Cold** runs the command once per mutant. It is the only runner for `node --test` and `bun test`. `--cold` forces it.
- **`bun test`** gets each test file as `./<path>`: Bun reads a bare word as a substring filter on every test path, so `a.test.ts` would also run `lib/a.test.ts`. srcly adds `--reporter=junit --reporter-outfile=<scratch file>` and reads each test's result from it, with Bun's summary (`N pass`, `N fail`, `N error`). Bun counts a test file that does not load as one failed test and one error, and leaves it out of the report (with no report at all when it is the only file): srcly reads that run as not a kill, as for the other runners. A filter that matches no file also exits 1, which is not a kill. A run that stops before Bun prints its summary (the code under test calls `process.exit`) writes neither a report nor a summary: it crashed. An error with every listed file loaded and every test passing (an error between tests) is a kill, as Vitest's unhandled errors are. Bun starts in about 0.1 s, so there is no warm Bun runner.
- **Warm Vitest**, when the command names `vitest` with no flag other than `run`: one Vitest instance loads once (Vitest 2, 3 or 4). For each mutant srcly writes it into the copy, invalidates every module in Vitest's module graphs (so each plugin's `resolveId`, `load` and `transform` run again, as in a cold run, and a module a plugin builds from a mutated file is built again), clears the last run's results and runs the test files again; the report holds only this run's files. On Visual Notes a mutant takes 0.04–0.09 s, against 0.8–1.8 s cold.
- **Warm pytest**, when the command names `pytest`: one pytest session, started with the command's own interpreter and arguments, collects the tests once, `conftest.py` and the project's imports included. Then it forks a child per mutant, and the child swaps the code object of each function the mutant changes, in memory: nothing is written to disk.

The warm pytest session:

1. **Baseline with coverage.** The baseline runs every test in one child with coverage.py on the target file, one coverage context per test, with no data file. It gives the tests that ran each line, each test's seconds and the test files that ran. coverage.py comes from the test environment, or else from srcly's own install, loaded only in that child. With neither (or with pytest-cov already measuring), every mutant runs every test, and a note says why.
2. **A cold baseline beside it, and parallel probes.** The command runs cold once, in the same copy, while the session starts; if it fails there, it runs once more alone. Both must pass with the same number of tests, apart from the [tests left out](#tests-that-fail-with-nothing-changed), or the run goes cold (`warm pytest failed the baseline (...)`). An expected failure (`xfail`) and an unexpected pass that a non-strict `xfail` allows count as passed on both sides (#1331). The cold baseline's time sets the cold runs' timeout (`cold_timeout_s`). Beside the warm baseline, `jobs - 1` children run every test unmutated at the same time: when one of them fails (or the baseline fails and passes alone), the tests collide side by side (a fixed port, a lock file, one database), so the mutants and the cold runs go one at a time, and a note says why. A mutant's limit comes from the warm baseline's seconds, so those must be the tests' own: when it took over 3 times the cold run's seconds, and 10 more, the tests run once more alone and without line tracing, and those seconds count. If they are still that slow, or if the warm baseline goes on past 10 times the cold run's seconds (30 at least, and 1.5 times what one test may take), srcly runs cold. A note says which, with the seconds.
3. **Covering tests only.** A mutant runs the tests that ran its lines in the baseline, in collection order, and stops at its first failure. Its lines: the statement that holds the changed text, for srcly's own mutants (coverage credits a multi-line call or string to the lines its bytecode names, so a mutant on a plain string line below an f-string would otherwise look unrun); a mutant on the `def` line, a decorator or module-level code, which ran at import, runs every test; for a drop-guard, the guard's body (only a test that enters it can tell `False` apart), and the condition too when reading it can change something or raise (a call, a lookup such as `prices[name]`); the whole function for a control and for a mutant you wrote. A mutant whose lines no test ran is `survived` with `coverage: "none"` and `tests_run: 0`, and does not run: no test reaches it. A control whose function no test runs runs every test, so it survives as it does cold. Both the warm verdicts and "no coverage" count only once the function's control died in memory: when it did not (the tests run the function in a subprocess, or reload its module, where neither the swap nor coverage reaches), every mutant of that function runs cold.
4. **The swap.** The child compiles the mutated file and swaps each changed function's code object into every live function that runs it (a method, an imported name, a decorator's wrapped function: they share the one function object). The swap is refused, and the mutant runs cold, when it would not give the mutant's behaviour: module-level or class-level code differs (a constant, a default argument, a decorator); a changed function ran before the tests, at import or collection (so what it computed then stays; watched with `sys.monitoring` on Python 3.12 and later, else with `sys.setprofile` until the tests are collected); a changed function has no live object, or its live code is not a fresh compile of the file (rewritten at import); it reads an outer name it did not read before; or the tests import the file only while they run. A note counts each reason. A change that removes a function's last use of an outer name, such as a method's only `super()` call, still runs in memory: srcly compiles the mutant so that the function keeps its closure.
5. **In parallel.** Up to `--jobs N` children run at once (default half the cores, at most 8). Each runs in its own process group; at the timeout srcly's session kills the group and every descendant that left it (#719). A mutant that loops forever does not wait for that: srcly stops its child once one test has run for ten times its time in the baseline (five seconds at least), names the test in the row (`hung`), and a cold run decides. `--timeout` sets the one limit instead. Each child has a [temp folder of its own](#disk-space). A process that a test itself starts through `multiprocessing` loads what it loads under `python -m pytest`, and does not collect the tests again.
6. **Kill checks.** A warm kill counts only when its failing test [holds up alone](#a-kill-holds-up-alone): it fails alone with the mutant and passes alone without it, each in a fresh child. A test that leans on a test outside the covering set fails without the mutant too, and the mutant runs cold.
7. **Cold confirmation.** Every warm survivor, every warm timeout, every kill its check did not back and every mutant the session refused or could not run then runs cold, with the mutant written to a copy's file, and the cold verdict stands. Cold runs go up to `--jobs` at once, each in [its own copy of the checkout](#copies-of-the-checkout). A survivor that the cold run kills gets a note: the swap missed something, or a test is flaky. Warm kills are not rerun.


The warm Vitest worker's verdicts count as cold ones would only where the two cannot differ:

1. **Refused setups.** srcly runs cold, with a note, when a Vitest project keeps modules between test files (`isolate: false`, also per pool in Vitest 2 and 3; a `vmThreads` or `vmForks` pool; `singleFork` or `singleThread`; a pool other than `forks` or `threads`), has a `globalSetup` (it runs once for the worker and once per cold run), runs in a browser, has a plugin other than Vite's and Vitest's own with a hook that runs once per server (`buildStart`, `configureServer`, `watchChange`, `handleHotUpdate`, `hotUpdate`: what it builds from a source file would not follow a mutant), when a test loads a stylesheet beside Tailwind's plugin (`@tailwindcss/vite` builds it from the class names in every source file, and keeps those of earlier mutants; from 4.0.8 on the plugin does nothing else, so tests that load no stylesheet run warm; an older version, or one whose once-per-server hooks have changed since they were read, runs cold), or when a file the run mutates is one the config itself imports (it loads once, with the config). A plugin that caches what `load` or `transform` built and ignores Vite's invalidation would be stale in watch mode too; srcly assumes plugins honor it.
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
