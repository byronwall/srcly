# srcly public site

The landing page and user guides deploy to [GitHub Pages](https://byronwall.github.io/srcly/).
The analysis app still runs locally through `uvx srcly`.

```sh
cd site
pnpm install --frozen-lockfile
pnpm dev
pnpm build
pnpm test
```

Open the printed development URL with `/srcly/` appended.
The build writes `site/dist/`. Each guide has a complete HTML page, with page metadata and a canonical URL.
The browser adds a site search, copy buttons, and a full-size screenshot viewer.

## Content

- The landing page (`src/Landing.tsx`) is the user guide in one page: install, how to read the treemap, the views, workflows, the command line, links to the reference, and a short "How I built it".
- The Changelog page (`docs/changelog/`) is not a file in `src/docs/pages/`. `src/changelog.ts` turns the repository's `CHANGELOG.md`, which release-please writes, into a docs page when the site builds. The browser loads that text as its own chunk (`src/changelogDoc.ts`) only on the Changelog page, so no other page carries it. The prerender step writes the page to static HTML. `pages.yml` also runs when `CHANGELOG.md` changes, so each release updates the page with no manual step.
- `src/pages.ts` lists every docs page in reading order. The navigation, the search, the prerender and the agent files read it. To add a page, put its Markdown in `src/docs/pages/` and add a line there. When you rename or remove a page, add the old address to `moved`, and the build writes a redirect.
- The tables of commands, rules and metrics come from srcly. A page asks for one with a comment on its own line, such as `<!-- flags: report -->` (see `src/generated.ts`). Do not type a flag or a metric definition by hand.
- `node scripts/reference-data.mjs` writes `src/data/commands.json` and `src/data/rules.json`. Run it when a command, a flag or a rule changes. `server/tests/test_site_reference.py` fails until you do, and until each new one has a section in `cli.md` or `rules.md`.
- `node scripts/check-rule-examples.mjs [rule …]` runs srcly on each example in `rules.md`, and fails when the rule does not report it. Run it after you edit an example. It takes about 20 seconds.
- Some pages in Reference, How it works and Project are files in the repository's `docs/` folder, read when the site builds. `src/repoDocs.ts` lists them, and `src/docsSource.ts` loads each one as its own chunk. Edit the file in `docs/`, not a copy. To publish another file, add it to both. A link to another published file becomes a site link; any other relative link goes to GitHub. `docs/research`, `docs/intent` and the other working notes are not published.
- The build writes files for agents: `llms.txt` (an index), `llms-full.txt` (the guides and the reference, without the `docs/` pages), `metrics.md`, and an `index.md` beside each guide.
- The header search (`src/SiteSearch.tsx`) is on every page. It indexes each heading, metric and flag. `/` or ⌘K focuses it.
- The hero treemap recolors by complexity, commits or findings and reads out the tile under the pointer. `src/data/tree.json` holds those three values per file.
- Keep command examples in sync with `server/app/run.py`.

## Screenshots and data

`node scripts/capture.mjs [name,name… | data] [--ref <git ref>]` captures everything from a real srcly run on srcly's own source (`data` skips the screenshots).
It clones this checkout at `origin/main` (or `--ref`) to a temporary `srcly` folder, starts the API and client on free ports with a temporary cache, and writes:

- `public/screenshots/*.jpg`: the app at 1440 × 900 CSS pixels, 1.5x.
- `src/data/tree.json`: folder and file LOC and complexity, for the treemaps drawn on the page.
- `src/data/catalog.json`: the metric catalog and 2×2 presets.
- `src/data/cli.json`: real `hotspots` and `explain` output.
- `src/data/meta.json`: the source revision and totals the page cites.

It needs the server venv (`cd server && uv sync`), client `node_modules`, and Google Chrome.
A full run takes about five minutes, most of it the compare shot, which scans two revisions.
Rerun it after a release that changes the UI, and commit the screenshots and data together.

## Deploy

`.github/workflows/pages.yml` builds the site and publishes `site/dist` on every push to `main` that touches `site/`.
Pages must use **Settings › Pages › Source: GitHub Actions**. Run the workflow by hand from the Actions tab to publish without a site change.
Pull requests run `.github/workflows/site.yml`: the build and the browser checks.

## Verification

`pnpm test` runs a browser against the built site under `/srcly/`.
It checks the landing page, static guide content, local links, images, search anchors, screenshot zoom, copy feedback, and narrow screens.
Keep screenshot evidence under the repository's ignored `tmp/` directory.
