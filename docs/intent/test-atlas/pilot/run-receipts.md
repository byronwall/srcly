# Local verification receipts

These observations concern the pinned sources, not this proposal's future product. Timings are one local pass on Linux, Node 24.22.3, Python 3.13.5 and provisioned dependencies, not general budgets. Concurrent process load and caches can change them. Where Chromium was required I used local Chromium 158.0.8127.0 via the Playwright executable slot because the normal browser download failed in this environment. No app sources, workflows or test selectors were changed to make the results pass.

## Srcly

| Command (from indicated directory) | Observation |
|---|---|
| `client: pnpm test src/changelens/panel/model.test.ts src/dataflow/shapes.test.ts` | 21 passed; 1.7 s wall. |
| `server: uv run --locked pytest -q tests/test_changed_paths.py::test_historical_blob_unavailable_does_not_fall_back tests/test_change_lens.py::test_source_follows_the_exact_diff_side_and_revision tests/test_dataflow_router.py::test_stale_generation_is_an_outcome tests/test_dataflow_smoke.py::test_routes_on_solid_route` | 4 passed; 7.0 s wall; tree-sitter deprecation warning. |
| `client: pnpm e2e` | 42 passed, 1 intentionally skipped (return latency requires `SRCLY_MEASURE=1`); 2m20s including build/start, no retries. Selected case times: Touched/Net 2.6s, history open 1.9s, failed new anchor 3.2s, live source refresh 3.6s. **These case times exclude startup.** |
| `bash build-srcly.sh` then `uv run --no-project --python 3.13 --with ./server/dist/srcly-*.whl pytest -q scripts/test_package.py` | Build 26.0 s, 3 installed tests passed in 9.4 s wall including setup. Only known tree-sitter warnings. |

Survey and full non-browser package suites weren't run as part of this manual study. No assertion of complete Srcly CI coverage.

## Draftably

| Command | Observation |
|---|---|
| `pnpm runtime:build`, then `pnpm exec vitest run tests/skill.test.ts tests/themes.test.ts` | Build 8.1 s; 25 passed, 2.6 s wall for Vitest. |
| `pnpm exec vitest run tests/color-scheme.test.ts` | 3 passed; 18.9 s wall on the example corpus. |
| `pnpm exec vitest run tests/edit-roundtrip.test.ts tests/editor-element.test.ts` | 1 passed and 41 skipped; 2.1 s. The passed case was the mocked editor wrapper, not any case in the matrix. |
| `pnpm test:edits` | 41 passed with `EDIT_MATRIX=1`; 2m29s wall. This is not the two-minute prepared-budget choice. |
| `pnpm editor:build` then `pnpm prove:color-scheme chromium` | Build 13.6 s; 19 passing Chromium assertions, 6.0 s wall. Live readout changed the computed canvas color, while the SVG identity, box geometry and render count stayed unchanged in the tested switch. |
| `pnpm runtime:pack-check` | Fresh local archive consumer passed Node ESM and public TypeScript checks; 7.4 s. The command printed the prepared browser fixture, not a browser test result. |
| `pnpm prove:runtime` | Browser proof separately passed: nested path, relative chunks, rendered SVG and embedded fonts; 1.9 s wall. |

No Firefox/WebKit, deployed service, host-consumer matrix, nightly quality sweep, or npm publish was run.
