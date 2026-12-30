# Trace a value

Data flow answers what an import graph cannot: where a value comes from, where it ends up, and what a change to it can reach. It works on TypeScript, JavaScript and Python, and needs Node.js 18 or newer.

## Before you change something

```bash
uvx srcly impact src/changelens/labels.ts --symbol formatTime
```

```text
# Impact of function formatTime (src/changelens/labels.ts:59)

- status `ok` · null-proof yes

## Verdict
- Safe to change (0):
  - nothing proven safe
- Check these 5 places:
  - src/changelens/ChangeLensView.tsx:398 render-terminal `text()`
  - src/changelens/labels.ts:60 derived `!iso`
  …

## Tests to run (1)

- `client/src/changelens/changelens.test.ts`: imports `client/src/changelens/labels.ts`
```

This is part of a real run on srcly's own source. It works on a function, a field or a prop. Read the **Verdict**, open the places it names, then run the tests it lists.

`srcly refs <name>` is simpler: it lists every use of a name. Use `refs` to rename or move something. Use `impact` to change what it does.

## Follow one value

```bash
uvx srcly trace src/Card.tsx --symbol Card                 # where its values come from, and go
uvx srcly trace src/save.ts:42:10 --direction back         # one expression, only its sources
uvx srcly trace src/save.ts --symbol saveNote --effects    # what the function reads, writes and calls
```

Each list shows 12 rows. `--all` prints them all. `--effects` reads TypeScript only.

## See it as a graph

1. Select a file or a function in the app.
2. Switch to **Data flow**.
3. Pick where to start: a route, an exported function or the file.
4. Select a box to open its source line.

<figure><a href="/srcly/screenshots/data-flow.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/data-flow.jpg" alt="Partial route trace for /notes/[id] in srcly's included symbol-graph example" width="1440" height="900" loading="lazy" /></a><figcaption>The route <code>/notes/[id]</code> in srcly's example project. The trace is partial: srcly cannot see who calls one callback, and it marks the place.</figcaption></figure>

## Read the status first

| Status | What to do |
| --- | --- |
| `ok`, or no banner | The whole path is proven. |
| Assumed | The path goes through library code that srcly takes on trust. The inspector lists those steps. |
| Partial | Some paths stop early. Open each place where one stops before you call a change safe. |
| Stopped at budget | The trace was too large. Start from a smaller function. |
| Stale | The source changed. Refresh. |
| Unsupported | srcly cannot trace this kind of code. |
| Data flow N/A | It did not run. The reason is next to it, and is often a missing Node.js. |

A missing line in the graph is not proof that no value flows there. srcly follows the language features and libraries that it knows. [Data-flow coverage](../dataflow-coverage/) lists them.

## What runs by itself

After a scan of a TypeScript project, the app and `srcly report` also run the data-flow checks. They take about 5 seconds the first time. You get:

- five [rules](../rules/#where-data-flow-rules-show), such as a promise that nobody awaits
- **Implicit state**: flags that can get stuck, and old answers that can replace new ones. `srcly state` prints only this.
- metrics that you can color the treemap by, such as outside writes and I/O sites

`report --no-dataflow` skips them. `SRCLY_DATAFLOW_AUTO=0` stops them in the app.

## Clean up render paths

```bash
uvx srcly report . --out .srcly --dataflow
```

This traces every path from a prop, a signal or a local to the markup that shows it, and writes `dataflow.md`. The file lists the places to simplify, best first, and says when to stop. On a large app it takes minutes, so it runs only when you ask.

To see what a branch did to these paths, run `srcly compare --dataflow`.
