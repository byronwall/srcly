# Mutation testing

`srcly mutate` finds behavior that no test checks. It makes one small change to your code (a mutant), runs the tests, and puts the code back. When the tests still pass, the mutant **survived**: no test that ran notices that change. Coverage says that a line ran. A mutant says whether a test would fail if the line were wrong.

It is the only srcly command that runs your tests, and it runs only when you ask. No scan or report starts it. srcly works in a scratch copy, so your files do not change.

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
uvx srcly mutate --in loans.py --probe 'uv run python probe.py' -- uv run pytest -q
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
uvx srcly mutate --judge m8e5bf13d54a harmless --why "0 days late costs 0 either way"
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
uvx srcly mutate --against r20270101-123400-a28c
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

All 11 proven survivors are caught now. The one that is left is the one you judged. srcly gives counts and no score, because a survivor can be harmless.

## Pick the command for your question

| Question | Command |
| --- | --- |
| Do tests check this file, and where are they weakest? | `srcly mutate --in <file>` |
| Do tests check this function? | `srcly mutate --at <file>:<symbol>` |
| Do tests check what my branch changed? | `srcly mutate --changed --base main` |
| Which of my edits does no test need? | `srcly mutate --undo` |
| Does a test catch this exact mistake? | `srcly mutate --replace` or `--patch` |
| Does this survivor change anything real? | add `--probe '<command>'` |
| Does my new test catch that survivor? | `srcly mutate --replay <id>` |
| What do all my new tests catch? | `srcly mutate --against <run>` |

Every form except `--replay`, `--against`, `--resume` and `--held-out` ends with `--` and your test runner. Run the command from the folder where you run that package's tests.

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

To see whether your new tests are good or only fit the list, start with `--hold-out 20`: srcly sets a fifth of the mutants aside and tells you only how many. `--against` then also says how many of those the new tests catch, and still not which ones. `uvx srcly mutate --held-out` lists them.

## Write your own mutant

Use this when you review a change and want to know whether a test would catch one exact mistake:

```bash
uvx srcly mutate --replace 'src/query.ts:return 0;::return 1;' -- pnpm vitest run
uvx srcly mutate --patch mistake.diff -- uv run pytest -q
```

`--replace` takes `<file>:<old>::<new>`, and the old text must occur once in the file. `--patch` takes a unified diff of one file. Repeat either flag for more mutants. All of them must be in one file.

### See what each edit changes

Give a [probe](#1-run-the-file-with-a-probe) with the edits, and the report shows what each one does to a real call, before and after, whether a test catches it or not. One `python -c` is enough:

```bash
uvx srcly mutate \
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
| `--probe '<command>'` | Show which survivors change what the code prints. The command must print the same each time, and it runs for real, so give it no database and no network write. |
| `--probe-limit N` | Probe only the N most useful survivors. |
| `--judge <id> <verdict> --why "<text>"` | Remember a decision: `matters`, `harmless` or `noise`. `forget` takes it back. |
| `--share` | Keep the judgments in `.srcly/judgments.jsonl`, to commit with the code. |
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
