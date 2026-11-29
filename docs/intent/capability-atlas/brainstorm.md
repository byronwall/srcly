# Ways to curate the atlas

The experiment compared four navigation presentations. These eight approaches cover extraction, curation, consumption, and maintenance. They are alternatives for where to invest, not eight product features that must ship.

## Option 1 - Indexed files and declarations

**Core move:** Start from the tracked tree, package roots, and named declarations.
**Makes easier:** Exact lookup and recovery when the curated layer knows nothing.
**Main catch:** It barely explains how client, server, and tests form a capability.
**Best fit:** Whole-repo baseline and always-available Files view.

## Option 2 - Dependency communities

**Core move:** Cluster resolved internal edges, and show representative hubs and outliers.
**Makes easier:** Notice structurally coupled neighbors and challenge a proposed boundary.
**Main catch:** Static imports miss protocols, journeys and tests that do not import the implementation.
**Best fit:** Supporting evidence, never automatic ownership or the front door.

## Option 3 - Curated capabilities

**Core move:** Use stable, overlapping groups with roles for entry points, implementation, verification, docs, and constraints.
**Makes easier:** Route a human or an agent from a product question to real files across packages.
**Main catch:** Plausible labels need a maintainer decision; paths can go stale.
**Best fit:** The primary map. Use agent proposals and human review for disputed boundaries.

## Option 4 - Change recipes

**Core move:** Recover the shortest safe route to make a recurring edit, using representative real changes and then an unseen exercise.
**Makes easier:** Give an agent a small card containing the start, trap to avoid, and verification command.
**Main catch:** Test and implementation names drift, and a finite recipe set will never cover all tasks.
**Best fit:** Generate on top of accepted capabilities; keep human instructions in AGENTS.md.

## Option 5 - User journeys

**Core move:** Follow a real user action through UI, explicit protocol, implementation, and proof; include a failure or empty branch.
**Makes easier:** Understand a cross-folder flow before touching it. Produce revision-pinned diagrams with source links when helpful.
**Main catch:** Runtime claims need stronger evidence than a walk through the import graph. Diagrams go stale too.
**Best fit:** A few consequential routes, with snapshots rather than constantly updating canvases.

## Option 6 - Maintainer interviews and claims

**Core move:** Agents find unresolved intent questions; humans decide the few that matter. Record each consequential claim with its type, evidence, revision, and invalidation conditions.
**Makes easier:** Distinguish “this happens” from “we mean for this to happen.”
**Main catch:** Review burden rises quickly if every trivial description becomes a formal claim.
**Best fit:** Contracts, surprising fallbacks, and supported entry points.

## Option 7 - Navigation tournament

**Core move:** Compare the same unseen task across baseline and atlas, then grade first useful entry, correct proof, and false confidence.
**Makes easier:** Decide which surfaces deserve continued investment instead of rewarding polished output.
**Main catch:** Builder-written tasks and answer keys are useful pilots, not independent validation.
**Best fit:** Prioritizing both the first version and future large research passes.

## Option 8 - Curate from real misses

**Core move:** Let users report wrong entry points, missing checks, or a changed boundary. Aggregate repeat misses and propose narrow corrections.
**Makes easier:** The guide improves with actual use.
**Main catch:** Avoid collecting unnecessary source, transcript, or usage data; keep correction review human-controlled.
**Best fit:** A later feedback loop, once someone uses the first three capabilities repeatedly.

## Recommendation

Combine curated capabilities, task recipes, and revision-aware claim checks. Use raw paths and import communities as evidence and fallback. If a deep pass is useful later, an illustrative 10M allocation is 2M extract, 2M propose alternatives, 2M challenge claims, 1.5M render, 1.5M test, and 1M reserve. Make the smaller navigation and drift gates a prerequisite.
