# Map user journeys

A journeys map describes how a person gets a job done in your app: the screens, the moves between them, and each step of the job. It is a YAML file in your repository, so it changes in the same pull request as the code. srcly draws the map, scores each path, and tells you when the code behind it has changed.

Use a map to answer two questions. Where do people get stuck today? Would a proposed change help them, and what does it cost?

<figure><a href="/srcly/screenshots/journeys.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/journeys.jpg" alt="The Journeys view of srcly's own screens: a graph of surfaces and moves, with the scenarios and their odds at the right" width="1440" height="900" loading="lazy" /></a><figcaption>srcly's own map. Each box is a screen or panel, and each line is a move. Dashed boxes are proposed. An orange corner means that the code behind the box changed since the last review.</figcaption></figure>

## The parts of a map

| Part | What it is |
| --- | --- |
| Surface | A screen or panel, with the code files that draw it. |
| Transition | A move between two surfaces, with the label a person presses. |
| Scenario | One person's job, walked step by step, today and as proposed. |
| Proposal | A change you consider, in its own file beside the map. |
| Viewport | Optional. What is on screen together in an app with several panes, and what each gesture does. |

Each step has `p`, the estimated chance that a regular user gets it right. A path's odds are the product of its steps. These are estimates that you write, not measurements. Use them to compare two paths.

## Start a map

Put the file in `docs/journeys/`. This small map is complete:

```yaml
title: Notes app
surfaces:
  home:
    title: Home
    files: [src/Home.tsx]
  editor:
    title: Editor
    files: [src/Editor.tsx]
transitions:
  - {from: home, to: editor, label: New note}
scenarios:
  - id: write_note
    title: Write a new note
    who: A regular user
    paths:
      - name: From Home
        kind: click
        steps:
          - {at: home, verbs: [Click], do: New note, p: 0.95, why: A visible button in plain words.}
          - {at: editor, verbs: [Type], do: the note, p: 0.95, why: The cursor is in the text box.}
```

To have an agent draft the map from your code, give it the [srcly-journeys skill](https://github.com/byronwall/srcly/blob/main/skills/srcly-journeys/SKILL.md).

## Keep it in step with the code

```bash
uvx srcly journeys check                                    # problems, and what changed
uvx srcly journeys diff --map docs/journeys/app.yaml        # the changes, file by file
uvx srcly journeys stamp --map docs/journeys/app.yaml       # record that you reviewed it
```

1. `check` lists each problem with the YAML that fixes it. It exits 1 when the map has an error, or when a linked file changed since the last stamp. `--strict` also fails on warnings.
2. `diff` shows what changed in each linked file, and names the labels on the map that are gone from the code.
3. Edit the map. When the map still holds as it is, give `stamp` a `--reason`.
4. `stamp` writes `<map>.lock.json`. Commit it with the map.

## Read a map

```bash
uvx srcly journeys show --map docs/journeys/app.yaml
uvx srcly journeys show --map docs/journeys/app.yaml --scenario write_note
uvx srcly journeys show --map docs/journeys/app.yaml --route home editor
uvx srcly journeys files . src/Editor.tsx                   # which maps link this file
```

`show` prints the map as text for an agent or a terminal, and ends with the address of the view. In the app, choose **Journeys**. The view has these modes:

| Mode | What it shows |
| --- | --- |
| Scenarios | One row for each job, with its odds today and with the proposal. Open one to walk its steps. |
| Graph | Every surface and move. |
| Build | What the picked proposal needs, its size, and the order to build in. |
| States | Each window as a screenshot, and the move into it. Needs a `viewport` block. |
| Controls | Every gesture against every pane. Needs a `viewport` block. |

The **Read with** picker compares today with one proposal or with all of them.

## Check the gestures of a dense app

In an app with a sidebar, a main view and an inspector, one click can mean different things in different panes. Add a `viewport` block that lists the panes, the states and the actions. srcly then works out findings from those facts:

```bash
uvx srcly journeys show --map docs/journeys/app.yaml --viewport
```

Among other things, it finds a click that does two different things, a selection that is lost when the view changes, a gesture that works in one pane only, an action with no way back, and an action that nothing on screen hints at. These findings never fail `check`.

**Controls** draws each gesture as a row and each pane as a column. A letter is a result, so two letters in one row are one gesture with two meanings. `×` means that the gesture does nothing. `?` means that nobody has tried it.

## List the gestures in the code

`gestures` reads the event handlers of a React or Solid app in TypeScript, and prints what each click, key and drag writes:

```bash
uvx srcly journeys gestures                                 # no map needed
uvx srcly journeys gestures --map docs/journeys/app.yaml    # + marks one the map lacks
```

`--component` and `--surface` narrow the list. `--all` adds hover, move and change events. The list comes from the code, not from the running app. A gesture that is not listed is unknown, not absent.

Link an action to its handler with `code`:

```yaml
- {in: tree, object: a folder, do: cmd-click, does: Opens its code, back: Esc, code: "src/Row.tsx::Row"}
```

`stamp` then records a fingerprint of the code that the gesture runs, through every helper it calls. `check` names each gesture whose code changed and the function that changed it, even when that function is in a file the map does not link. This needs Node.js 18 or newer. Without it, `check` says so and compares only the linked files.

## Record a test result

A scenario can list what the person should see at the end, with the test that proves it:

```yaml
expect:
  - {value: The note is in the list, where: Home, test: "tests/notes.spec.ts::saves a note"}
```

After you run the test, save its result. `--expect` counts from 1:

```bash
uvx srcly journeys record --map docs/journeys/app.yaml --scenario write_note --expect 1 --result pass
```

srcly does not run the test. It shows the result as stale when the code or the test changes later.

The [full reference](https://github.com/byronwall/srcly/blob/main/docs/journeys/README.md) has every field, every rule, the table of odds and the proposal format.
