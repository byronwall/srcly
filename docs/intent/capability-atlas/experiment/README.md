# Srcly navigation atlas experiment

**Result:** keep a small curated capability graph and generate task recipes from it. Use folders as a comprehensive fallback and resolved import clusters as corroborating evidence, not as the navigation taxonomy.

Studied public Srcly main `77dc8cfb6bb26f5190ea7204a3b663216a963306`. No product source, GitHub PR, settings, or user data were changed. The prototype is offline HTML with GitHub links pinned to that revision.

## What was built

| Approach | Concrete result | Where it fits |
| --- | --- | --- |
| Folder + symbol index | 96 folder cards using the 1,681 tracked paths; named Python/TS-family declarations augment path lookup | Reliable base layer, especially for precise UI and navigation questions. It cannot explain what belongs together across the client and server. |
| Resolved import communities | Srcly's own export yielded 1,124 tracked graph files and 2,942 distinct directed internal file-to-file pairs after collapsing symbol endpoints. Louvain grouped 892 connected files into 34 groups; 232 isolated graph files were left out of clusters. | Useful to discover coupling and check a proposed grouping. No direct client/server file import edges in this export; an HTTP contract is invisible to this view. |
| Capability atlas | 13 named, overlapping capabilities, 72 distinct implementation/test paths, guides linked separately. Nothing claims ownership of unmapped files. | Best starting surface in this run. Source, test, and guide roles keep cross-folder navigation actionable. |
| Task recipes | 8 focused change guides with an entry path, guardrail, and verification command | Strongest for known jobs. It is not the source of truth and misses work not yet covered by a recipe. |

Main examples: “Review a change” spans UI, server range resolution, receipts, fixtures and tests. “Trace a value” has highlighted starting paths in three different import communities; the native import graph returns zero direct file edges between those four handpicked entry paths. That does not mean they do not interact.

## Reproducible comparison

Both top-five means at least one accepted implementation file in the first five code results **and** one accepted verification file in the first five test results, scored separately against a published answer key. One deterministic weighted lexical finder was used. All modes begin with the same paths; the existing CODE_MAP baseline adds descriptions from table rows with exact paths. The four approaches add, respectively, local declaration names, community titles and hub names, capability prose, or recipe prose. No generic full-text/grep baseline, full agent task, blind assessor, human timing or statistical significance. The 12 prompts and answers were selected by the builder; eight have a related recipe and four do not. All 12 are represented in the atlas, so these are directional known-task retrieval results, not generalization scores. The mode-specific boosts are prototype choices, not tuned through an independent study.

| Navigation surface | Both within top 5 | Code within top 5 | Test within top 5 | Recipe-covered / transfer |
| --- | ---: | ---: | ---: | --- |
| Paths only | 5/12 | 6/12 | 9/12 | 4/8 · 1/4 |
| Existing CODE_MAP | 7/12 | 9/12 | 10/12 | 5/8 · 2/4 |
| Folder + symbols | 7/12 | 8/12 | 10/12 | 4/8 · 3/4 |
| Dependency communities | 5/12 | 6/12 | 9/12 | 4/8 · 1/4 |
| Capability atlas | 11/12 | 12/12 | 11/12 | 7/8 · 4/4 |
| Task recipes | 10/12 | 10/12 | 11/12 | 8/8 · 2/4 |

The atlas did not beat other views equally on the exact first result: it had six first-place code hits, tied with CODE_MAP and recipes. Its clearest value was narrowing to usable candidates *and* proof. On the Git time-window task, the range implementation ranked fourth but the relevant test was 15th under Capabilities; the recipe gave ranks 2 and 1. For choosing what to expose by default: capability first, a small recipe index second, “related by imports” in the inspector.

## Drift exercise

Five deliberately seeded changes in disposable Git worktrees:
1. Pure range-control file rename plus updated caller: exact rename suggested as a rebind, supporting caller change marked for recheck.
2. Delete a linked changed-path test: verification went missing; no silent relink.
3. Edit the route evidence operation: Trace a value marked for recheck.
4. Unrelated root README change: no atlas edit or alert.
5. Blank line added to a watched file: **false positive** under this file-level watcher.

Next: move from path dependencies to symbol/contract/test dependencies for reviewed claims. Save curated intent and IDs separately from generated evidence; use an explicit review state per claim. Pin exports to a revision. Auto-refresh structural facts only. Propose rather than silently perform a mapping change, do not rewrite prose for changes that leave the claim intact, and periodically run unseen navigation tasks to catch an atlas that is technically valid but no longer helpful. Automatically opening a PR for every source edit would fail the whitespace control.

## Replay

This archive includes `capabilities.tsv`, `recipes.tsv`, `tasks.tsv`, `atlas.py`, `drift.py`, `render.py`, the HTML, and both result JSON files. Example from fresh public Srcly checkout with working Python, uv, node/pnpm:

```sh
git clone https://github.com/byronwall/srcly.git srcly
git -C srcly checkout 77dc8cfb6bb26f5190ea7204a3b663216a963306
# Set SRC and STUDY to absolute paths first.
(cd "$SRC" && scripts/bootstrap.sh)
(cd "$SRC/server" && uv run srcly report .. --include-dependencies --out "$STUDY/native")
uv pip install --python "$SRC/server/.venv/bin/python" networkx==3.6.1
"$SRC/server/.venv/bin/python" "$STUDY/atlas.py" "$SRC" "$STUDY/native/dependencies.json" "$STUDY/output"
"$SRC/server/.venv/bin/python" "$STUDY/drift.py" "$SRC" "$STUDY/output/atlas-results.json"
python "$STUDY/render.py" "$STUDY/output"
```

The native report completed from the pinned checkout (17.82 s analysis; report Git activity was unavailable because the source clone was shallow, not used by the mapping benchmark). The drift tests use actual staged changes, not the history counts. Relevant existing tests: 41 client and 26 engine passes. Python selected suite: 110 pass and 1 failure on path prefix in the checker fixture. The runner returned the sandbox temp-relative prefix instead of `web/tsconfig.json`; it was not a map-evaluation failure, and no code was changed to suppress it.
