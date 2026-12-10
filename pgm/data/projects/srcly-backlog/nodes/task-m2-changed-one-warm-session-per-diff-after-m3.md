---
id: task-m2-changed-one-warm-session-per-diff-after-m3
label: "M2: --changed, one warm session per diff (after M3)"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
`srcly mutate` plans one named symbol at a time, so a reviewer loops `srcly changes --json` into one `srcly mutate --at <file>@<line>` per changed function, each with its own copy, baseline and control.

## Evidence

TASK-0267 "Diff mode (M2), evaluated" (daily-planning `tasks/TASK-0267/TASK-0267.md`): on #2483 the loop costs one copy, baseline and control per function (97 s + 458 s cold). A built-in `--changed` only pays off when one warm, pre-collected pytest process serves every function in the diff, which is M3's design. Recompute: `srcly changes --window branch --json` on a PR head, then time one `srcly mutate --at` per code function chunk.

## Design

- `srcly mutate --changed <base>`: plan every function the diff touches, changed lines first, with a cap, sharing one copy, one baseline per test list and one receipt.
- Build it on M3's warm session, not before.
- Needs Byron's call when built: it widens the December 6 R15 exception (docs/mutation.md) from "one symbol" to "one diff" (TASK-0267 W3.4 recorded his go-ahead if it stays small).

The statement operators that shared this node shipped (docs/mutation.md, "Mutants").

## Files

`server/app/services/mutate/command.py`, `server/app/run.py`, `docs/mutation.md`.

## Done

`srcly mutate --changed origin/main` on #2483's head plans the two functions the PR touched, changed lines first, in one warm session, and the TASK-0267 benchmark's #2483 case runs in about the time of its slowest function.

