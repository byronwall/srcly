# Implementation plan: Srcly capability atlas

## Plan at a glance

Start with a checked-in map of just three capabilities and a local command that renders both a small human guide and an agent entry card. Today’s experiment supports trying that shape, not adding a service, a new browser mode, or a generation budget. Verify the guide on unfamiliar tasks against the way Srcly is already used, including CODE_MAP and normal search. If the paired guide and recipes improve the result, prove they survive a change of revision before making the UI more elaborate.

The first useful intermediate system is a checked map with exact links and no new runtime. The second adds actionable drift review without trusting file changes as semantic changes. Only then consider Capabilities as a UI entry point. Each stage can stop without stranding data or making anything outside the atlas unavailable.

## Implementation strategy

- **First proof:** A fixture-backed guide sends a developer to the correct entry point and relevant test for an unseen cross-package change.
- **Primary seam:** A small optional versioned map plus a read-only facts adapter returning a revision, anchor resolution, coverage, and dependency identities. Use current report and tree/symbol services where their contracts fit. Keep author input, extracted evidence, and renderer separate.
- **Fast local loop:** Re-run [the existing experiment](experiment/README.md) today. For the first implementation PR, use the planned command `cd server && uv run pytest -q tests/test_atlas.py` to prove the fixture contract before running the full repo browser checks.
- **Local dependencies:** Git worktrees, fixed report snapshots and local pinned files. No external provider, hosted index, or LLM in the critical path. Add a real-checkout integration proof after the fixture passes.
- **Rollout:** Start as an opt-in local renderer, writing only to an explicit output directory. Check mode is read-only. No auto-commit, no automatic publication, and no CI gate until noise is understood. Omit the map to fall back to existing Srcly.

## Milestone 1: Three capabilities with evidence you can open

- **Change:** Define v1 map under a proposed `docs/capabilities/` home, with stable capability ID, title, purpose, and role-tagged references; support overlap and unmatched paths. A verification entry references an exact command, working dir, and source/test anchor. Validate paths against the selected checkout and reject outside-repo references. Allow unresolved entries with explicit status; never guess a path.
- **Change:** Build a small loader/renderer beside the report services, not a new dependency extractor. Use `server/app/services/reporting.py`, `scopes.py`, and `docs/CODE_MAP.md` as producer and content references. Render from the same input: human Markdown with grouped routes and a terse machine-readable agent card. Keep `AGENTS.md` unchanged. No ranking with a live model.
- **Proof:** Draft unseen tasks only after freezing the candidate map. Compare baseline and map-aided rounds with comparable tasks, alternating order and exposing both to the same code and normal search. Start with six tasks across the three capabilities. Accept the slice if at least four complete with no more wrong entries and a correct proof, and the median number of irrelevant opens falls. Record time, misses, and unsupported claims; any invented proof blocks promotion. Treat this as a pilot gate, not a statistically powered study.

### Desired end state

- Three versioned cards and two deterministic views from one input.
- An exact-source and verification test on the fixture, plus a walk on real Srcly.
- A publish-free decision to expand, change the taxonomy, or stop.

## Milestone 2: Drift that prompts a useful review

- **Change:** Extend the local facts adapter with a previous/current revision comparison. Try exact logical anchor first, then an explicit rename candidate. Save reviewed intent separately so generating a report cannot change it. Use `compare/git_refs.py` and the existing Change Lens revision/path concepts before adding a Git wrapper. Cap scope and return partial/unavailable for missing history, failed extraction, and unsupported languages.
- **Change:** Check evidence by role. Detect a removed test, a changed relevant symbol or contract, new/unmapped code, and an ambiguous move. A file-level change may put a claim in **needs review** but does not justify new prose. For stable extracted evidence, preserve rendered content; keep revision/freshness in a separate receipt so an unrelated commit does not force a guide diff. Do not ignore whitespace generically: it can affect Python and source strings.
- **Proof:** Reproduce the [experiment’s drift cases](experiment/README.md#drift-exercise); add same-name replacement and ambiguous rename negatives, flaky/unavailable extraction, and unrelated plus safe no-op controls. Use [#496](https://github.com/byronwall/srcly/pull/496) as a real-world documentation move: the archived plan link should suggest the new symbol-binding guidance, without declaring a capability regression. This is a proposed fixture, not a completed check. Apply accepted rebinds only after showing the destination and why it was suggested. Run twice with identical facts to prove stable output.

### Desired end state

- One local check distinguishes rebind, missing verification, recheck, unmapped, and no change.
- No automatic doc edit or new freshness claim from a missing witness.
- The existing guide and the last reviewed version remain usable when a check fails.

## Milestone 3: Give people a place to start in Srcly

- **Change:** If the docs proof wins, test a small opt-in Capabilities entry alongside Files. Reuse location resolution and code opening in `client/src/navigation/location.ts`, `resolveTree.ts`, and the existing Explorer/CodeModal path. Start with role-labelled cards, a clear unmapped state, and **View in Files**. No separate graph canvas, no second tree or ownership model.
- **Proof:** Compare the same accepted receipts in the static guide and browser surface. Verify selection, copyable pinned links, keyboard use, and relevant test links after Back and a repo/revision switch. A missing map must leave the current navigation unchanged.
- **Overlap:** [#498](https://github.com/byronwall/srcly/pull/498) is a separate design for agent footprint and review checkpoints. Neither blocks this work. If both later touch navigation, share the existing link/location seam, not persistent review state or graph layout. Keep these milestones off that branch. At shaping time, the only other open PR was release [#497](https://github.com/byronwall/srcly/pull/497).

### Desired end state

- A measurable reason for Capabilities to be a UI entry point, or a conscious decision to keep the generated guide and recipes only.
- Links land in today’s canonical source view with revision context. Files remains the fallback.

## Open decisions and spikes

1. **Taxonomy:** Should there be one reviewed default capability map or additional audience-specific overlays? Use the same three capabilities for a new maintainer and an agent; split only if their tasks genuinely need different grouping. Default to one map and different views.
2. **Where to maintain it:** repo-owned map versus local-only editing. Test whether versioned review or lightweight local adoption matters more; start with the repo-owned file and defer editing UI.
3. **Freshness signaling:** local advisory report versus a CI warning. Establish the false-positive rate on real changes and a no-op fixture. Default to an on-demand advisory and keep any CI run non-blocking at first.

## Retire this initiative

After the last approved milestone lands, move the lasting explanation and schema guidance into the capability guide, CODE_MAP, and the user docs as appropriate. Retain the benchmark and replay under research if useful, record the measured outcome, and retire the temporary intent package under the repository’s normal process.

## Below the cut line

- Full repo-wide auto-curation, embeddings, services, editing UI, sync, and automatic LLM-proposed PRs.
- Import communities as ownership boundaries; automatically inferred maintainer intentions.
- Draftably diagrams, Planboard handoffs and agent activity filters, until a simple atlas earns its place. Later diagrams can be pinned exports from accepted capability IDs.
- Any 10M-token run until the task and drift tests show where extra research improves the map.
