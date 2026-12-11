---
id: task-boundary-rules-name-layers-allow-exceptions-and-check-targets-exist
label: Boundary rules name layers, allow exceptions, and check targets exist
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
Drafted rules had to repeat `[layers]` globs. Visual Notes "nothing imports ui" and explorEDA "transforms never imports ui" (9 real edges vs 21 from the folder rule) are layer rules. srcly needed "analysis never imports srcly, except `kinds.ts`". `reach = ["fastapii"]` is silent and reads as clean. Also: `--rule boundary` with no `[boundaries]` says "not a known rule".

Done: `from`/`reach`/`import` accept `layer:<name>` (resolved through `srcly_config.Config.layer`); an `except` glob list; a reach package that no file declares or imports is reported as unchecked; the no-table message names `[boundaries]`. Layer order does not become rules by itself (VN data and transforms import each other 200+ times each way).
