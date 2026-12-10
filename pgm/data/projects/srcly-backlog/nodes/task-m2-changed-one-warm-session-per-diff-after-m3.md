---
id: task-m2-changed-one-warm-session-per-diff-after-m3
label: "M2: --changed, one warm session per diff (after M3)"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
`srcly mutate` plans one named symbol at a time, so a reviewer loops `srcly changes --json` into one `srcly mutate --at <file>@<line>` per changed function, each with its own copy, baseline and control.

## Evidence

Use the local mutation test suite for verification.

## Design

- `srcly mutate --changed <base>`: plan every function the diff touches, changed lines first, with a cap, sharing one copy, one baseline per test list and one receipt.
- Build it on M3's warm session, not before.
Use the local mutation test suite for verification.

The statement operators that shared this node shipped (docs/mutation.md, "Mutants").

## Files

`server/app/services/mutate/command.py`, `server/app/run.py`, `docs/mutation.md`.

## Done

Use the local mutation test suite for verification.

