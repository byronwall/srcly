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

Walk a job twice when the app has shortcuts, a context menu or a command palette. Give the second path `user: power` and score a shortcut the person knows at 0.9. Srcly compares power paths apart, so a power path never lifts the regular figures. Rules: "A power user's walk" in the README.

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

### 10. For a dense app that runs, describe the whole window

Skip this step for a page-by-page app and for a clean sheet. Do it when a sidebar, a main view, an inspector or overlays are on screen together and a click changes some of them. Read "A whole viewport" in the README for the schema.

1. Run the app. Walk each state at one window size, and save one screenshot per state in `docs/journeys/shots/<map>/`. For each move into a state, record where you clicked as `click: [x, y]`, in window pixels at the `window` size, on the state the move opens. Take it from the capture script or the pointer, not from reading the picture afterwards. srcly draws it as a ring on the window before the move. Skip it for a key.
   Title each state by what is on screen, in the app's words: the main view, then what is picked or open (`Order book, nothing picked`, `Order book, two orders picked`, `Field menu open`). A title that names only the surface reads the same for every state on it.
2. In each state, note what each pane marks as picked. Write `null` for a pane that marks nothing. Write `{pick: <its words>}` for a pane that shows the same pick in other words, such as a filter bar with a range. Write `pick: null` on the first state when the app opens with nothing picked; without it srcly cannot say that a pick was lost.
3. Try click, double-click and right-click on the same object in every pane that shows it. Write `does: nothing` when nothing happens. This is where a missing context menu shows. Do the same with a second click, Shift-click and Cmd-click on another value: `panes-differ` names each gesture that means one thing in one pane and another in the next. Use the same words for the same result in every pane, because srcly compares the words.
   Name each object in general words (`a category`), and give it one real value under `examples:` (`a category: Home`), so a reader of Controls knows what is meant.
4. Open the command palette with nothing picked, then with a pick. Record `uses_pick`, `results` and `tells`.
5. For each action record `back` and `hint`. `false` means you looked and there is none. Leave a field out when you did not look.
6. Run `srcly journeys show . --map docs/journeys/app.yaml --viewport`. Look up each fact under NOT SAID in the app. Then read CONTROLS: try every `?`, and record what it does. Stop when none is left, or say in your report which ones you left.

Write facts only. Do not write what a person would expect, and do not add a finding by hand: srcly works findings out. Check every finding on screen before you report it. Several ways to one result are a choice the app gives. Never report a control as unneeded because another control could do its job.

### 11. Check, then stamp

```bash
srcly journeys check . --map docs/journeys/app.yaml --verbose
```

Fix every error and every warning. Stop when there are no warnings, or when each remaining warning is named in your report with the reason you left it. Read the hints too (`--verbose`): `odds-without-why`, `proposed-step-no-adds` and `screen-without-effort` are advice the reader needs. A map that passes with warnings you did not read is not done.

Then record the review:

```bash
srcly journeys stamp . --map docs/journeys/app.yaml
```

### 12. Open the view

`show` and `check` print the URL and the command that serves it:

```
View: http://127.0.0.1:8765/?repo=/path/to/repo&view=journeys&jmap=docs/journeys/app.yaml
  serve it: srcly /path/to/repo --port 8765
```

Start the server with that command (in the background), open the URL, and read the page text. Check that every scenario shows its paths and that no title is split in two. A check can pass while a title is split.

## Report

Say what the map claims and what it guesses. For a map with a `viewport` block, list its findings and say that you saw each one on screen. Odds written from source code are estimates, not measurements: say so. List the hidden steps and what each person was told. List the warnings you left and why, the scenario no proposal wins, and each blocked or wrong-result step with its cite.

## After a code change

```bash
srcly journeys diff . --map docs/journeys/app.yaml     # linked files that changed, labels now gone, new files
srcly journeys check . --map docs/journeys/app.yaml
```

Edit the map to match the code, then stamp. `stamp --reason "…"` records why a map still holds when linked files changed and the map did not.
