# Screenshot assets

`site/scripts/capture.mjs` writes every JPEG here from a real local srcly run. Rerun it rather than editing an image. The README at the repository root and the site both use these files.

The current set is srcly scanning a clone of its own repository at `6aa2b944` (2026-12-26). The symbols and data-flow shots use the checked-in `engine/examples/symbol-graph` fixture. The capture runs `pnpm install` in the clone first, so the tsc and eslint checks run as they do on a set-up repository. The Findings shot still says "25 not checked": srcly runs at most 6 `tsc` projects per scan, and its own repository has about 18 example `tsconfig.json` files. No private repository data appears in these images.

Each JPEG is 2160 × 1350 pixels: a 1440 × 900 viewport at 1.5x, quality 82.

- `treemap.jpg`: the whole repository, sized by LOC and colored by maximum complexity under the calm color plan, with the inspector open on the root.
- `hotspots.jpg`: Hot Spots ranking files by complexity beside the treemap.
- `quadrant.jpg`: the Activity 2×2, with the Hot mess quadrant selected.
- `code-inspector.jpg`: `client/src/viz/deps/viewModel.ts`, opened on `buildViewModel`, the repository's most complex function.
- `graph.jpg`: the import graph around `client/src/viz/treemap`.
- `compare.jpg`: compare mode for commit `5a8a9c38` (symbols dead and hub overlays).
- `symbols.jpg`: Symbols mode centered on `NotePage`.
- `changes.jpg`: the Changes view over the 30 commits before the captured revision, with `BodyWalker.expr_Call` selected.
- `data-flow.jpg`: the `/notes/[id]` trace from `NotePage`, with where it stops.
- `flows.jpg`: the Flows grid, entry functions against the files their call trees reach.
- `findings.jpg`: the Findings view: rules grouped Bug, Dead and Style, ranked rows with full messages, and the tree beside them.
- `journeys.jpg`: the Journeys view of `docs/journeys/srcly-ui.yaml`, drawn as a graph of screens in page frames.
