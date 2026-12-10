---
id: task-m4-strong-and-weak-kills-noise-tags-ranked-survivors
label: "M4: strong and weak kills, noise tags, ranked survivors"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
A kill counts whatever test fails, so an exception in an unrelated test reads as strong evidence, and survivors come unranked and include log-only changes.

## Evidence

TASK-0267: 2 weak kills seen only by reading test names in ten break-it runs; 1 of 3 srcly survivors on #2483 changed only a telemetry label (daily-planning `tasks/TASK-0267/runs-batch-*.md`, `srcly-run/r1.md`). Recompute: the M0 benchmark's `labels.jsonl` noise count.

## Design

- Strong kill: a test that covers the mutated line fails (needs M3's per-test coverage); any other kill is weak and shown as such.
- Survivors rerun once before they are reported.
- The data-flow engine tags a mutant whose only effect reaches a log, span or message string as low.
- Survivors are ranked: on a line the PR added, inside a defense the PR claims, a guard that returns or raises, reachable from an entry point.

## Files

`server/app/services/mutate/command.py`, `runners.py`, `server/app/services/dataflow/`.

## Done

On the M0 benchmark at most 1 in 10 reported survivors is labeled noise, and every kill says strong or weak.

