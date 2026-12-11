---
id: task-m4b-noise-only-callers-and-writers-can-tell
label: "M4b: noise only callers and writers can tell"
type: task
status: planned
parent: area-mutate-one-engine-for-break-it
---
Use the local mutation test suite for verification.

## Evidence

Use the local mutation test suite for verification.

## Design

- Read the callers: a mutant whose only effect is swallowed by every caller in the checkout (caught and logged, or the value discarded) is `caller-swallowed`. Uses `srcly refs` and the data-flow engine.
- Read what a field reaches: a value written only to a field that no code in the checkout reads is `unread`.
- break-it's judgment (M6 corpus): labeled survivors become fixtures for the rules above.

## Files

`server/app/services/mutate/mutants.py` (`_tags`), `server/app/services/dataflow/`, `server/app/services/symbols/`.

## Done

Use the local mutation test suite for verification.

