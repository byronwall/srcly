---
id: task-m3-per-test-coverage-and-a-warm-path-when-conftest-imports-project-code
label: "M3: per-test coverage and a warm path when conftest imports project code"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
Use the local mutation test suite for verification.

## Evidence

Use the local mutation test suite for verification.

## Design

- Per-test coverage from the baseline (pytest contexts, Vitest per-test coverage) picks the tests for each mutant; a mutant no test covers is "no coverage" without a run.
- A warm path that works when `conftest.py` imports project code; ideally mutant schemata (every mutant compiled in behind a switch, as Stryker and mutmut 3 do) so one process serves all mutants.

## Files

`server/app/services/mutate/runners.py`, `warm_pytest.py`, `warm_vitest.mjs`, `command.py`.

## Done

Use the local mutation test suite for verification.

