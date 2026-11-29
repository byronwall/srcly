# Intent: a curated navigation atlas for Srcly

## My read

When landing in an unfamiliar repo, the raw tree is an accurate inventory but a poor explanation of what the product does. A developer or agent usually begins with a task, not a path: “Change how we review an earlier commit” or “What proves this operation handles partial results?” Srcly should give them a high-level starting point, then let them drill from a named capability to the exact code and the right check. The repo remains the source of truth.

## What matters most

- **Group by work people recognize.** A capability can span client, server, engine, docs, and tests. Paths can belong to multiple capabilities. Show unmapped code rather than forcing it into one bucket. Keep Files available to inspect the real hierarchy.
- **Generate useful docs for each audience.** Give humans a short overview and guided paths through important behavior. Give agents task-sized cards with verified entry points, constraints, checks, and limits. Both are views of the same map, not two independently maintained narratives.
- **Spend deeply where it buys durable knowledge.** It is reasonable to spend a large one-time budget to inspect evidence, challenge summaries, uncover cross-folder routes, and ask maintainers targeted questions. Spend little on a file that already explains itself. Reserve part of the budget for falsification and unfamiliar tasks.
- **Keep the explanation trustworthy when the repo changes.** Recompute facts automatically, preserve editorial decisions, and report a missing, moved, uncertain, or stale witness. A content-neutral change should not require a doc rewrite.

## Boundaries

The work should not move source files, replace existing authoritative instructions, generate architecture from imports alone, or treat agent interpretation as agreed intent. An import is a clue, not proof of execution or test coverage. A capability group is a navigation choice, not ownership, scope of impact, or proof of exhaustive coverage. Reading unrelated private histories or publishing their contents is outside the design.

The first delivery here is a design package and experiment receipt. No product code, integrations, or large token run is part of landing it. A 10M-token envelope is an optional expansion after a smaller comparison, not a budget commitment.

## What seems settled

Use a small maintainer-owned map with stable IDs and derived facts. Keep the full tree, current CODE_MAP, and check commands available as baselines and fallbacks. [Experiment](experiment/README.md): curated capabilities returned both a plausible implementation and a verification file in the top five for 11/12 prompts; code and test selection were assessed in a small unblinded trial. Treat this as evidence to run the next experiment, not a production performance claim.

The review overlay in [#498](https://github.com/byronwall/srcly/pull/498) can consume stable capability links later. Neither feature needs the other to ship.

## Next step after confirmation

Build a versioned fixture-backed map for Analyze a repo, Trace a value, and Review a change. Test navigation and drift against current tools before making a new default view or adding automatic proposals.
