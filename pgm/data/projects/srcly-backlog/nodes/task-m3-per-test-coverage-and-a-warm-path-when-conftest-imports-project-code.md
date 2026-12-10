---
id: task-m3-per-test-coverage-and-a-warm-path-when-conftest-imports-project-code
label: "M3: per-test coverage and a warm path when conftest imports project code"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
Each mutant runs every listed test, and the warm pytest worker refuses a `conftest.py` that imports project code, so modeler runs go cold: #2483's 34 mutants took 458 s.

## Evidence

TASK-0267 `srcly-run/` (daily-planning): `r1.time.txt` to `r3.time.txt`, warm worker refused ("the warm parent imported code from the project"). Recompute: rerun `tasks/TASK-0267/srcly-run/run.sh` and read the wall clock.

## Design

- Per-test coverage from the baseline (pytest contexts, Vitest per-test coverage) picks the tests for each mutant; a mutant no test covers is "no coverage" without a run.
- A warm path that works when `conftest.py` imports project code; ideally mutant schemata (every mutant compiled in behind a switch, as Stryker and mutmut 3 do) so one process serves all mutants.

## Files

`server/app/services/mutate/runners.py`, `warm_pytest.py`, `warm_vitest.mjs`, `command.py`.

## Done

#2483's 34 mutants in under 60 s on the M0 benchmark with the same outcomes as the cold run.

