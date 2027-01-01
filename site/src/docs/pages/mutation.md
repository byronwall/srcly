# Mutation testing

`srcly mutate` finds behavior that no test checks. It makes one small change to your code (a mutant), runs the tests, and puts the code back. When the tests still pass, the mutant **survived**: no test that ran notices that change. Coverage says that a line ran. A mutant says whether a test would fail if the line were wrong.

It is the only srcly command that runs your tests, and it runs only when you ask. No scan or report starts it. srcly works in a scratch copy, so your files do not change.

## Pick the command for your question

| Question | Command |
| --- | --- |
| Do tests check this function? | `srcly mutate --at <file>:<symbol>` |
| Do tests check what my branch changed? | `srcly mutate --changed --base main` |
| Which of my edits does no test need? | `srcly mutate --undo` |
| Does a test catch this exact mistake? | `srcly mutate --replace` or `--patch` |
| Does my new test catch that survivor? | `srcly mutate --replay <id>` |

Every form except `--replay` ends with `--` and your test runner. Run the command from the folder where you run that package's tests.

## Check one function

```bash
cd app && uvx srcly mutate --at src/lib/query.ts:compareKeys -- pnpm vitest run
cd server && uvx srcly mutate --at app/services/file_classes.py:classify -- uv run pytest -q
uvx srcly mutate --at cli.ts:parseArgs -- node --experimental-strip-types --test
uvx srcly mutate --at src/slug.ts:slugify -- bun test
```

`--at` takes `<file>:<symbol>`, or `<file>@<line>` for the innermost function around a line. Use `Outer.name` for a method and `name@line` when several functions share a name. Repeat `--at` to check several functions in one run. Add `--list` to print the mutants and run nothing.

## Check what a branch changed

```bash
cd server && uvx srcly mutate --changed --base main -- uv run pytest -q
```

`--changed` takes every function that the diff changed under the current folder, uncommitted edits included. srcly mutates only the statements that the change touches, so the list is about your change and not about old code around it. In a repository with several packages, run it once from each package's folder.

- `--whole-function` runs every mutant of each changed function.
- `--max-functions N` keeps the N functions with the most added lines and names the rest.
- `--base` also works with `--at`.

A changed function with no mutant on its changed lines is N/A, never a pass.

## Read the result

This is a real run. A branch added a floor at 0 and rounding to a `total` function, and one test for the rounding:

```text
srcly mutate --changed against main: 1 function, 1 ran, 0 N/A
Scope: statements changed since main (6e51bf662524); 5 mutants on other lines left out (--whole-function runs them)
Tests (1, from refs): tests/test_cart.py

7 mutants: 2 killed, 5 survived, 0 timed out, 0 not a kill.

src/cart.py:5 in total
  drop-guard "amount < 0" → "False" [mcbb7069ef12] (no test runs it)
  off-by-one "<" → "<=" [me9eb0de0011]
src/cart.py:6 in total
  return-value "0" → "None" [mcca1d3bcd56] (no test runs it)
  swap-constant "0" → "1" [m4bc26078445] (no test runs it)
src/cart.py:7 in total
  swap-constant "2" → "3" [mdb647293ed1]
```

No test makes the total negative, so a test with a coupon larger than the total is missing. No test needs a third decimal either. The `off-by-one` survivor is different: at exactly 0, both versions return 0. No test can tell them apart. Such a mutant is **equivalent**, and you can ignore it.

| Outcome | Meaning |
| --- | --- |
| killed | A test failed. The behavior is checked. |
| survived | Every test that ran passed. Read it as a lead, not a bug. |
| timed out | The mutant made the tests run too long. srcly lists it apart. |
| not a kill | The tests did not load or no test ran, so the run proves nothing. |
| N/A | srcly could not test the function, and says why. It is never "0 survivors". |

srcly gives no mutation score. It lists the survivors most likely to matter first. On pytest runs it also marks a **weak** kill: a test failed, but not because it checked the result.

Before the mutants, srcly runs the tests with no change (the baseline), then with a throw at the start of the function (the control). When the control does not fail the tests, they never call the function and the result is N/A.

## Find edits that no test needs

```bash
uvx srcly mutate --undo -- pnpm vitest run                # the uncommitted change
uvx srcly mutate --undo --base main -- pnpm vitest run    # the whole branch
uvx srcly mutate --undo HEAD -- pnpm vitest run           # the last commit
```

`--undo` puts each edit of your change back to its old text, one at a time, and runs the tests. When they still pass, add a test for that edit or delete the edit. srcly skips edits that no test could notice, such as comments, types and log calls. It undoes linked edits together, such as a new function and its calls.

Use `--undo` at the end of a change. Use `--changed` to look for gaps in the logic you wrote. In the example above, `--undo` reports the edit as protected, because the rounding test needs it, while `--changed` still finds the untested floor.

`--budget <seconds>` limits the time for the wider tests that check each survivor. The default is 300, and 0 runs none.

## Check a whole file

```bash
uvx srcly mutate --in app/cart.py --budget 1800 -- uv run pytest -q
uvx srcly mutate --resume
```

`--in` mutates every function of a file or folder. Use it on a module whose tests you don't trust yet. A file can have thousands of mutants, so look at them first with `--list`, and set `--budget` to the seconds you can spare: srcly shares the time between the functions and says which mutants did not run.

Ctrl+C prints the report for what finished. `--resume` goes on with the newest run: it keeps the finished results and runs the rest. If the code, the tests, a package or an environment variable changed since then, every mutant runs again and the report names the change.

Most of a long run goes to confirming: each mutant that no test killed in memory runs once more in a new test process. `--no-confirm` leaves that out. Those mutants are listed as **unconfirmed**, or as in need of a cold run, and not as survivors. Use it to see where the gaps are, and confirm the ones you care about before you write a test:

```bash
uvx srcly mutate --in app/cart.py --no-confirm -- uv run pytest -q
uvx srcly mutate --confirm --top 20
```

## Close a survivor

Each survivor has an ID in brackets. Write a test, then run that mutant again:

```bash
uvx srcly mutate --replay mcbb7069ef12 --tests tests/test_cart.py
```

`--replay` uses the recorded folder and command. The survivor is closed when the outcome is killed.

To see whether your new tests are good or only fit the list, start with `--hold-out 20`: srcly sets a fifth of the mutants aside and tells you only how many. When the listed survivors are closed, `uvx srcly mutate --held-out` runs the others.

## Write your own mutant

Use this when you review a change and want to know whether a test would catch one exact mistake:

```bash
uvx srcly mutate --replace 'src/query.ts:return 0;::return 1;' -- pnpm vitest run
uvx srcly mutate --patch mistake.diff -- uv run pytest -q
```

`--replace` takes `<file>:<old>::<new>`, and the old text must occur once in the file. `--patch` takes a unified diff of one file. Repeat either flag for more mutants. All of them must be in one file.

## Test runners

| Runner | Speed |
| --- | --- |
| Vitest | Stays loaded between mutants. |
| pytest | Stays loaded between mutants, and runs only the tests that reach the changed lines. |
| `node --test` | Starts once for each mutant. |
| `bun test` | Starts once for each mutant. |

A package script such as `pnpm test` works when it is one plain command. srcly refuses other runners, because it must know which tests run.

**srcly picks the tests.** It runs the test files that import the file, then those of its callers when the first ones never call the function. To choose them yourself, use `--tests`. Do not put a path or a filter such as `-k` or `-t` in the command: srcly stops when it finds one.

## Useful options

| Option | Effect |
| --- | --- |
| `--tests <files>` | Run these test files. |
| `--limit N` | Run only the first N mutants. |
| `--jobs N` | Run N mutants at once. The default is half the cores, at most 8. |
| `--timeout <seconds>` | Set the limit for one mutant. |
| `--cold` | Start the runner again for each mutant. |
| `--format json` | Print every mutant as JSON. |
| `--receipt <file>` | Also write that JSON to a file. |

## When the result is N/A or the run stops

| Message | What to do |
| --- | --- |
| No test imports the file | Name the test files with `--tests`. |
| The tests fail before any change | Fix them, or name tests that pass. A test that needs an ignored file over 1 MB fails here, because the copy leaves that file out. |
| The control survived | The tests do not call the function. Name tests that do. |
| The command picks tests itself | Move the path or filter out of the command and into `--tests`. |
| The checkout's git status changed | A file changed during the run. Do not edit or write output in the repository while it runs. |

The [full reference](../mutation-reference/) lists every mutant that srcly writes, the ranking rules, the JSON fields and how the scratch copy works. For the functions a branch changed and how complex they are, see [Review changes](../changes/).
