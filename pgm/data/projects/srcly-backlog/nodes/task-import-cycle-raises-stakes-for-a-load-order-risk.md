---
id: task-import-cycle-raises-stakes-for-a-load-order-risk
label: Import-cycle raises stakes for a load-order risk
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
---
explorEDA's LineChart cycle reads `const` exports at module load (`definition.ts:85-86`): an esbuild bundle that imports the component first prints `definition.component undefined`; native ESM throws TDZ. It ranks with 17 harmless cycles as `style`.

Done: a cycle where a `const`, `let` or class crosses the loop and is read at module level gets bug stakes and says so; the other 17 stay style.
