# Agents

## Pull requests and releases

- Use a Conventional Commit title for each PR. CI checks the title.
- Use `fix: ...` for fixes and `feat: ...` for new features.
- Use `perf: ...`, `deps: ...`, or `revert: ...` for those changes.
- Use `docs: ...`, `refactor: ...`, `test: ...`, `build: ...`, `ci: ...`, `chore: ...`, or `style: ...` for maintenance.
- Add `!` before the colon for breaking changes, such as `feat!: remove an API`.
- An optional scope is valid, such as `fix(scan): stop cancelled scans`.
- Squash merge PRs. Keep the PR title as the squash commit title.
- Merge a stack with `gh stack merge`, never layer by layer: #28 and #31 were squashed into bases that had already merged and never reached `main`.
- `PR title`, `build` and `browser` are required. Wait with `gh pr checks <n> --watch`, not one status read, before merging or stacking the next PR.
- Do not bump versions, add change fragments, or push release tags for normal changes.
- Release Please opens and updates the release PR after changes merge into `main`.
- Review and squash merge that PR when a release is wanted. Do not merge it without user approval.
- The release PR updates `CHANGELOG.md`, `.release-please-manifest.json`, `server/pyproject.toml`, and `server/uv.lock`.
- Client and server changes share one release. Only `srcly` is published; the client stays private.
- Release Please creates the `v<version>` tag and GitHub release. The Release action publishes to PyPI.
- Check the Release action and PyPI before reporting a release as complete.
- For workflow setup, token renewal, and failed releases, use `docs/releases.md`.

## Checks

- First thing in a fresh worktree: `scripts/bootstrap.sh` (node_modules, server venv, git hooks, `.claude/launch.json`). It replaces a `launch.json` copied from another checkout, which would start a server with no data-flow engine ("Data flow N/A").
- Dev servers: `preview_start` `srcly-api` then `srcly-client`. Each worktree has its own port pair (`scripts/dev-ports.sh`) and its client proxies to its own API; don't hand-edit ports. Read the main checkout through `git show origin/main:<path>`: `~/Projects/srcly` may be on another branch.
- `scripts/check.sh` runs what CI's `build` job runs (`client`, `engine`, `server`, or `--changed`); `--fast` skips the tests. The pre-push hook runs `--changed --fast` (typecheck and lint only, a few seconds); CI runs the tests, so run `scripts/check.sh --changed` before pushing a risky change.
- Client types: `cd client && pnpm typecheck` (`tsc -b`). `tsc -p .` checks nothing: `client/tsconfig.json` only holds references.
- `browser` is `cd client && pnpm e2e` (Playwright, `client/e2e/`). Iterate on one test with `pnpm e2e -g "<name>"` (about 13s); run the whole suite once before the PR. Select by `data-*` attributes, never by drawn or truncated text or pixel positions: CI's Linux fonts are wider than macOS's.
- Screenshots: `cd client && pnpm shot <url> ../tmp/shots/<name>.png` (2x, waits for `data-scan-state="ready"`; `--dark`, `--click`, `--hover` for a hover card such as `--hover '[data-edge="<id>"]'`, `--selector`). A native `title` tooltip never shows in a capture. App URLs: `?repo=<abs path>&view=treemap|graph&at=<file>`.

## Finding code

Start with `docs/CODE_MAP.md`: a feature → file index for the backend, API, and client. When you add, move, or remove a feature's main files, update the matching row in the same change.

## Backlog

Open work lives in GitHub issues (`gh issue list`). Do not track backlog in a PGM grid, `pgm/data`, scratchpad or `tmp/` files.

- An issue's evidence names the command that recomputes its numbers (a frozen "9 of 137" was 13 of 243 when the work started). Its done condition names the check that proves it at product scope, not only on fixtures.
- When the work lands, record it in the docs (for data flow, `docs/dataflow-coverage.md` or the initiative's plan) and close the issue from the PR.

## Engine

`engine/` is the data-flow engine: tsx-data-flow's analysis behind a stdio protocol, a standalone pnpm package with its own lockfile. Provenance is in `engine/UPSTREAM.md`; the design rules and decisions are in `docs/dataflow-engine.md`.

- Install and check: `cd engine && pnpm install && pnpm test && pnpm typecheck && pnpm lint`.
- Run it from the server in a checkout with `SRCLY_ENGINE_DEV=1` (`dev.sh` and `scripts/dev-server.sh api` set it). The server runs `engine/bin/srcly-engine.ts` through the engine's own `tsx`, ahead of any bundle.
- uvicorn `--reload` doesn't restart the engine child. After editing `engine/src`, close it with `curl -X DELETE 'localhost:<api port>/api/dataflow?path=<scan root>'`; the next request starts a fresh one. No API restart needed.
- The wheel ships a bundle: `build-srcly.sh` runs `cd engine && pnpm bundle` (`engine/scripts/bundle.mjs`), which writes `server/app/engine/` (git-ignored, packaged through hatch `artifacts`). A path that climbs out of `src/` in a checkout must check `IS_BUNDLE` (`engine/src/srcly/bundle.ts`), because the bundle is one flat folder. Users still need Node 18+ on PATH (or `SRCLY_NODE`). Without Node or an engine, every data-flow endpoint answers `not-analyzed` with a reason; the scan never depends on it.
- Python owns the child (`server/app/services/dataflow/engine.py`): one lazy process per scan root, at most two alive, closed after 15 idle minutes. `SRCLY_DATAFLOW_TIMEOUT` overrides every request timeout.
- Memory: the session holds the primary Program only; the legacy report's routing Programs and identity index are built on its first `report()`. After each request, when the worker's heap after a full GC passes `SRCLY_DATAFLOW_MEMORY_MB` (default 2560; `0` switches it off), the worker drops the session (`engine/src/srcly/memory-guard.ts`); the rebuild keeps the generation when the hash is unchanged. A rebuilt session whose first request is still over the limit answers `memory-limit` (not analyzed, named) until a refresh. Measure with `cd engine && pnpm memory-probe --root <app> --exports 120`.
- To add an op: a Zod contract in `engine/src/srcly/contracts/` (and its `registry.ts` entry) → the op in `engine/src/srcly/ops/` and its worker branch → `cd engine && pnpm emit-contracts` → a Pydantic mirror in `server/app/services/dataflow/models.py` (`tests/test_dataflow_models.py` checks its fields against the schema) → a route in `server/app/routers/dataflow.py` → the client call. The emitted `server/app/services/dataflow/contracts/*.schema.json` and `client/src/dataflow/contract.generated.ts` are never edited by hand; `engine/test/srcly/contracts-current.test.ts` fails when they drift. Then `cd server && SRCLY_UPDATE_SNAPSHOTS=1 uv run pytest tests/test_dataflow_outcomes.py` writes the `tests/snapshots/fake-engine.*.json` files that `client/src/dataflow/shapes.test.ts` reads.
- Every result carries `generation` and `programHash`. A query with an older `expectedGeneration` is `stale`, a named outcome; never mix generations.
- Not analyzed is never 0: show the outcome or reason by name.
- Python roots: `engine/python/srcly_pyfacts.py` (stdlib `ast` + mypy, run with srcly's own interpreter) emits facts in the collector's raw shape; roles and boundaries come from the element kind, so new Python recognition goes in the helper's tables, never in `engine/src/analysis`. Its tests need an interpreter with mypy (`SRCLY_PYTHON`, else `server/.venv` after `cd server && uv sync`). Why `ast` + mypy: `docs/dataflow-coverage.md` (Python type source).
- Coverage survey: `engine/scripts/survey-blockers.ts` traces about 120 exports of one repo both ways and writes every outcome and stop as JSON; `engine/scripts/survey-report.ts <dir>` ranks the stops by how many traces each cuts short.
- Data-flow facts run by default. `srcly report` runs `fileFacts` and `stateSignals` (about 5 s); `--no-dataflow` skips them; `--dataflow` also runs tier 2. The app runs the same check in the background after each scan; `SRCLY_DATAFLOW_AUTO=0` turns that off (the server tests set it). Check the facts on a real repo with `cd engine && pnpm file-facts-probe --root <repo>`, and through the server with `cd server && uv run python scripts/dataflow_coverage.py <root>`.
- Any script that builds a Program on a real repo (the survey, `pnpm memory-probe`, an ad-hoc spike) runs under `node --max-old-space-size=4096`, one repo per process, one process at a time across all sessions: a big repo's Program takes 2–3 GB, and parallel runs swap the Mac. `~/Projects/visual-notes` is the standard big-repo benchmark.
- A packaging change is done when the wheel works with dev mode off: `bash build-srcly.sh`, then `uv run --no-project --with ./server/dist/srcly-*.whl pytest scripts/test_package.py` (CI runs the same).
- The producer oracle (`engine/test/srcly/producer-oracle.test.ts`) runs the example roots under small React and Solid stand-ins (`engine/test/helpers/oracle-runtime.ts`). For every field read where the engine gives a closed producer answer (not open, no caveat), the read's real value must be one of the producers' values. A proof that is not sound fails there with the value that broke it. When it fails, fix the engine, not the stand-in, unless the stand-in is wrong about the library.
- A new analysis rule's test is its annotated fixture: add a file to `engine/examples/value-flow-basics/src/` with `@trace`, `@outcome`, `@reaches`, `@stop` and the other comment claims that `engine/test/srcly/fixture-annotations.test.ts` documents and checks, not a hand-written test that pins line numbers. `@reaches` and `@stop` are exhaustive, so a new terminal or stop fails until a fixture claims it.
- Coverage gate: `cd engine && pnpm survey-gate` (`engine/scripts/survey-gate.ts`, CI's `survey` job in `.github/workflows/survey.yml`) surveys `client/`, `server/` and `examples/value-flow-basics` (a fixed hash sample of exports) with the base's engine and with the head's and diffs them; nothing is committed. Both sides survey the base's corpus, so an edit to `client/`, `server/` or the example moves nothing: only the analysis can move traces. A fixture a PR adds is surveyed from the next PR on. When nothing under `engine/` outside the example changed, the gate passes without surveying. Both sides run one after the other in one worktree outside the checkout, `~/.cache/srcly-survey/<hash>` (some traces depend on the corpus's absolute path). The gate removes the ones whose checkout is gone, and reinstalls one whose `node_modules` no longer loads. Older ones in the temp dir (`$TMPDIR/srcly-survey-*`) are left for you to delete when no gate runs. Locally the head is the working tree and the base its merge base with `origin/main` (`git fetch` first; `--base <ref>` picks another); it needs `server/.venv` (`uv sync`). CI diffs the PR's merge commit against the base branch tip, about 2 minutes more than one survey.
- A move is any difference: outcome counts, stops by kind, the ok, assumed and error trace lists (the survey is deterministic, so there is no tolerance). Run `pnpm survey-gate` before pushing any change to the analysis. When it reports moves, put a `Survey moves:` line in the PR body that explains them; CI fails unacknowledged moves and re-runs when the body is edited. A new error, or a trace past 5 s (30 s for a repo's first, which builds the index) that is also 1.5 times slower than the same trace at the base, fails even when acknowledged.
- After merging, `survey-main` diffs each push to `main` against its first parent and compares that with the merged PR's own survey, so two PRs that move traces only together surface. It fails and keeps one issue, `Data-flow gate: unacknowledged moves on main`, up to date, and closes it on the next clean push.
- Open a data-flow PR, then run `gh pr merge <n> --squash --auto` and stop: auto-merge lands it when the checks pass. Don't run your own multi-repo surveys to prove a rule unless it targets code the gate's corpus doesn't contain.
- The value-flow ledger is the anchor graph laid out as rows (`docs/dataflow-engine.md`, invariant 4). Put a new end or stop rule in `anchor-graph.ts` only, and run `cd engine && pnpm parity-probe` (about 50 s) after changing either op.
- A new relation, element or proof kind gets one entry in `engine/src/srcly/kinds.ts` (`RELATION_TRAITS`, `ELEMENT_TRAITS`, `PROOF_TRAITS`); the engine does not build until it has one. Rules read its traits (`structural`, `crossCall`, `terminal`, a proof's `strength`), never their own lists of kind names.
- Never edit `engine/src/analysis` to recognise srcly-specific code. An analysis edit that a rule needs comes with a negative fixture.
- Library intake comes before the first rule for a library. Read the library's installed source and `.d.ts`, then put it in one of two groups:
  - It keeps state once per call (`createSignal`, zustand's `create`), a runtime picks the function (React's dispatcher), or the value leaves the program (I/O). It gets a row in `engine/models/*.json`, in the existing shapes.
  - It is plain code over such things (Solid's `For`, `debounce`). Name the general rule that is missing; do not write a rule for the library.
- A diagnosis of a library gap answers two questions: what general rule is missing, and which other patterns it would fix; and, if the fix names a package, why a general rule will not do. Code that names a package in `engine/src/analysis` is the last choice, and its PR says why. The reasons are in `docs/research/dataflow-library-models-2026-11/README.md`.

## Client Package Management

Use `pnpm` for all package management operations.

- Install: `pnpm install`
- Add: `pnpm add <package>`
- Run: `pnpm run <script>`
- Direct run: `pnpm dlx ...`

When adding deps, always call `pnpm add` instead of modifying package.json directly.

## Python Guide

Use `uv` for all Python operations
Create proper tests for new functionality, using `pytest` instaed of ad hoc scripts.
To run tests, `cd server && uv run pytest`.

To add or change a metric, follow `docs/adding-a-metric.md`. `N/A` is `None`, never 0.
