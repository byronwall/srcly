---
id: task-boundary-leaves-tests-out-of-from-globs
label: Boundary leaves tests out of from globs
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
`boundary` reads test files matched by `from` as sources; import-cycle and duplicate-helper both skip them (`is_test_path`). Visual Notes: 2 of 15 findings come only from `docs.actions.test.ts`, one placed on `server/db.ts:1`. explorEDA: 39 of 121. A `reach` finding names `x.test.ts` as its from-file because it sorts before `x.ts`.

Done: test files are not sources; rerun Visual Notes v2 rules gives 13 findings, 0 from tests, and the MCP plant names `activity-tools.ts`.
