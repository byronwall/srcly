---
id: task-m3-per-test-coverage-and-a-warm-path-when-conftest-imports-project-code
label: "M3b: per-test selection and parallel mutants for warm Vitest"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
Use the local mutation test suite for verification.

## Evidence

Use the local mutation test suite for verification.

## Design

Use the local mutation test suite for verification.
- Stop at the first failure: `bail: 1` per mutant run.
- Parallel: mutant schemata (every mutant behind `globalThis.__SRCLY_MUTANT__ === n`), one Vitest worker per number.

## Files

`server/app/services/mutate/warm_vitest.mjs`, `runners.py` (`WarmVitest`), `command.py`.

## Done

A Vitest case on the M0 benchmark with per-test selection, `--jobs` and outcomes equal to `--cold`.
