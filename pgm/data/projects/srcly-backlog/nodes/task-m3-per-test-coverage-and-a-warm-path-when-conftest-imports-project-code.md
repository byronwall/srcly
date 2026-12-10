---
id: task-m3-per-test-coverage-and-a-warm-path-when-conftest-imports-project-code
label: "M3b: per-test selection and parallel mutants for warm Vitest (soundness landed)"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
rawContext: |-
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
---
pytest has its warm session (one collected session, a forked child per mutant, covering tests from a per-test coverage baseline, `--jobs`, survivors confirmed cold). Warm Vitest is now sound (TASK-0267 W3.10, `docs/mutation.md`, Runners: a cold baseline beside it, refused setups, controls and survivors confirmed cold, kills backed by one unmutated run) but not much faster on the Rel app client: each mutant still runs every listed test file, one at a time, and jsdom starts per file.

## Evidence

On the Rel app client (`client/`, jsdom), 8 functions over 4 test files: warm 34.5 s against 35 s cold, every verdict equal (TASK-0267 W3.10 update). Recompute: `srcly mutate --at apps/modeler/src/lib/fuzzy-match.ts@1 --at apps/modeler/src/lib/safe-href.ts@2 --tests apps/modeler/src/lib/fuzzy-match.test.ts --tests apps/modeler/src/lib/safe-href.test.ts --format json -- pnpm vitest run` from a `modeler` checkout's `client/`, then read `mutants_s` and `confirm_s`.

## Design

- Selection: run only the test files that load the mutated file. Vitest 4's `experimental.importDurations` (or a module-graph walk after the baseline) gives file → test files from one baseline run; a probe build recording `expect.getState().currentTestName` would give tests.
- Stop at the first failure: `bail: 1` per mutant run.
- Parallel: mutant schemata (every mutant behind `globalThis.__SRCLY_MUTANT__ === n`), one Vitest worker per number, or several workers each with its own scratch copy.

## Files

`server/app/services/mutate/warm_vitest.mjs`, `runners.py` (`WarmVitest`), `command.py`.

## Done

The Rel app client case above at a third of its cold time with every outcome equal to `--cold`.

