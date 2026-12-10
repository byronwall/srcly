---
id: task-m2-diff-scope-and-statement-operators
label: "M2: diff scope and statement operators"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
`srcly mutate` mutates one named symbol with branch operators only, so it misses the statement and value mutants break-it's hand mutants catch (a dropped call, a changed return), and it cannot plan from a PR's diff.

## Evidence

Use the local mutation test suite for verification.

## Design

- `srcly mutate --changed <base>`: plan mutants for every function a diff touches, changed lines first, with a cap.
- New operators: delete a call statement, replace a return value, `==` ↔ `!=`, `any` ↔ `all` and `some` ↔ `every`, drop an `await`, empty an `except` body, swap a constant.
Use the local mutation test suite for verification.

## Files

`server/app/services/mutate/mutants.py`, `command.py`, `server/app/run.py`, `docs/mutation.md`.

## Done

Use the local mutation test suite for verification.

