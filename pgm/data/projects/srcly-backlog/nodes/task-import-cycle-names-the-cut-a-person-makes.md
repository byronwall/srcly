---
id: task-import-cycle-names-the-cut-a-person-makes
label: Import-cycle names the cut a person makes
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
4 of 13 explorEDA cuts are wrong: registration edges in chart `definition.ts`, a package-entry re-export (`ExplorEda.tsx:359`), a UI composition edge where `lib/recovery/recoverRows.ts` imports a UI file. srcly: the Explorer cut drops a rendered child; the findings-package cut is a spelling change.

Done: prefer the edge that goes against `[layers]` or breaks a boundary, then the back edge whose names are read only inside functions; never a package-entry re-export; the message lists the imported names to move. The explorEDA ledger rows become good or fair.
