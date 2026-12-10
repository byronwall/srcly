---
id: task-m4b-noise-only-callers-and-writers-can-tell
label: "M4b: noise only callers and writers can tell"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
M4's low-signal tags catch the noise the syntax shows (logs, spans, messages, fallbacks, slice caps, cycle guards), but most noise survivors on the TASK-0267 benchmark need to know what the code's callers and writers guarantee, so they still rank as leads.

## Evidence

On the M3 survivors (148: 94 real, 38 noise, 16 equivalent), M4's tags mark 15 noise and 2 equivalents and no real survivor; 23 noise survivors stay untagged. They are a guard against a value the writer never produces (PyRel's oplog writer), a caller that swallows the difference (a warning log in the only caller), a field nobody reads, or a kwarg the callee ignores. Recompute: daily-planning `tasks/TASK-0267/bench/bench.py score` (columns "Leads", "Noise in leads", "Noise tagged", "Real tagged") on the latest `out-*` run.

## Design

- Read the callers: a mutant whose only effect is swallowed by every caller in the checkout (caught and logged, or the value discarded) is `caller-swallowed`. Uses `srcly refs` and the data-flow engine.
- Read what a field reaches: a value written only to a field that no code in the checkout reads is `unread`.
- break-it's judgment (M6 corpus): labeled survivors become fixtures for the rules above.

## Files

`server/app/services/mutate/mutants.py` (`_tags`), `server/app/services/dataflow/`, `server/app/services/symbols/`.

## Done

On the TASK-0267 benchmark, noise is at most 1 in 10 leads, with no real survivor tagged.

