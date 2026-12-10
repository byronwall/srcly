---
id: task-m3-per-test-coverage-and-a-warm-path-when-conftest-imports-project-code
label: "M3b: per-test selection and parallel mutants for warm Vitest"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
pytest landed: the warm pytest session (one collected session, a forked child per mutant with the function's code object swapped in memory, covering tests from a per-test coverage baseline, `--jobs`, survivors confirmed cold) runs #2483's 34 mutants in 28 s against 458 s cold, with every outcome equal on the M0 benchmark (`docs/mutation.md`, Runners). What is left is the same for Vitest: each mutant still runs every listed test file, one at a time, and a mutant no test reaches still runs.

## Evidence

Warm Vitest takes 0.04–0.09 s a mutant on Visual Notes (`docs/mutation.md`), so measure Rel app's client suite first: `srcly mutate --at <client file>:<fn> -- pnpm vitest run` and read the per-mutant `secs`. If a run is already under the M0 budget, close this node.

## Design

- Selection: a probe build of the target that records `expect.getState().currentTestName` at each decision point gives mutant → tests from one baseline run (daily-planning `tasks/TASK-0267/m3-m4-design.md`, TypeScript).
- Stop at the first failure: `bail: 1` per mutant run.
- Parallel: mutant schemata (every mutant behind `globalThis.__SRCLY_MUTANT__ === n`), one Vitest worker per number.

## Files

`server/app/services/mutate/warm_vitest.mjs`, `runners.py` (`WarmVitest`), `command.py`.

## Done

A Vitest case on the M0 benchmark with per-test selection, `--jobs` and outcomes equal to `--cold`.
