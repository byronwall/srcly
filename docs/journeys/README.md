# Journeys: user flow maps

A journey map is one YAML file in this folder (or anywhere under `docs/` with top-level `surfaces:` and `transitions:`). It names an app's **surfaces** (the screens and panels a person reaches), the **transitions** between them (what they press), and **scenarios**: a named person's job walked step by step, today and as proposed, with an estimated chance that a read-in person gets each step right (see [Odds](#odds)). Srcly draws it in the Journeys view and checks it against the code it links. Schema v0 is in `docs/intent/user-flow-maps/shape-brief.md`; this page is the working loop and the rules.

Run every command from `server/` as `uv run srcly journeys <command> ..` (or `srcly journeys …` from an installed srcly, with the repo as the path). Without `--map`, a command covers every map srcly finds; pass `--map <file>` (repo-relative or absolute) to work on one.

## The loop

1. **Read:** `show --map <file>` prints the whole map as text: a headline, one row per scenario with the best path of each kind, the hardest step today, what the proposals need built, and the surfaces. `show --map <file> --scenario <id>` walks one scenario step by step; `--surface <id>` lists a surface's moves, files and the steps that stand on it. `--route <from> <to>` gives the fewest moves between two surfaces with each move's label (`--proposed` walks proposed moves too); use it to see whether a step's move exists before writing it. Add `--yaml` to print that route as a path to paste under a scenario's `paths:`, with each move's label as the step's `do`, quoted; fill in `see` and `why`. It writes no `p`: the pasted path is unscored until you take each step's `p` from [Odds](#odds). Each scenario's walk starts with a `Decision:` line: worth building, small gain or not on its own, from the best path today against the proposal, what it costs in new screens and changes (plus the screens of the proposals it uses), and which other scenarios share those screens. `--format json` gives the same facts as data (`analysis.scenarios[].decision`, `survival`, `stale_steps`, and `analysis.build[].lift`, `effort` and `value`, the points per unit of work; `analysis.build_rank` says which the list is ranked by).
2. **See what changed:** `diff --map <file>` lists, for each linked file changed since the stamp: lines added and removed, strings added and removed, **labels the map uses that are gone from the code**, the commits, and new files beside or imported by linked files that no surface links yet. `--no-hunks` leaves out the line diff.
3. **Edit the map:** change what the code changed. Add new files to a surface's `files:`, rename labels, and add or remove transitions and steps.
4. **Check:** `check` lists every problem with the YAML that fixes it, grouped by rule (a missing move is listed once with every step that needs it). It exits 1 when a linked file changed since the stamp or the map has an error; `--strict` fails on warnings too. `--verbose` lists the authoring hints.
5. **Open the view:** `show` and `check` end with `View: http://127.0.0.1:8765/?repo=…&view=journeys&jmap=…` and the command that serves it (`srcly <repo> --port 8765`). `--port` changes the port in both. Open that URL once the server is up; do not read srcly's source to build it.
6. **Stamp:** `stamp --map <file>` records each linked file's hash and the commit in `<map>.lock.json`. It refuses when files changed and the map did not: either edit the map, or say why it still holds with `--reason "…"`, which the lock keeps.

`files [paths…]` answers the other direction: which maps and surfaces link a file. The code viewer shows the same under **In journeys**.

## Rules

| Code | Severity | Means |
| --- | --- | --- |
| `unknown-surface` | error | A step, `via` or transition names a surface the map does not have. |
| `bad-odds` | error | A step's `p` is not an estimate from 0 to 1. |
| `bad-transition` | error | A transition lacks `from` or `to`. |
| `duplicate-key` | error | A map or proposal file writes one key twice in a mapping. YAML keeps only the last value. The message names both lines. |
| `bad-groups` | warning | `groups` is not a mapping of id to region title (a list, for example). No group is read, and surfaces' `group` names are not checked. |
| `unknown-page` | error | A surface's `part_of` names no other surface on the map or in the proposals it uses. The fix names the closest id. |
| `page-cycle` | error | Surfaces' `part_of` form a loop, so no surface is the page at the top. The bad `part_of` is dropped. |
| `bad-outcome` | error | A step's `outcome` is not `blocked`, `wrong-result` or `friction`. |
| `uncited-outcome` | error | A `blocked` or `wrong-result` step has no `cite`. |
| `bad-told` | error | A step's `told` is not `true`, `false` or a string that says how the person learned the move. |
| `bad-uptake` | error | A step's `uptake` is not `{aware, chooses}` with each from 0 to 1. The view and `show` drop it. |
| `hidden-without-told` | warning | A `hidden` step leaves `told` out, and its odds turn on whether the person was told. |
| `bad-hidden` | warning | A step's `hidden` is not `shortcut`, `hover`, `drag`, `right-click` or `unmarked`. |
| `test-not-found` | warning | An expectation's `test` names a file that is not in the repo, or a test name that is not in that file. |
| `fixture-not-found` | warning | An expectation's `fixture` is not a file or folder in the repo. |
| `cite-not-found` | warning | A step's `cite` names a file that is not in the repo, or a symbol that is not in that file. The fix names the closest declaration. |
| `unknown-via` | warning | A step's `via` names a move label that no move into its surface has. The message names the scenario, path and step, and lists the labels the step could name. The view draws the step as a missing move. |
| `missing-move` | warning | A path moves between two surfaces with no transition for that move, and no global surface leads there. |
| `unknown-field` | warning | A field the schema does not have, with the field it most likely meant (`sees` → `see`). |
| `today-on-proposed` | warning | A path that works today stands on a surface that does not exist yet. |
| `bad-effort` | warning | A surface's `effort` is not S, M, L or XL. |
| `unknown-verb`, `unknown-group`, `unknown-capability` | warning | A name the map or `docs/capabilities` does not declare (a surface's `capabilities`, or a proposal's `touches`). |
| `label-not-found` | warning | A move's label is not a string (a string literal or JSX text) in the files of the surface it is pressed on, or a control is not one in its own surface's files. It matches whole words with their case. A label in lower case ("a game row"), a gesture ("Double-click a file", "Press /") and a surface whose files are not in the repo are not checked; a menu path ("Folder menu › Browse") checks its last item. The fix names the closest string in the files. |
| `lost-label` | warning | A label the map uses was in a linked file at the stamp and is gone now. The fix lists every place the map uses it. |
| `unlinked-new-file` | warning | A file added since the stamp, beside a surface's files or imported by one, that no surface links. |
| `duplicate-surface` | error | A proposal adds a screen whose id is already on the map or in another proposal. |
| `bad-proposal`, `bad-yaml` | error | A proposal file is not valid YAML, or its `surfaces` or `paths` are not the shape a proposal has. |
| `unknown-scenario` | warning | A proposal's `paths` name a scenario the map does not have. |
| `uses-cycle` | error | Proposals' `uses` form a cycle (a proposal that uses itself too), so none of them can be built first. The message names the cycle. Build order marks its members as in the cycle, and a proposal that only uses one as waiting on it. |
| `shared-work` | error | Two proposals list the same `work` id and neither uses the other, so its cost would count twice. |
| `unknown-proposal` | warning | A proposal `uses` another proposal this map does not have. |
| `unknown-concept` | warning | A proposal's `concepts` names a symbol srcly's symbol index does not declare. The fix names the closest one. |
| `footprint-root` | warning | A proposal names `touches` or `concepts` in a map read from a folder below the Git root. They are measured only on the repository root; run srcly there. |
| `ambiguous-concept` | warning | A bare concept name matches several declarations; all are measured. Name one as `<file>::<symbol>`. |
| `gap-name` | warning | A scenario's `gaps` or a proposal's `closes` names a gap the map's `gaps` do not list (often an unquoted comma that split one title in two). The fix names the closest title. |
| `inline-proposal` | hint | The map holds proposed screens, moves or paths inline. They load as one proposal, "In the map"; move them into a proposal file. |
| `bad-user` | warning | A path's `user` is not `regular` or `power`. |
| `bad-viewport`, `unknown-pane`, `unknown-state` | error | The `viewport` block has a value of the wrong shape, or names a pane or a state it does not list. See [A whole viewport](#a-whole-viewport). |
| `viewport-unsaid`, `state-unreached`, `state-without-shot`, `state-without-click`, `meant-unused`, `no-power-walk` | hint | On a map with a `viewport` block: a fact a viewport finding needs is not on the map; no action leads to a state; a state has no screenshot; a state does not say where the move into it lands; a `meant` explains a finding that is gone; scenarios no power user walks. |
| `lonely-surface`, `proposed-step-no-adds`, `odds-without-why`, `screen-without-effort` | hint | Authoring advice; counted, listed with `--verbose`. |

A problem that only one proposal causes is checked against today and carries that proposal's id: `check` prints it as `[<proposal>] …`, and the view opens it with that proposal picked.

## Writing a map that checks clean

- **Global surfaces.** A surface on every screen (a sidebar, an ask box, a top bar) gets `global: true`. A step may then move to it from anywhere, and on to anything it leads to, with no transition from every page. This is an optional addition to schema v0. It is a shorthand, so `--route` may cross one from a screen it does not sit on (a first-run screen); check a route that does.
- **`via`.** A step that goes through a surface first (the sidebar, then a concept) lists it: `via: [sidebar]`. The move starts there, not at the last step's surface. When two moves join the same surfaces, `via: <label>` picks one by its label (`via: Quick view`). The step walks that move in the view and in `unused_moves`; a label no move has is `unknown-via`.
- **Odds are estimates.** Give every `p` a `why`, and take `p` from the table in [Odds](#odds). A path's odds are the product of its steps; the view and `show` label them as estimates. A path with a step left without `p` is **unscored**: it has no odds, its funnel is unknown from that step on, and `show` and the view name the step that needs an estimate. A comparison shows the best scored path of each kind and names the unscored paths beside it. A `blocked` or `wrong-result` step still makes the path not possible or wrong.
- **Outcomes say why a step fails when odds cannot.** Odds measure finding the control. A step the app cannot do at all gets `outcome: blocked`; a step it does with a wrong result gets `outcome: wrong-result`; `outcome: friction` marks a step that is only hard. A blocked or wrong-result step must `cite` the code that breaks it, as `file::symbol` (a declaration, or a name used in the file) or a list of them; `check` resolves each one. A path with such a step gets nobody to the expected result: `show` and the view say "not possible" or "wrong result", not a percentage, and the headline counts the scenarios by outcome ("Today, of 4 scenarios: 3 not possible, 1 works at even odds or better"). A path with both kinds is not possible.

  ```yaml
  - {at: schedule, verbs: [Click], do: Generate, p: 0.3, why: "Counts fall minutes.", outcome: wrong-result, cite: "app/src/lib/store-schedule-actions.ts::earlierGameIds"}
  ```
- **Verbs** come from the map's own `verbs:` list (`show --route … --yaml` prints it at the top). A verb not in the list is an `unknown-verb` warning.
- **Proposed screens** are surfaces with `status: proposed`, in whichever `group` they would live in once built. A proposed step on a screen that exists today says what it changes in `adds`. Give each proposed screen an `effort` size, `effort: M` or `effort: {size: L, reason: "<what makes it that big>"}`: S is one unit of work, M two, L four, XL eight. Once every screen in the build list has a size, the list ranks by points per unit of work, not by points alone; until then it ranks by points and names the screens that still need a size. Sizes are estimates, like `p`.
- **A page with parts.** When one page holds several parts a person uses in turn (a resume preview, a match list, a fit check), give each part its own surface with `part_of: <page id>`, its own `controls` and its own `effort`. The page stays a surface: moves land on it ("Open Job Hunt"), and a step can stand on it. The graph draws the page as a frame in its group, the page's box first and its parts below it in the map's order; a click on the frame picks the page. A part with no `group` takes its page's. A move between the page and a part, or between two parts of one page, stays on the page: it needs no transition, and the view says "on the same page". A move from another screen into a part does need one, or a step on the page first (`via: [page]`). A proposal's part may name a page on the map or in a proposal it `uses`. The build list rolls the parts up under their page: each part's points and size, and the page's total in units, in `show` and in Build. A new page is needed by every scenario that needs one of its parts, so its size counts in their cost. A part names the page, never the other way.

  ```yaml
  surfaces:
    p_web: {title: My matches, group: app, status: proposed, effort: S}
    p_web_fit: {title: Fit check, part_of: p_web, status: proposed, effort: M, controls: ["Paste an employer link", "Duty beside its source quote"]}
  ```
- **Proposed paths say what they need.** Each proposed step gets `adds:` (what must be built), or `adds: Exists today` when nothing is needed. New screens are surfaces with `status: proposed`; moves to them are transitions with `status: proposed`.
- **Labels are what the screen says.** Write a move's label and a control as the code writes them (`All in`, not `Mark all in`), so `check` can find them. When the map describes a control instead of naming it, write it in lower case: `a game row`, `the Active switch`.
- **Link the files that draw each surface.** That is what freshness checks. A map that links no files is shown as "Not linked to code" and never goes stale.

## Odds

`p` is the estimated chance that a **read-in person** picks right at that step: someone who uses the app regularly and has been told about each feature once, judged on what the screen offers. That is who uses an app most of the time, so `p` means the same on every path, today's and proposed. A `blocked` or `wrong-result` step still makes its path "not possible" or "wrong result", whatever its `p`.

No published table maps a kind of step to a success rate. This table is a prior from the research in the `user-flow-map` skill's [references/odds.md](https://github.com/byronwall/.agents/blob/main/skills/user-flow-map/references/odds.md). A first-click or tree test on real people beats it: use its figure, and name the test in `why`.

| Kind of step | `p` | Range |
| --- | --- | --- |
| Type a name into a visible box and pick the suggestion | 0.95 | 0.90–0.97 |
| Click a visible control labelled in the person's own words | 0.95 | 0.90–0.97 |
| Click a control in a side column, a menu, or a secondary button | 0.85 | 0.75–0.90 |
| Click a control whose label is not in the person's words | 0.65 | 0.50–0.75 |
| Reach a target that may sit below the fold | 0.85 | 0.70–0.90 |
| Click a visible mark that opens something, told about once | 0.85 | extrapolated |
| A keyboard shortcut the person knows | 0.9 | 0.85–0.95 |
| A keyboard shortcut never shown, with no hint | 0.2 | 0.05–0.40 |
| Hover, right-click, drag or an unmarked value, done before | 0.7 | 0.40–0.75 |
| Hover, right-click, drag or an unmarked value, never shown | 0.4 | 0.40–0.75, bottom |
| Pick one of many rows the screen does not mark | 0.4 or less | none |
| Ask the in-app agent in their own words | 0.9 | extrapolated |
| The agent's answer is right | from an eval of several runs | none |
| Read a labelled value | 0.97 | 0.95–0.99 |
| Interpret a trace, ranked list or breakdown | 0.85 | 0.70–0.90 |
| Tally more than five rows by hand | 0.05 or less | none |

- **A hidden move's odds turn on one fact: was the person told?** Mark a move the screen gives no sign of with `hidden:` and its kind (`shortcut`, `hover`, `drag`, `right-click`, `unmarked`). Say with `told:` how the person learned it (`"⌘K hint in the search box"`, `"onboarding tour"`), `true`, or `false` when nothing tells them. A known shortcut is about 0.9; one never shown is about 0.2. `check` warns `hidden-without-told` when a hidden step leaves `told` out.
- **Told means a hint the person meets while doing this step:** on the control, beside it, or in the plan's teaching. A tooltip on a different control, or a docs page, does not count: write `told: false` and say in `why` where the hint is.
- **A proposed feature is told only if the plan tells people:** a hint on screen, an onboarding step, training. Name it in the step's `adds`, so it lands on the build list. A shortcut a proposal designs is as untold as one the app shipped years ago.
- **The same control scores the same on every path**, unless the screen around it changed. Then `why` says what changed.
- **Read a path's product as a floor for one try, and compare paths, not absolute figures.** Steps are not independent: about 87% of people finish after a right first click, against about 46% after a wrong one (first-click studies, on websites). The product ignores that recovery.

### A power user's walk

A job can be walked twice: once for a regular user, and once for a power user who knows the shortcuts. Mark the second path `user: power`, today's and proposed alike. Score it by the same table, where a shortcut the person knows is 0.9.

- The scorecard, the lift and the points read regular paths only. A power path changes none of them.
- `show` and the view compare the power paths apart, on odds and on steps: `Power user: 77% in 5 steps today (…) → 86% in 2 steps proposed (…)`. A side with no power path uses the best regular one.
- A proposal is better for a power user when it adds 15 points, or takes fewer steps at odds that are no worse. When it does not lift regular users, the decision reads "For power users only".

### Moving to a new feature

Whether people move to a new feature after it ships is its own figure, not part of `p`: P(aware) × P(chooses it over the way they already know). Training or a launch push raises it. Give a step `uptake`:

```yaml
- at: p_find
  verbs: [Type]
  do: Acme into Cmd-K
  p: 0.9
  why: A known shortcut, once the hint has shown it.
  adds: "Find anything, with a ⌘K hint in the search box"
  hidden: shortcut
  told: "⌘K hint in the search box"
  uptake: {aware: 0.5, chooses: 0.6, source: estimate}   # or source: the launch events it was measured from
```

A path whose steps carry `uptake` shows two more figures: the share who take it right after launch (the product of its steps' `aware × chooses`), and the share who take it and land (that times the path's odds). `show` prints them on the path's line (for the one step above, alone on a path: "after launch 30% take it, 27% take it and land (estimates)"), and the view under the path's odds. They read as estimates unless every `source` names launch events. `hidden`, `told` and `uptake` are optional: a map without them loads, checks and draws as before.

A step with `check: true` is an observer's checkpoint: a test or a reviewer confirms the result, and the person does nothing. It shows in the walkthrough with a check tag, it needs no `p`, and it never changes the path's odds or funnel. A step the person must do (a confirm button) stays an ordinary scored step. `show --scenario` prints the scenario's `expect` once, above the paths, since every path ends there.

An `expect` entry can name the test that observes it, `test: <file>::<name>`, and the fixture it runs with, `fixture: <path>`. `check` resolves both like a cite and never runs the test. After a test runs, write its result with `srcly journeys record --map <map> --scenario <id> --expect <n> --result pass|fail` (`n` counts from 1). The command writes `<map>.results.json` beside the map: the result, the commit checked out, and the test file's hash. `show --scenario`, `--format json` (`expect[].evidence`) and the view's Expected section then show one of four states: passes, fails, stale (recorded at another commit, with uncommitted changes to files other than the map's own, or the test or fixture changed since), or no result recorded. A recorded result never changes the odds.

## A complete scenario

```yaml
scenarios:
  - id: find_worst_function
    title: Find the most complex file and read its worst function
    who: A developer in week one on an unfamiliar repo
    question: Which file is the most complex, and which function in it is the worst?
    expect:
      - {value: The top file by complexity and its worst function, where: Explorer › Hot Spots, first row}
    paths:
      - name: Click through today
        kind: click
        steps:
          - at: explorer
            verbs: [Click]
            do: the Hot Spots tab
            see: Files ranked by complexity, worst first
            p: 0.8
            why: The tab sits beside Tree, but the explorer opens on Tree.
          - at: code
            verbs: [Click]
            do: "the small 'in <function>' link under the top row"
            p: 0.6
            why: A row click only selects; the link is small muted text.
      - name: Open on click (proposed)
        kind: proposed
        steps:
          - {at: explorer, verbs: [Click], do: the Hot Spots tab, p: 0.8, why: Unchanged., adds: Exists today}
          - {at: code, verbs: [Click], do: the top row, p: 0.9, why: The row opens the function., adds: "A row click opens the code at its worst function"}
    wrong_turns:
      - {at: explorer, turn: "Clicks the top row, expecting the code to open", cost: The treemap zooms instead}
```

Quote a value that holds a colon, starts with a quote, or has a comma inside `{ }` or `[ ]`: unquoted, YAML splits it, and `check` names the stray piece. Write titles (`closes`, `uses`, gap names) as block lists (`- item` per line); a title with a comma in a `[ ]` list becomes two names.

## Proposals

The map file holds today only: the screens that exist, the moves between them, and the paths people walk now. Each proposed change is its own file in a folder named after the map, beside it: `docs/journeys/srcly-ui.yaml` keeps its proposals in `docs/journeys/srcly-ui/*.yaml`. A file is a proposal when it has a top-level `proposal:` line.

```yaml
proposal: Worst functions in Compare       # the title the picker and the Proposals page show
summary: One sentence on what changes for the person.
closes:                                    # titles from the map's gaps, one per line, each as the map writes it
  - No function-level view of a change
uses: [example-base]                     # optional: other proposals whose screens and moves this one stands on
touches: [compare-view]                    # optional: capability IDs whose code the change opens
concepts: [server/app/services/compare/metrics.py::delta]   # optional: declarations the change reshapes
surfaces:                                  # new screens; each is proposed, so status is implied
  p_fn_regressions:
    title: Worst functions
    group: compare
    effort: {size: M, reason: "one ranked table over data Compare already has"}
transitions:                               # new moves, proposed
  - {from: compare, to: p_fn_regressions, label: Worst functions}
paths:                                     # keyed by scenario id: one path, or a list of paths
  review_pr:
    name: Worst functions first
    steps:
      - {at: compare, verbs: [click], do: "…", p: 0.9, why: "…"}
```

- **Each proposal is read against today on its own.** The picker in the toolbar (`jprop` in the URL, `--proposal` on `show`) offers Today, each proposal, and All. The scorecard, verdicts, graph and Build view all follow the pick. All takes every proposal's screens and moves; each scenario keeps the path of the proposal that does best for it.
- **`uses`** brings in another proposal's screens and moves, not its paths, and its cost: a proposal's cost counts every new screen of its own and of every proposal it uses, directly or through another, whether or not its paths stand on them. Points a unit divide by that whole cost, so a cheap proposal on top of a large base reads as what it costs.
- **`work`** sizes work that adds no screen, such as a worker, an endpoint or a migration: `work: [{id: retry-worker, title: Renewal retry worker, effort: M}]`. Its units count with the screens', and an item with no `effort` leaves points a unit open, like a screen with no size. A proposal that `uses` the item's proposal counts it once, however many branches of `uses` reach it. Put shared work in the proposal the others use: the same `id` in two proposals where neither uses the other is a `shared-work` error, because the item would be paid twice. `show` lists the items under the proposal (`work:`), and Build and Proposals show each with its size.
- **Measured size.** A proposal's screen sizes are guesses; the cost often sits in the data model, the server or a fixed constant. `touches: [<capability id>]` and `concepts: [<file>::<symbol>]` name that code, and srcly measures it with `srcly capabilities footprint` (docs/capabilities.md › Footprint): the code files it reaches, their LOC, the tests to run and the capabilities that claim them. `show` prints it under the proposal (`measured:`, and `measured with <used>:` for the union with what it uses, each file counted once), and the Build view states it under the headline and lists each concept and capability under **Code it changes**. It does not change the units or points a unit, which stay the screens' sizes. `show --format json` has each proposal's row (`proposals[].measured`) and the `build_order`. An open view reloads when the code changes, not only the map: for a map whose proposals name code, the version token covers every source file, every `tsconfig` and `jsconfig`, and `docs/capabilities`.
- **Build order.** With All picked, `show` and the Build view list the proposals in the order they can be built: each after the proposals it uses, with its own screens' sizes and the running total of units. Proposals whose `uses` form a cycle come last, marked. When proposals name code, each step also shows the files and LOC it reaches and the files every step so far reaches together. In JSON, a step before any measured proposal has `null` reach, never 0.
- **The Proposals page** (Compare proposals… in the picker, `jmode=proposals`) puts every proposal on one row: what it closes, the scenarios it lifts and by how much, its new screens, points, units of work and points a unit. A row picks that proposal; a scenario chip opens that scenario with it.
- **Older maps** that keep proposed screens and paths inline still load: those items become one proposal, "In the map", and `check` gives an `inline-proposal` hint with the folder to move them to.
- `check` reads every proposal file. `version` covers them, so the view reloads when one changes.

## A whole viewport

A step stands on one surface, so a map reads as if the page changes at each click. In a dense app the shell stays: a sidebar, a main view, an inspector and overlays are on screen together, and a click changes some of them. The optional `viewport:` block describes the whole window. Use it for a working app with several panes. A page-by-page app needs none of it, and a map without the block gets no new rule, hint or button.

```yaml
viewport:
  window: 1440x900                         # optional: the size the screenshots were taken at
  panes:                                   # id → title and place: left, main, right, top, bottom or over (an overlay)
    side: {title: Sidebar, at: left}
    main: {title: Main view, at: main}
    over: {title: Overlay, at: over}
  states:                                  # the first is where the app opens
    grid: {title: Grid, shows: {side: tree, main: grid}, pick: null, shot: shots/grid.png}
    picked: {title: Folder picked, from: grid, click: [120, 340], pick: a folder, about: {side: a folder, main: a folder}}
    chart: {title: Chart, from: grid, shows: {main: chart}}
  actions:
    - {in: tree, when: [grid, picked], object: a folder, do: click, does: Picks it, to: picked, back: Esc}
    - {in: tree, when: [chart], object: a folder, do: click, does: Goes into it, to: chart, back: Back}
    - {in: grid, object: a folder, do: right-click, does: Opens its menu, back: Esc, hint: false}
    - {in: tree, object: a folder, do: right-click, does: nothing}
  examples:                                # optional: object → one real value, shown beside its heading in Controls
    a folder: src/viz
```

- **A state inherits.** `from` names the state it comes from, and the state lists only what changed. `shows` maps a pane to a surface; `null` empties the pane.
- **`click: [x, y]`** is where the move into the state lands, in pixels of the window it comes from, at the `window` size. srcly draws it as a ring on that window's screenshot, beside the screenshot after. Record it when you take the screenshot; a state without it says so in words, and no ring is guessed. A screenshot that is not the window's shape (a crop) gets words too: a resized one is fine. A key needs none.
- **`pick`** is what the person has picked, or `null` for nothing. Say it on the first state; the states that come from it inherit it. **`about`** says what each pane marks as picked: the same words when it marks the pick, other words when it shows something else, `null` when it marks nothing. A pane that shows the same pick in its own words, such as a filter bar that says "10 to 20" for two picked bars, says so with `{pick: 10 to 20}`. A new `pick` clears what the parent state said, so say `about` again.
- **Several panes can be `at: main`**: a dashboard has one for each chart. **An overlay sits on top**: a state that only fills an `over` pane keeps the panes and the pick beneath it, so opening it loses nothing. What the overlay says it shows (`about`) is still compared with the rest.
- **An action** is one gesture (`click`, `double-click`, `right-click`, `hover`, `drag`, `type`, `scroll`, or `key <name>`) on one `object` in one surface. Leave `in` out for a key that works anywhere. Without `when`, it works in every state that shows its surface with no overlay over it. Write `object:`, never `on:`, which YAML reads as `true`.
- **Facts about an action:** `back` (what takes the person back, or `none`), `hint` (where the screen says the action exists, or `false`), `uses_pick`, `results` (when one control can do several things) with `tells` (what shows which one, or `false`), `cite` (`file::symbol`), and `code` (the handler, see [Gestures in the code](#gestures-in-the-code)).
- **`examples`** names one real value for an object, such as `a folder: src/viz`. Controls shows it beside the object's heading. Without it, Controls shows the picks that the object's gestures set, when there are any.
- **`does: nothing`** records a gesture you tried that did nothing. That is a fact. A gesture the map leaves out is not.

### Gestures in the code

`srcly journeys gestures --map <map>` reads the event handlers of a React or Solid app in TypeScript. For each component in the map's surfaces it lists each gesture, what it writes and under which conditions. A `+` marks one that is not on the map, and for each action with no link it says which components could draw it. The surfaces that have no viewport action are only counted. `--surface` and `--component` narrow the list, `--all` adds those surfaces, hover, move and change, and `--format json` gives every field. Leave `--map` out to list a repo with no map.

Link an action to its handler with `code`:

```yaml
    - {in: tree, object: a folder, do: cmd-click, does: Opens its code, back: Esc, code: "src/Row.tsx::Row"}
```

- **The link is `<file>::<Component>`**, the component that puts the handler on an element. The gesture comes from `do`. When the component has several handlers for that gesture, all of them count; add `::<handler>` to name one (`src/Row.tsx::Row::openRow`).
- **`stamp` records a fingerprint** of what the handler runs for that gesture: its branches for that key or modifier, and the functions and constants it reaches in any file.
- **`check` names the gestures that changed**, grouped by the function that changed them. A changed gesture fails the check even when no linked file changed. A rename, a comment or a type changes no gesture. The file rule stays for surfaces and steps.
- **The list is read from code, not seen in the app.** A gesture that is not listed is unknown, so leave it out or try it; never write `does: nothing` from the list. It cannot see focus, layout or what moves under the pointer.
- **What a fingerprint does not follow:** a plain value that a parent passes in a prop, a list that a call computes, JSON data, whether the element is drawn at all, and an effect that runs because the gesture changed a state. A change only there leaves the gesture `current`; the file rule still marks the file. A handler in a spread (`{...props}`) or behind a custom hook's own key handling is not listed, so a link to it is `code-not-found`.
- The links need the data-flow engine (Node 18+). Without it, `check` says that they were not compared and uses the file rule.

Every field is something a screenshot or the code can prove wrong. Do not write what a person would think or expect. `show --viewport` works out the rest:

| Finding | Means |
| --- | --- |
| `pick-not-marked` | Something is picked and nothing in the main view marks it. |
| `panes-disagree` | Two panes on screen together show different things as picked. |
| `pick-lost` | An action changes the view and drops the pick. |
| `two-results` | One gesture on one object in one pane does different things in different states. |
| `panes-differ` | One gesture on one object does different things in different panes: a second click adds in the bars and replaces in the next chart. One finding for the gesture, with every pane's answer. |
| `unclear-result` | One control can do several things and nothing tells which. |
| `no-way-back` | Nothing takes the person back. |
| `one-pane-only` | A gesture works on an object in one pane and does nothing on it in another pane beside it. A context menu often belongs there. |
| `unhinted` | Nothing on screen says the action exists. One finding for each gesture, naming every object and pane it works on. |
| `pick-ignored` | An action starts with something picked and does not use it. A command palette that ignores the selection is the usual case. |

- **A missing fact is never a finding.** It is listed under NOT SAID, for you to look up in the app.
- **Several routes to one result are never a finding.** They are listed under ROUTES with facts: how many states each works in, whether the screen hints at it, whether it uses the pick, and whether its gesture has one meaning. No rule says that a control is not needed because another one could do its job.
- **Close an intended finding** with a reason on the state or the action: `meant: {pick-lost: "Changes reads a commit range, not a folder."}`. It moves to the intended list. The reason closes only what that state or action does; the same fault elsewhere stays open.
- Findings never change a path's odds, and they never fail `check`.

`show --viewport` also reads the block two more ways, and neither adds a finding:

- **CHANGES** groups the open findings by the one change that would close them, most findings first and missing hints last. In the view, **Copy as a task** gives the change with its findings, screenshots, code and done condition.
- **CONTROLS** lays out one gesture on one object across every pane that shows the object. A row that changes its answer, or says `nothing` beside a pane where it works, is where a context menu or a key belongs. **`?` marks a combination nobody has tried.** Try each one in the app, then add what it does (`does: nothing` when nothing happens). An object that a pane shows but no action names stays off the grid, so name at least one action for it.

The Journeys view gains **States** and **Controls** for such a map. A pane keeps one column in both, a picked value keeps one color, and a window keeps one number.

- **States** shows every window as its screenshot. A box goes around what changed since the window it opens from; there is no box when nearly all of it is new. Pick a window to see the move into it: the window before, with the parts about to change dashed and the click ringed, the gesture, then the window after. Point at a window to mark the way to it and where it leads. Under it: what each pane marks, the way in (`2 →` and the gesture) and the way back (`↩`). A window whose panes disagree is wider and lists each answer. A state without a `shot` is drawn as its panes.
- **Controls** gives each gesture a row, under its object's heading, which stays in view while its rows scroll. **A letter is a result**, so two letters in a row are one gesture with two meanings. A line over the board says which finding is open and how to close it. `×` does nothing, and `?` was not tried.
- The panel beside them lists the changes that close the findings, worst first. Pick a finding to see its results and screenshots in order (`j` and `k` step through them), or a window to see everything a person can do there.

## The lock

`<map>.lock.json` sits beside the map: the map's hash, the hash of each file a surface links or a step cites, the hash of each proposal file, the stamp time, the commit, the reason when one was given, and for each `code` link the fingerprint of its gesture with the hash of each function it reaches. A change to cited code marks the citing step stale; adding, editing or removing a proposal counts as editing the map. A lock from before proposals and cited code were stamped needs review until it is stamped again. Commit it with the map. `check` compares hashes, so a stamp is only as old as the last review; `diff` uses the commit for its line diff.
