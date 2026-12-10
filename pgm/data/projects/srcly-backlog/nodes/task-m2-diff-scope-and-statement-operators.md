---
id: task-m2-diff-scope-and-statement-operators
label: "M2: diff scope and statement operators"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
`srcly mutate` mutates one named symbol with branch operators only, so it misses the statement and value mutants break-it's hand mutants catch (a dropped call, a changed return), and it cannot plan from a PR's diff.

## Evidence

TASK-0267's #2483 run (daily-planning `tasks/TASK-0267/srcly-run/`): srcly's 34 branch mutants found 2 gaps break-it never aimed at, and break-it's 4 hand mutants (argument and statement edits) were out of srcly's operator set. Recompute: `srcly mutate --at <file>:<symbol> --list` on the #2483 functions lists no call, return or constant mutant.

## Design

- `srcly mutate --changed <base>`: plan mutants for every function a diff touches, changed lines first, with a cap.
- New operators: delete a call statement, replace a return value, `==` ↔ `!=`, `any` ↔ `all` and `some` ↔ `every`, drop an `await`, empty an `except` body, swap a constant.
- Needs Byron's call first: it widens the December 6 R15 exception (docs/mutation.md) from "one symbol" to "one diff" (TASK-0267 W3.4).

## Files

`server/app/services/mutate/mutants.py`, `command.py`, `server/app/run.py`, `docs/mutation.md`.

## Done

The M0 benchmark recovers more known gaps than M1 with no new false verdicts; `--changed origin/main` on #2483's head plans the functions the PR touched, changed lines first.

