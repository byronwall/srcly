---
id: task-boundary-stakes-per-rule-and-one-finding-per-shared-fix
label: "Boundary: stakes per rule and one finding per shared fix"
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
Every boundary finding is `[bug, medium]`; a misplaced pure module neither throws nor does the wrong thing. 9 Visual Notes findings are one fix (move `server/lib/markdown.ts`), as are 11 srcly findings (`engine/src/reports/format-helpers.ts`).

Done: a rule may set `stakes` (default below bug, e.g. style or a structure stake); findings that share one target file or one first leaving edge fold into one finding that lists the importers. Needs the per-finding stakes from the act-first task.
