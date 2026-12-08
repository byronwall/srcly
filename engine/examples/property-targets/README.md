# Property targets

Fixtures for the `propertyTargets` op and the `untested-property-target` finding (TASK-0115). Each function a claim is about has a comment on the line above it:

- `// @property <shape>`: a target (`round-trip`, `comparator`, `idempotent`, `parser`). A round trip is claimed on its decoder, with `partner=<name>`.
- `// @excluded <shape> <effect|frontier>`: it has the shape, but `functionEffects` finds an effect or a frontier.
- `// @no-property`: a near miss that has no shape.

A target also says what the finding does: `@finding`, or `@no-finding <tested|points|script|unused|sorted>`. Code a test reaches through a caller is still a finding, and its message names that test. A comparator is the exception (`sorted`): a test of its sort caller sees the order, which is all a comparator makes. The claims are exhaustive: a target or an exclusion with no claim fails.

`engine/test/srcly/property-targets.test.ts` checks the op's claims; `server/tests/test_property_targets.py` checks the findings.
