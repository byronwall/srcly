# gestures

Fixture for the `gestures` op (TASK-0230): a small app whose handlers go through props, a store and helpers.

A comment above an element or a listener claims its gestures, one per line: `@gesture <do> -> <state or call it writes, comma separated>`, or `-> nothing read` for a handler whose effect is not recognised. The claims are exhaustive for the fixture. `engine/test/srcly/gestures.test.ts` checks them, then edits a copy to see which fingerprints move.
