---
name: srcly-journeys
description: Draft or update a repo's user flow map (docs/journeys/*.yaml) with Srcly, keep it passing `srcly journeys check`, and open it in the Journeys view. Use when asked to map a product's user flows, screens or journeys, write scenarios, propose changes and score them, or fix a failing journeys check after a code change. Pair with srcly-capabilities when the repo also needs a capabilities map.
---

# Srcly journeys

A journeys map names an app's **surfaces** (screens and panels), the **moves** between them, and **scenarios**: a named person's job walked step by step, today and as proposed, with an estimate of the chance that a read-in person gets each step right. Srcly checks it against the code it links and draws it in the Journeys view. The schema, the rules table and a full example are in Srcly's `docs/journeys/README.md`. Read it first.

Every command is `srcly journeys <command> <repo> --map docs/journeys/<file>.yaml` (`uvx srcly journeys …` without an install). `show` and `check` end with the view URL.

## The loop

### 1. Read the repo's own words

Read `README.md`, `docs/`, and any flow docs or diagrams (`docs/flows`, `docs/diagrams`). Reuse their names for screens and jobs. The person who reads the map will look for those words.

### 2. Derive the surfaces from the routes

Each route file or page is a surface, so list the routes folder first, not the components. Add a panel, dialog or tab as its own surface only when a person would name it ("the roster", "game mode"). A bar on every screen (sidebar, ask box) is one surface with `global: true`.

Link the files that draw each surface with `files:`; freshness is checked against them. A label or control must be a string in those files.

### 3. Write the moves from the code, not from memory

Write a move's label as the code writes it (`All in`, not `Mark all in`). Take it from the JSX or the link. `check` warns `label-not-found` for a label no linked file contains. When the map describes a control instead of naming it, write it in lower case (`a game row`).

Before you write a path, print the route:

```bash
srcly journeys show . --map docs/journeys/app.yaml --route home roster --yaml
```

It lists the fewest moves between two surfaces, with each label as the step's `do`. Paste it under the scenario's `paths:` and fill in `see`, `p` and `why`. A step whose move does not exist is `missing-move`: add the transition, or the path is wrong.

### 4. Mark a step the app cannot do

Odds measure finding a control. They cannot say "the button exists and gives the wrong answer", or "nothing does this". Mark such a step with `outcome` and `cite`:

```yaml
- at: schedule
  verbs:
    - Click
  do: Generate
  p: 0.3
  why: Counts fall minutes.
  outcome: wrong-result
  cite: app/src/lib/store-schedule-actions.ts::earlierGameIds
```

`blocked` is a step the app cannot do at all. `wrong-result` is a step it does with a wrong result. `friction` is a step that is only hard. A blocked or wrong-result step must `cite` the code that breaks it (`file::symbol`), and `check` resolves the cite. Read the code to find the cite. Do not guess one.

### 5. Score each step for a read-in person

`p` is the chance that a **read-in person** picks right: someone who uses the app regularly and has been told about each feature once. Score today's paths and proposed paths the same way. A proposal scored by someone who has read it, against today's paths scored cold, makes every proposal look better than it is.

- Take each `p` from the odds table in Srcly's `docs/journeys/README.md` ("Odds"). Name the row, or the test that beat it, in `why`.
- Give the same control the same `p` on every path. When the screen around it changed, say what changed in `why`.
- Mark a move the screen gives no sign of with `hidden:` (`shortcut`, `hover`, `drag`, `right-click`, `unmarked`) and `told:` (how the person learned it, `true`, or `false`). A shortcut nothing shows is about 0.2, not 0.9. `check` warns `hidden-without-told` when `told` is missing. Count a hint as told only when the person meets it while doing the step; a tooltip on another control is not one.
- A proposed feature is told only if the proposal tells people: a hint on screen, an onboarding step, training. Put that in the step's `adds`, so it lands on the build list.
- Keep uptake out of `p`. For a new feature, give the step `uptake: {aware: 0.4, chooses: 0.5, source: estimate}`. `show` and the view then print the share who take the path right after launch, and the share who take it and land. Set `source` to the launch events only when the figures come from them.
- Read a path's product as a floor for one try, and compare paths, not absolute figures.

```yaml
- at: code
  verbs: [Click]
  do: the top row to select it, then Shift-Enter
  p: 0.3
  why: A shortcut nothing on the row shows; its only hint is a tooltip on another control.
  hidden: shortcut
  told: "the 'in <function>' link's tooltip names Shift+Enter"
```

### 6. The "data forces the break" pass

Before you write proposals, read the data model. List the top-level store or schema fields that the request makes plural: a `team` that must become many teams, a `season` that is one fixed record, a coach that is one id on the account. List the fixed constants: a number of positions, quarters or colors that the new case may not fit. Each one is a place where a job breaks even when every screen is fine. Write a scenario for it, and cite the field or constant on the step that breaks.

Write one scenario for each lifecycle event the request touches: create, roll over, archive, share.

### 7. Write a scenario that no proposal wins

At least one scenario must stay hard or blocked after every proposal. If every scenario improves, the map describes the proposals and not the product. Say in the scenario's `why` what the proposals leave out.

### 8. Write proposals as separate files

One file per proposal in `docs/journeys/<map>/`, with `proposal:`, `summary:`, `closes:`, `uses:`, new `surfaces` with `effort`, new `transitions` and `paths`. A proposal that stands on another says so in `uses:`; its cost then counts the used proposal's screens. Size the work where it is, not only the screens: name the server, migration and data-model work in `summary` and in `effort.reason`.

### 9. Write YAML that parses

- Write every list of paths, titles or names as a block list (`- item` on its own line). Never put a path or a title inside `[ ]`: an unquoted `[`, `]`, `{` or comma ends the item. `closes: [One roster, one team]` is two gap names.
- Quote a value that holds a colon or a comma, or starts with a quote.
- Short single-word lists such as `verbs: [Click]` are fine.

### 10. Check, then stamp

```bash
srcly journeys check . --map docs/journeys/app.yaml --verbose
```

Fix every error and every warning. Stop when there are no warnings, or when each remaining warning is named in your report with the reason you left it. Read the hints too (`--verbose`): `odds-without-why`, `proposed-step-no-adds` and `screen-without-effort` are advice the reader needs. A map that passes with warnings you did not read is not done.

Then record the review:

```bash
srcly journeys stamp . --map docs/journeys/app.yaml
```

### 11. Open the view

`show` and `check` print the URL and the command that serves it:

```
View: http://127.0.0.1:8765/?repo=/path/to/repo&view=journeys&jmap=docs/journeys/app.yaml
  serve it: srcly /path/to/repo --port 8765
```

Start the server with that command (in the background), open the URL, and read the page text. Check that every scenario shows its paths and that no title is split in two. A check can pass while a title is split.

## Report

Say what the map claims and what it guesses. Odds written from source code are estimates, not measurements: say so. List the hidden steps and what each person was told. List the warnings you left and why, the scenario no proposal wins, and each blocked or wrong-result step with its cite.

## After a code change

```bash
srcly journeys diff . --map docs/journeys/app.yaml     # linked files that changed, labels now gone, new files
srcly journeys check . --map docs/journeys/app.yaml
```

Edit the map to match the code, then stamp. `stamp --reason "…"` records why a map still holds when linked files changed and the map did not.
