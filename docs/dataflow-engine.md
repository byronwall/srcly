# Data-flow engine: design

srcly's data-flow features come from one engine: the tsx-data-flow analysis, moved into `engine/` and run as one lazy Node child per scan root. This page keeps the design rules and the decisions behind them. For where each file lives, read the "Data flow (engine)" section of [`docs/CODE_MAP.md`](CODE_MAP.md). For what each rule covers, read [`docs/dataflow-coverage.md`](dataflow-coverage.md). For commands, read the "Engine" section of `AGENTS.md`.

## Shape

```text
engine/                         Node 18+, TypeScript, Zod (the analysis, moved intact)
  bin/srcly-engine.ts           stdio JSON lines: {id, op, params} -> {id, ok, result | error}, progress frames
  src/srcly/session.ts          tier 1 session; tier 2 report on demand
  src/srcly/ops/*.ts            one file per op
  src/srcly/contracts/*.ts      Zod schemas, the source of truth for every payload
server/app/services/dataflow/   Python owns the child: spawn, reply matching, timeouts, kill
server/app/routers/dataflow.py  /api/dataflow/*
client/src/dataflow/            generated contract types, API calls, outcome labels
```

Three surfaces read the engine: the route graph in the dependency view, the value ledger from the code viewer, and the effects panel. srcly's batch pipelines (metrics, findings, marks, reports, compare) read it through `fileFacts`, `stateSignals`, `fileSignals` and `flowSignature`. No metric needs a route.

## Invariants

1. **The base scan never waits.** The engine starts on first explicit use: Data flow mode, Inspect value flow, the effects panel, Symbols mode and Show references, `srcly refs`, `srcly report` (unless `--no-dataflow`), or a `--dataflow` CLI flag. The app also starts the engine after each scan for the background facts check (invariant 1a below), and closes the engine it started when the check ends. The treemap, explorer and import graph are the same with or without Node.
1a. **The background check never blocks the scan.** After a scan ends, the app runs one `facts` check per root and fingerprint: `fileFacts`, then `stateSignals`, in one engine session. `SRCLY_DATAFLOW_AUTO=0` turns it off. A scan on a root that is not TypeScript, or without Node, starts nothing.
2. **Evidence is bound to a generation.** Every result carries `generation` and `programHash`. A query with an older `expectedGeneration` gets `stale`, and the client does not draw stale rows over current source.
3. **Not analyzed is never 0.** Each surface shows the query outcome by name. A metric the engine did not measure is `None` with an `na_reason`.
4. **One answer per expression.** The anchor graph decides where a value goes, ends and stops. The value-flow ledger is that graph laid out as rows; it never walks a slice of its own or copies a stop rule (ESLint refuses both imports in `value-flow.ts`). A new end or stop rule goes in `anchor-graph.ts` only, and both views get it. `pnpm parity-probe` compares the two on every selectable expression in a fixture root; run it after any change to either op. Before this rule, the ledger's copied rules passed every fixture test and still differed on 145 of 6,032 selections.

## Session tiers

The legacy entry point built the full legacy report before it answered anything: 130 s on srcly's `client/`. So the session has two tiers that share one Program.

- **Tier 1** builds the primary Program and a lazy evidence provider, and finds routes. It answers `routes`, `routeGraph`, `routePath`, `selectExpression`, `valueFlow`, `functionEffects`, `flowSignature`, `symbolRefs`, `fileFacts`, `stateSignals` and the anchor ops. `routes` never calls `buildRouteDataInventory`, which alone costs 17.5 s on visual-notes.
- **Tier 2** is the legacy report (`fullReport()`), built only by `fileSignals`. It is slow, so only a batch caller asks for it: `srcly report --dataflow`, `srcly compare --dataflow` and the render-path check in the code viewer. It now computes only the four render-path metrics.
- `programHash` hashes the sorted `(file, size, mtime)` of the Program's source files and of every `.d.ts` file it read except TypeScript's own (a package's included), every governing tsconfig, the TypeScript version and the engine version. For a TypeScript Program it also reruns the build's own config resolution (`resolveProjectConfigs`, `programRoots`) and hashes the configs, their options after `extends`, and the root files. So the hash changes when a fresh build would differ (a file in a new folder, an extended config edit, a newly found config) and not for a file the configs exclude. A Python root hashes each built folder's listing instead. A rebuild bumps `generation`. A result saved on disk (`dataflow/saved.py`) keeps a stamp of each of those other files, since the scan fingerprint does not cover `node_modules`.
- Refresh drops both tiers. There is no incremental invalidation.

## Outcomes and positions

Each reply has one outcome: `ok`, `partial` (stops at named frontiers), `not-analyzed` (with a reason: no Node, no config, crash, timeout, memory limit), `unsupported`, `stale`, `cancelled` or `budget` (with counts). Each node, edge and ledger row has an evidence status: `proven`, `partial` or `unsupported`, with the engine's typed reason. Nothing turns these into a score or a percentage.

All contracts use 1-based lines, 1-based UTF-16 columns and exclusive end columns. Python and the client never convert them. Tree-sitter byte offsets (srcly's own markers) are never mixed with engine spans.

## One contract, three languages

The Zod schemas in `engine/src/srcly/contracts/` are the source of truth. `pnpm emit-contracts` writes JSON Schema for Python and `client/src/dataflow/contract.generated.ts`. The Pydantic models are hand-written, and a test checks their fields against the schema. `contracts-current.test.ts` fails when the emitted files drift. Python refuses a child whose protocol version differs; there is no coexistence layer.

## Containment

- The child reads only files that the Program owns under the root. Python checks that every `file` parameter resolves under the scan root before it reaches the child.
- The child runs in its own process group and is killed as a group. Its argv is fixed: `node`, the entry path and fixed flags. There is no shell.
- The engine never runs target code. It only parses and type-checks it.

## File facts (`fileFacts`)

`fileFacts` is a tier 1 op. It needs no route. It reads every TS and TSX file of the Program, in about 4.5 s on a 150 to 250 file program, and returns per file:

- findings, one per site:
  - `impossible-defense`: a `??` or `?.` whose guarded value the types say is never null or undefined, and whose type the code proves (`unprovenNonNull`): not an unchecked index read, an asserted type, a `let` or a host API. The fallback never runs. With `strictNullChecks` off, the file has no finding and the metric is N/A;
  - `repeated-fork`: a component that tests one discriminant at several sibling branch sites. N/A in a file with no JSX;
  - `context-relay` and `broad-prop-bundle`: marks and report lines only; no metric counts them;
  - `dropped-promise`: a call that returns a promise that nothing awaits, returns, stores or catches;
  - `outside-write`: a write to a field of a parameter, or to module state;
  - `io-site`: a call the engine proves is I/O (network, filesystem, console, process exit, browser storage, URL).
- five `dataflow_*` catalog metrics, the count of findings per rule: `dataflow_impossible_defenses`, `dataflow_repeated_forks`, `dataflow_dropped_promises`, `dataflow_outside_writes` and `dataflow_io_sites` (`server/app/services/dataflow/facts.py`). They are overlay metrics, like findings and activity. Each catalog entry has a `check` field (`facts`) that tells the client which check fills it.

The server saves the last result per root (`dataflow/saved.py`, one freshness rule for facts and state). The app colors the treemap and marks code-viewer lines from it while the file is unchanged.

A TS file always has a value or a reason. A test file or a file outside the tsconfig is N/A "Not in the data-flow program". A `.d.ts` file is N/A. A file the check has not read is N/A "Not checked yet". N/A is never 0.

## Render-path evidence (`fileSignals`, tier 2)

`fileSignals` builds the tier 2 report once and returns the four render-path metrics per TS and TSX file: relay hops, fan-out, shape changes and path depth (`dataflow_relay_hops`, `dataflow_fan_out`, `dataflow_representation_changes`, `dataflow_path_depth`; `server/app/services/dataflow/signals.py`). A file with no JSX is N/A. It also writes `dataflow.md`: the legacy CLI's work packets, defensive ledger, repeated forks, prop relay, context relay and fan-out views.

Tier 2 takes minutes on a big app, so the app never starts it by itself. `srcly report --dataflow` and the render-path check in the code viewer ask for it. `srcly report` alone runs `fileFacts` and `stateSignals`; `--no-dataflow` skips both.

## Symbol binding (`symbolRefs`)

srcly's symbol index (`srcly refs`, Symbols mode, Show references) takes its TypeScript references from the checker. Tree-sitter still makes every declaration and id (`file#Name`, `file#Class.member`, `file#Name@type`), so ids never depend on Node.

- `symbolRefs` walks every identifier of the Program's own files. For each one it reports the reference kind (from syntax), the enclosing named declaration, and the declaration the checker binds: file, name, name position and meaning. The meaning is `type` for an interface or type alias; `typeof x`, `implements` and a type-only clause follow their position. An import or export clause's name is a `clause`: it locates a symbol and makes no edge. A union's member reports each member type's declaration (`also`). `super(…)` binds to the base class as `instantiate`. An anonymous `export default` function, arrow or class is the enclosing declaration `default`, and a constructor is named at its keyword, after any modifier.
- The join is exact. A target joins the tree-sitter symbol whose name is at the same line and UTF-16 column (`Symbol.names`). A member with no symbol joins the type, class, enum or variable that holds it. A reference with no enclosing declaration is module code. Anything that joins nothing stays out of the graph; unbound names are counted by reason.
- A typed object: in `const X: T = { run() {} }` the checker binds `X.run()` to `T.run`, and the program runs X's own `run`. A reference whose receiver is a known object says so (`own`), and joins both. Known means a `const` that holds an object literal or a `new C()`, a property of such a literal, or `super`. A member that the program replaces (`X.run = f`, `Object.assign(X, { run })`) is known by its type only. When only a type names the receiver (`t.run()`, `this.run()`), no reference is made to an implementation: `implementations` lists the declared members that each function of a typed literal, and each member of a class that implements or extends, stands in for. `srcly refs`, `srcly impact` and the Symbols rail show those uses apart from the references ("Reached through `T.run`"), and a symbol that they reach is not unreferenced. They are no edge of the graph, so Flows does not follow them.
- Projects: a tsconfig whose module resolution differs from the primary's (`paths`, `baseUrl`, `moduleResolution`, conditions, JSX import source) binds in its own Program, built on first use. A workspace package imported through its built `.d.ts` is followed to its source: the declaration map, else `dist/x.d.ts` → `src/x.ts`. The checker then looks up the same export path there.
- One binder per file. Python files, and TypeScript files outside the Program (tests, configs), keep tree-sitter references and position lookup. Without Node, an engine or a tsconfig, the whole index is tree-sitter, and `binder`/`binderReason` say so.
- Freshness: the index cache key holds the source files and every `tsconfig*.json`/`jsconfig*.json`. Any change refreshes the engine before the next `symbolRefs`. A cached checker index holds while the engine's current program hash matches; a cached fallback holds while the engine is still missing.
- Proof at product scope: `cd server && SRCLY_ENGINE_DEV=1 uv run python scripts/compare_binders.py <root>` compares both binders on every TypeScript reference and buckets the differences. On 2026-11-28 it found 39,141 of srcly's 40,736 tree-sitter references and 47,451 of explorEDA's 49,092 in the checker index. The rest were mostly name guesses and JSX tags bound to locals. Cost: `cd engine && node --expose-gc --max-old-space-size=4096 --import tsx scripts/symbol-refs-probe.ts --root <repo>`.
- Known limits: only a function directly in a `const` object literal has a symbol, so a member of an array entry, of a `Record` value, of a returned or passed object, or of a literal under `satisfies` or `as` has none to list, and its uses count for the variable or type that holds it. An implementation of a library's type (`render()` of a component class) reads "No references". A non-solution root tsconfig that includes an app's files hides the app's own config; the `dist` → `src` guess applies when a built package has no declaration map. After a recorded engine crash or timeout, Symbols answers from tree-sitter for 2 minutes, then tries a fresh engine on the next request.

## Implicit state (`stateSignals`)

An implicit state machine is a set of slots that outlive one call (class fields, module `let`s, cells, refs, mutated `Map`s and `Set`s) that several functions write together, with no code that names the states. TASK-0102 modelled three such files as explicit machines and found 11 wrong cells, 9 of them new bugs. `stateSignals` is the detector that found them, as a tier-1 op: it reads the Program and its checker and never builds the legacy report.

- File selection uses native paths and the TypeScript host’s case rules. Results use the Program’s spelling with forward slashes.
- One index: a single pass records every state write, bump, status literal, test and early exit, and the rules only read it (`engine/src/srcly/state-signals.ts`). Each access keeps three things apart. The slot is the declaration a write reaches. The receiver is the object a field belongs to, through `const` aliases: `const p = panel; p.open = true` writes `panel.open`. Two named variables are two objects, so two instances of one class stay apart. `this` (one key for a whole class chain) may be any object that is not local, and a local or fresh value is only ever itself: a fresh instance's `draft.token` is not `this.token`. The lifetime is the function or file the receiver lives as long as; a write is state only when it outlives the writer's call. A bare name that copies a value (`const id = this.token`) stays its own variable: a primitive copy is a snapshot.
- Binding: the checker says which declaration a write reaches, so a store's setter called from a view writes the store's slot, and the cluster lives in the file that declares the slots. `cell` rows say which calls make a state pair (through `CellSites.handleOf`: `state.setX`, `{ x } = store`). A method changes its receiver when its row is `mutates` (`Map.delete`, `Set.clear`, `Array.pop`) or `consumes` with `writes: "this"` (`Map.set`, `Set.add`, `Array.push`); a method no row names is not a write.
- Guards: a test (an `if`, a `?:` or `&&` condition, or a JSX attribute that a `slot` row marks as a test, `<Show when>`) that reads 2+ of a cluster's slots, with the tests around it, in any file. These are the combinations the code checks. A guard in another file (srcly's Cancel button in `App.tsx`, which tests `scanStore`'s `scan` and `clientStage`) is a transition rule the store does not own.

- Rule A, `clusters`: 3+ slots that 2+ functions each write 2+ of. A constructor and writers named `reset`, `init`, `clear`, `load`, `hydrate` or `dispose` set every slot at once, so they are left out, and so is a setter called in the body that makes its cell (a form that loads its fields). The constructor rule removes container classes, whose constructor couples fields that no two methods write together (draftably's routing heap).
- Rule B, `tokens`: a counter that some functions bump (`++activeRequest`) and others compare before they write. Check each superseding call on its own receiver. If an exit after the bump can skip a write to the guarded slot, report the old value. For a busy flag, require a reset. Resolve synchronous helpers by declaration and bind parameter writes to the call arguments. A bumper is a guard user too (`const id = ++version`); it is left out only of its own `missing` list. A comparison inside a callback in the test is not the test's. `stuck` means the same function also set the slot to a value before the guard (a clear such as `setError(null)` does not count): a busy flag that stays on. A finding is dropped only when no way out of the work leaves the slot set while the token may be superseded. A short walk over the work's statements decides it: every `return`, `throw` and the end of the body, after any `finally`, with the slot's last write on that path. A comparison proves the token current only on the branch it implies (through `!`, `&&` and `||`, never in a test that awaits); the next `await` ends that proof, and only a bump the body keeps (`const id = ++version`) makes it. A write on the right of `&&`/`||`/`??` or in an arm of `?:` may not run. An await, including the head of `for await`, can resume or reject. A rejection reaches the nearest handler and runs each intervening `finally`. Only a prefix increment stored in the guard’s own binding restores its proof. Registering a callback does not clear the slot. A rejected promise can skip a success callback. So an earlier `if (stale) return`, an `if (this.disposed) return`, or a stale branch that clears only sometimes leaves the finding; a `finally` that always clears drops it. Report `stuck` first; the rest are low-priority detail (most are `dispose`, which only tests and HMR call).
- Rule C, `statuses`: one cell set to 4+ short string values by 4+ functions. Several concerns usually share the field, and one concern's write erases another's. Top-level code is one `<module>` writer per file, at the write's line, so a value set from another file's top level gets a mark there.
- Rule D, `lateAnswers` (`engine/src/srcly/stale-writes.ts`): a write that lets an older answer replace a newer one. Work that runs again on a new value sends that value in a request, then writes state once the request settles, and nothing on that path proves that no newer run has started.
  - What starts a run: an effect (`reruns` in its library row: the state it reads, or the list it is given), and a JSX handler of a choice (`onInput`, `onChange`, `onSelect`), where the newest value replaces the one before.
  - The value must reach the request's arguments. A request that asks the same thing on every run (`settings()`) gives the same answer, so it is not a hit. A read is named by the state behind it, so `query()`, a memo of it and a local `hasQuery()` are the same read.
  - What proves a run current, on each path and until the next wait: a comparison of the run's own copy with something that outlives it (`mine === latest`, `id === props.id`), a flag that the run's cleanup turns over, `signal.aborted`, or a local function that returns one of these. A request (and the read of its body) that takes a signal the next run aborts rejects when it is superseded; its `catch` still runs, and a later wait with no signal is open again. A timeout signal and a mounted flag for the whole component prove nothing.
  - Not reported: a constant, an entry under its own key or a row that a lookup finds by it (`findIndex((r) => r.id === key)`), an updater that adds to or tests what is there, and work that refuses to start twice (`if (busy()) return; setBusy(true)`). The text of a caught error is reported only when the same function checks its other writes (`checked`).
  - Limits: calls are followed inside one file only, so a check made by an imported helper is not seen. A check on the selected key (`id === props.id`) counts as current, although two runs for one key (A, B, A) pass it. A Solid signal read only after an `await` still counts as the value that starts the run. Handlers other than choices are not read. A handler's own reads do not count as its value. Work put in order through a promise chain still reads as a hit.
- Every file the rules read is in `files`, so a file with no hit reads as analyzed, never as missing. Tests, stories, fixtures (`examples/`, `e2e/`) and generated folders are skipped.
- Surfaces: `srcly state [path]` prints the `report.md` section (`--format json` prints the engine result), and `srcly report` adds it to `report.md` with a work packet (`--no-dataflow` leaves it out): model the top file's slots as one explicit machine, one probe test per wrong cell. Late answers, stuck flags, status cells and clusters come first; stale token values are one low-priority line. The last result per root is saved (`server/app/services/dataflow/state.py`, `saved.py`). The tree reads `state.snapshot(scan root, fingerprint)` and puts that run's key (`state_snapshot`, its fingerprint and start time) on its root. The code viewer sends the key back (`/api/files/markers?root=&stateSnapshot=`) and gets marks only from that run, so a result saved for a nested folder, a newer scan or a refresh never marks a tree drawn from another run. The app lays the `dataflow_implicit_state` count (clusters, stuck flags, status cells and late answers that live in the file) over the tree and marks the code viewer's writes, outside guards, stuck flags, status values and late answers while the file is unchanged. A TS file the op did not read, or a run without Node, is N/A with the reason, never 0.
- Proof: `cd engine && pnpm state-probe --root <repo>` prints the counts per rule and every hit. The golden fixtures in `engine/examples/state-signals/` are trimmed copies of the three files where the explicit models found bugs, plus `src/review/`: one file per review case (stale exits, every way out of the work and more of them, a self-bumping writer, a class chain, receivers and two instances, `const` and namespace aliases, an alias that names itself, a top-level writer in another file). `late-solid.tsx` and `late-react.tsx` hold Rule D's cases: a `@late` comment marks each write it must report, and every other write must stay silent. `test/srcly/state-signals.test.ts` checks them.

## Library models

What a library does is data: rows in `engine/models/*.json`, checked against `engine/models/library-models.schema.json`. The engine names no framework in code. The research behind this is in `docs/research/dataflow-library-models-2026-11/README.md`.

- A row names a member the checker resolves (a module and export, or `Type.method`) and one of nine models: `origin`, `terminal`, `passes-through`, `consumes`, `calls-back`, `wraps`, `cell`, `slot` and `keyed`.
- Rows say where values go with access paths (`Argument[0].Member[queryFn].ReturnValue -> ReturnValue.Member[data]`), as CodeQL's models-as-data write them. One emitter reads them.
- A `cell` (`createSignal`, zustand's `create`) makes one state per call. A cell made inside a function keeps one state per call of that function. A step the walk cannot pin to one call is assumed, never `ok`.
- A `keyed` store (a context, the query cache, `localStorage`) joins a write and a read under one key. A constant key joins as modelled; a computed key joins as assumed.
- A `slot` is a JSX component that calls a function it is given (`<For each>`).
- A package call that no row names is an assumed effect. Where its generic signature ties an argument or a callback's return to the result, the engine proposes that path as a `type-signature` hint: assumed, never `ok`.
- Labels come from rows too: `state` (what a binding's state is), `scopes` (a handed function's scope role, `fetcher` or `server`) and `input: "url"` (a router hook that reads the URL). A framework call is one a row names.
- The scan Program holds no dependency JavaScript. Reading library source inside the scan erased user types and doubled the heap. Library source can only inform rows written offline.

To support a library, add rows. If a library needs a new shape, add the shape to the schema and one reader, never a rule that names the package. `AGENTS.md` (Engine) has the intake steps.

## Decisions

| Decision | Choice | What would change it |
| --- | --- | --- |
| TypeScript instance | The bundled TypeScript; the project's copy only when its major.minor matches | A real project that does not parse with the bundled version |
| Tier 2 | Opt-in through `--dataflow` only | Tier 2 under 10 s on a 50K-line app |
| File facts | On by default: after each scan in the app, and in `srcly report`. About 4.5 s on a 150 to 250 file program. The check closes the engine it started. `SRCLY_DATAFLOW_AUTO=0` and `--no-dataflow` turn it off | A program where the check costs more than 30 s or 3 GB |
| Process | Resident child, closed after 15 idle minutes, at most two alive | Tier 1 under 2 s (per-query spawn), or RSS above 3 GB (a cap of one) |
| Back and Return | A view-state registry (`client/src/navigation/viewState.ts`): snapshots in `sessionStorage` under a token in `history.state`, so a copied URL opens plain | Nothing expected |
| Progress | The client polls `status` every 250 ms | Polling that shows up in profiles (then an SSE endpoint) |
| Priority | Never wrong, then never broken, then fast. Fewer proven paths is acceptable; a wrong proven path is not | — |
| Primary surface | The graph. The ledger is detail opened from a box or an edge | Reviews where a path cannot be read from the graph and its edge card |
| Box status | Each box takes its own status from the gaps located inside it; unlocated gaps go to the route box. A render edge takes its target's status. No box inherits the route's status | — |
| Links found by syntax | A declaration's parameter, prop-read and return links are `structural`: their own stroke, walked by reach, never counted as proven | — |
| Path ends | A path with no continuing relation starts naturally only at a literal, a literal `const` or an external import. Anything else is a dead-end frontier, and the outcome is `partial` | A fixture where a common, correct pattern reads as a dead end |
| File and folder anchors | One box per export, each traced on demand; a folder over 50 exports shows its files first. Never the union of every export's walk | A reader who needs "everything this folder reaches" as one picture: then a union over the opened exports only |
| Speed levers | Backbone first, profile-led analysis edits, and a result cache keyed by `programHash`. A Program scoped to the route's imports was measured and left off: tier 1 gained nothing and one anchor differed | A profile where Program build dominates after call identity |

These were dropped from the plan:

- Warming the engine at scan time, for the route graph: memory and CPU on every scan. This changed for the facts check only: it runs once per fingerprint, takes seconds, and closes the engine it started. An engine the user opened stays open.
- A full-page investigation workspace and a pinned preview. Back and Return use the view-state registry instead.
- `dataflow_defensive_ops`: the legacy count is per sink, and one guard feeds many sinks, so a sum per file counts a guard many times. `dataflow.md`'s defensive ledger lists the guards.
- A `findings/dataflow.py` tool: data-flow findings go to `report.md` and code-viewer marks from the saved `fileFacts` result. They are not in the file-findings panel.

## Measurements

Development Mac, Node 22, TypeScript 5.9.3, one cold run each (2026-10-23 and 2026-10-24).

| Target | Tier 1 | Full legacy report | RSS |
| --- | ---: | ---: | ---: |
| srcly `client/` (26K lines, 126 files) | 3.0 s | 130 s | 2.4 GB |
| visual-notes `app/` (65K lines, 487 files, 43 routes) | 13.9 s | 44 s | 2.0 GB |

`fileFacts` through the server, one run each (2026-12-20; `server/scripts/dataflow_coverage.py <root>`): plan-viewer, 156 of 205 TS files have a value for each facts metric (49 are N/A "Not in the data-flow program"); srcly `client/`, 246 of 339. The probe runs in about 5 s without tier 2.

`symbolRefs`, one cold run each (2026-11-27), heap after a full GC: srcly 2.1 s build and 4.1 s walk, 783 MB; visual-notes 3.4 s and 5.0 s, 1,051 MB; explorEDA 3.0 s and 10.8 s, 1,389 MB (two extra Programs for its apps).

- Cold `hello` is about 0.6 s. A warm `valueFlow` on srcly's client is 1 ms at p50 and 3 ms at p95.
- After the backbone-first work, the first drawn route box on visual-notes `/tasks` takes about 11 s cold and 3.4 s on reopen from the result cache.
- Memory is the binding limit for a resident child. `SRCLY_DATAFLOW_MEMORY_MB` and `pnpm memory-probe` (see `AGENTS.md`) keep it measured.
