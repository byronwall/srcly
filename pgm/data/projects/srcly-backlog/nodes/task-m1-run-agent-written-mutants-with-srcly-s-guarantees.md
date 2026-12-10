---
id: task-m1-run-agent-written-mutants-with-srcly-s-guarantees
label: "M1: run agent-written mutants with srcly's guarantees"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
`srcly mutate` runs only its own branch operators, so break-it hand-writes its other mutants with an 89-line `mutate.py` (an exact-text replace) and re-implements, in prose, the guarantees srcly already has in code.

## Evidence

TASK-0267 surveyed ten break-it runs (`runs-batch-a.md`, `runs-batch-b.md` in daily-planning `tasks/TASK-0267/`): 3 false verdicts (KILLED with no tests run; a harness bug killing every mutant; a pytest exit 2 counted as a kill), 5 runs that bypassed `mutate.py` with hand harnesses, one that edited the worktree, and 3.3 GB of copies left in `tmp/`. Recompute: `grep -l "mutate.py" tasks/*/gate-*/break-it/*.sh` in daily-planning against the gates' receipts.

## Design

- `--patch <unified diff>` and `--replace <file>:<old>::<new>` (old matches exactly once): caller-written mutants through the same copy, baseline, control, timeout and checkout-integrity path. The control is a throw at the first line of the function around each mutant; a mutant whose function's control survives is not a kill.
- "No tests ran" and a load failure are not a kill for every runner (node --test included); a Python mutant that does not compile is not run.
- Each kill names the failing tests.
- A stable ID per mutant (a hash of the file, location and operator, or of the patch's edits) and `--replay <id>`.
- A complete JSON receipt: checkout HEAD, command, tests, control outcome, timings, each mutant's ID, outcome and failing tests.

## Files

`server/app/services/mutate/` (`command.py`, `mutants.py`, `runners.py`, `pytest_plugin/srcly_ran.py`, a new `caller.py`), `server/app/run.py`, `docs/mutation.md`, `server/tests/test_mutate.py`.

## Done

break-it's four #2483 hand mutants (daily-planning `tasks/TASK-0232/gate-2483/break-it/mut-*.txt`) replayed through `--patch` on `modeler.worktrees/bwall-gate-2483/server/model-server-new` give the same outcomes (3 killed with the same failing test named, 1 survived), the worktree unchanged; `server/tests/test_mutate.py` covers patch, replace, replay, no-tests-ran and load failures for pytest, Vitest and node --test.

