---
id: task-rule-b-one-control-flow-analysis-and-a-runtime-oracle
label: "Rule B: one control-flow analysis and a runtime oracle"
type: task
status: planned
parent: area-data-flow-engine-structure
---
From TASK-0102's shared-index PR (Codex round 3 on `engine/src/srcly/state-signals.ts`). Rule B decides whether a busy flag stays set when a bumper supersedes the work. Today it uses a short statement walk (`leaves`), a separate guard search (`guarded`) and a bumper scan (`reach`). Three review rounds kept finding paths that the walk does not model.

- Evidence (open P1s after round 3): a rejected await whose `finally` clears only while current; a cleanup callback that is never scheduled or never runs (`ready && get().then(cleanup)`); a guard tied to an unrelated capture (`const next = ++version`, `id = version++`); an external canceller (`panel.token++; panel.busy = false`) not matched to the worker's `this`; a `const` alias that follows later reassignments of its source. Base P1s: a bumper gets credit for a clear it runs only sometimes (`cancel(false)`), or through a same-named helper; a helper's parameter (`cancel(request)`) hides a bump of the caller's instance. Recompute the product numbers with `cd engine && pnpm state-probe --root <repo> --json out.json` on explorEDA, Srcly `client/`, visual-notes `app/` and draftably.
- Shape: one checker-bound control-flow analysis over the shared access index. Track the receiver, the snapshot definition each guard compares, and the slot's last write across normal, exceptional and callback paths (resolve and reject at every suspension). Bind helper calls to their declarations. Suppress a finding only when those paths prove cleanup.
- Files: `engine/src/srcly/state-signals.ts`, fixtures in `engine/examples/state-signals/src/review/`, `engine/test/srcly/state-signals.test.ts`.
- Done: a runtime oracle (like `engine/test/srcly/producer-oracle.test.ts`) runs every Rule B fixture with a cancel at each `await`, resolved and rejected, and checks that STUCK matches the flag's final value. `pnpm state-probe` on the four repos shows no unexplained count change.

