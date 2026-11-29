# Behavior matrix

Start with a behavior, then compare what each check establishes.

A row is a source observation, not a passing run. Missing rows mean not mapped.

## srcly

### Historical source

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [S1](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_change_lens.py#L182) | exact diff side and revision | ASGI in-process→real local Git | PR build | API source follows the selected diff side and revision | No UI rendering or fallback interaction |
| [S2](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_changed_paths.py#L154) | missing historical blob | service→real local Git except cat-file failure injected | PR build | An unavailable historical blob produces no source or diff despite dirty worktree contents | No live missing-object round trip or browser |
| [S3](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/e2e/changes.spec.ts#L65) | deleted code opens at base | Chromium→local API→real Git; later one endpoint intercepted | PR browser | Real historical source loads at base; synthetic 404 shows unavailable with no disk retry | The negative path cannot prove the real API generates that 404 |
| [S6](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/src/changelens/panel/parseUnifiedDiff.test.ts#L34) | unified diff line numbering | pure parser→text fixture | PR build | Old and new line counters are maintained separately | No side or revision choice |

### Changes inventory

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [S4](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_change_lens.py#L76) | reverted work in Touched only | service→real local Git; constructed history | PR build | Reverted edits appear in Touched but not Net | No browser toggle or remote history |
| [S5](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/src/changelens/panel/model.test.ts#L9) | review buckets | pure model→constructed records | PR build | Only bucketed chunks are included, sorted by complexity | No repo discovery or API payload |

### Analysis availability

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [S7](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_dataflow_router.py#L92) | explicit stale generation | ASGI in-process→fake engine subprocess over stdio | PR build | Reply names stale and gives current generation | No real engine staleness derivation or browser |
| [S8](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_dataflow_router.py#L99) | refresh separates generations | ASGI in-process→fake engine subprocess over stdio | PR build | Refresh advances generation; old graph request is stale and has no graph | No real program invalidation |
| [S9](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_dataflow_smoke.py#L22) | real engine route smoke | ASGI in-process→real local engine→Solid example | PR build | Local production engine code can analyze the /records route in dev mode | Not installed bundle or stale response |
| [S10](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/e2e/dataflow.spec.ts#L149) | failed anchor clears old graph | Chromium→real initial graph; next anchor endpoint intercepted | PR browser | A synthetic 404 clears stale nodes and inspector; Back restores original anchor | Not a natural stale-generation outcome or server-side error proof |
| [S16](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/e2e/dataflow.spec.ts#L561) | real browser source-change refresh | Chromium→local API→real engine; edits checked-out fixture and restores it | PR browser | Source changed banner appears; old graph remains at generation 1 until refresh lands at generation 2 | Does not itself assert route reply shape for an obsolete expectedGeneration |

### Outcome contracts

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [S11](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/engine/test/srcly/contracts-current.test.ts#L10) | wire-model drift | real emitter→committed generated schemas and types | PR build | Generated contract output matches checked-in files | No UI or prove-when behavior |
| [S12](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/server/tests/test_dataflow_outcomes.py#L92) | named fake outcomes | ASGI in-process→fake engine subprocess, pinned snapshots | PR build | Router exposes expected outcome for supported, partial, and unsupported fake replies | Consumers sharing examples aren't independent witnesses of engine output |
| [S13](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/client/src/dataflow/shapes.test.ts#L1) | client reads server fixtures | pure client parser→checked-in fake-engine snapshots | PR build | Client interprets real JSON-shaped artifacts from controlled server cases | No live server, browser or real engine |

### Installed app

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [S14](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/scripts/test_package.py#L37) | bundled engine works | installed wheel→ASGI in-process→real bundled engine | PR build | Bundle chosen without dev mode and answers /records using bundled TypeScript | Not public PyPI installation nor browser interaction |

### Survey

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [S15](https://github.com/byronwall/srcly/blob/dd1885ce6a93974f149d4aef33d6fef867b5e99f/.github/workflows/survey.yml#L29) | baseline-to-head gate | real analyzer→selected corpus at two revisions | PR survey / main variant | Tracks analysis outcome moves, errors and slow traces | Not conventional line or branch coverage |

## draftably

### Theme invariants

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D1](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/themes.test.ts#L273) | shade edit moves nothing | real model and compiler→inline source | PR check | Shade edit repaints without geometry changing | No host computed styles or live media switching |
| [D2](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/themes.test.ts#L221) | palette contrast targets | pure color calculations→built-in palettes | PR check | Every shade/surface pairing tested meets its chosen target | Not visual appearance in host CSS |
| [D3](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/color-scheme.test.ts#L22) | dark titles on their fills | real renderer→SVG inspection on example corpus | PR check | Unthemed example title and fill contrast survives dark rendering | No live browser CSS transition |
| [D4](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/scripts/prove-color-scheme.mjs#L154) | host light-to-dark switch | real local browser→built viewer/editor over loopback | Nightly browser | Host scheme changes computed colors and preserves geometry; more checks in script | Not a deployed host, or all browsers when only Chromium is selected |

### Host elements

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D5](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/editor-element.test.ts#L4) | editor mount rejection | mock mount module→element wrapper | PR check | Wrapper gives the expected failure when editor cannot start | Does not exercise real editor mounting |

### Source round trip

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D6](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/edit-roundtrip.test.ts#L135) | editor action matrix | real editor state/compiler→example corpus; simulated actions | Nightly / release | Generated saved source redraws the edited semantics or action refuses | No real browser pointer gesture; matrix gated by EDIT_MATRIX |
| [D7](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/render-parity.test.ts#L115) | scene / export parity | real compiler and rendering logic→example corpus | PR check | Solid scene, export and geometry agree on tested drawings | Agreement alone does not guarantee good drawings or packaged consumption |

### Language contract

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D8](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/skill.test.ts#L26) | skill examples compile | repo docs→real compiler | PR check | Embedded skill examples compile without errors | Not accuracy of prose or an agent completing a task |

### Installed runtime

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D9](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/scripts/prove-runtime-package.ts#L19) | packed Node and type consumers | real package archive→fresh consumer; Node and TypeScript | Nightly / release | Exports, Node without DOM, portable fonts, deterministic output and types in packed consumer | Browser fixture is prepared, not launched here; no npm publication or deployed host |
| [D10](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/.github/workflows/nightly.yml#L247) | packed docs-host consumer | real local host builds→packed consumers | Nightly | Separate host package job exercises integrations; fixtures and asserts in proof script | Not part of the ordinary PR gate or a production deploy |
| [D13](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/scripts/prove-runtime-browser.ts#L36) | packed runtime browser fixture | real Chromium→local static server→prepared packed assets | Nightly browser | Browser draws the fixture with real packed assets and no observed page errors | Not the same process as Node proof; no production host |

### Engine geometry

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D11](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/tests/engine-parity.ts#L1) | engine parity baseline | real current engine vs pinned v7 reference | Nightly / release | Algorithm output parity across the selected example matrix | Parity is not an independent aesthetics oracle |

### Visual quality

| Source | Check | Executed path | Lane | Establishes | Does not establish |
|---|---|---|---|---|---|
| [D12](https://github.com/byronwall/draftably/blob/04650908b0f17fa4b9bc09a46e268b96577507b4/.github/workflows/nightly.yml#L277) | diagram review and gate | real renderer→baseline and head drawings | Nightly | Compares against healthy baseline; posts review evidence | Not the entire branch matrix or proof of subjective quality |
