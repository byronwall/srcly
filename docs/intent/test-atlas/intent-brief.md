# Intent: understand tests in this repo

## My read

A developer should be able to open Srcly on a repo and answer three questions: **What is tested here? What should I run for this change? What would a passing result actually prove?** Show unit, integration and system perspectives without using those labels as a proxy for fidelity.

The user asked for broad investigation followed by a real manual trial and an intent PR. Srcly is the primary repo; Draftably is a transfer check for whether an unfamiliar-looking layout still makes sense at a glance. Scope here is evidence and design. Do not modify either repo's product, runner, or CI to conduct the study.

## What matters most

- Find a specific runnable test and the cheapest complementary witness for an unfamiliar change.
- Tell actual execution from imported code, a stubbed response, a fixture, a static check, and an observed run. A single case can mix boundaries in separate phases.
- See whether a test is local, required on a PR, conditional, scheduled, or part of a packaging/deployment lane.
- Leave “not mapped,” “not selected,” “skipped,” and “ran and passed” distinct. A blank is not evidence of absence.
- Transfer the same model to Draftably without forcing its browser proofs, packages, and diagram-quality review into Srcly's check structure.

## Boundaries

Whole-repo completeness, automated mock inference, inferred line coverage, a global confidence score, CI changes, or a new required product surface. Existing repo guides and raw search remain available.

## What seems settled

The repo already contains much of the raw evidence. The missing layer explains how assertions, check lanes and real execution relate. Draftably must be a concrete transfer example, not a list of hypothetical test types.

## Next step after confirmation

Try the frozen cards and matrix with fresh readers on unfamiliar changes, then choose which representation earns a first product slice.
