---
id: task-duplicate-helper-resolves-bindings-in-one-graph
label: Duplicate-helper resolves bindings in one graph
type: task
status: planned
parent: area-findings-structure-rules-eval-2026-12
---
Duplicate-helper decides whether two copies read the same thing by matching tokens, then patching each kind of binding one at a time (local closure, relative import, re-export, `import.meta`, module state). Three break-it rounds on TASK-0139 each found new holes in that logic. Byron approved shipping with the last four open.

Open breaks (round 3, all reproduced at `DuplicateHelperTool` on planted repos):

- X14: in a cycle (`advance` ↔ `sample`) where the state writer is declared first, the rule says "keep one". In the other order it gives the state message. Closure caching depends on visit order.
- X15: a body that writes `count` and reads a per-file `key` names only `count`, so the advice drops the differing setting.
- X16: a file-local adapter imports `current` directly in one file and through a barrel in the other. The rule says "`value` differs", because closure deps use an import marker, not the resolver.
- X17: two barrels re-export one package binding (`@ark-ui/solid/dialog`), and the rule says "`Context` differs". The resolver stops at a package specifier.

Evidence: `~/Projects/planning/tasks/TASK-0139/fixes/duphelper/` (`report.md`, `break-it/ledger.json`, `break-it/x3_probes.py`, `x3-head-96d5a104.txt`). Recompute: `cd server && uv run python ~/Projects/planning/tasks/TASK-0139/fixes/duphelper/break-it/x3_probes.py ~/Projects/planning/tmp/tasks/TASK-0139/duphelper`. None of the four shapes is in the srcly, explorEDA or Visual Notes snapshots today.

Design (Codex's note): resolve every binding a copy reads, closure deps included, in one bounded graph. Follow imports and re-exports to the original binding, including a package export at the end of a chain. Treat a cycle as one unit. Track state apart from differing inputs, and name both in the advice. When a binding cannot be resolved, withhold merge advice instead of guessing.

Files: `server/app/services/findings/duplicate_helpers.py` (`_module`, `_same_body`, `check_files`' resolver), `server/tests/test_duplicate_helpers.py`.

Done when:

- `x2_probes.py`, `x3_probes.py` and `f_neighbors.py` print OK for every case.
- On the three snapshots (`run_dup.py`), every group the current rule reports is still reported, with the same counts or a reviewed reason for each change.
- No group gets "keep one and import it" while one of its bindings is unresolved.

