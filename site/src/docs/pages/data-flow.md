# Data-flow analysis

Data flow traces how values move through supported source code. Use it to investigate where a request is handled, what a function does with an input, or where a value is written or returned. It is separate from the import graph.

<figure><a href="/srcly/screenshots/data-flow.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/data-flow.jpg" alt="Partial route trace for /notes/[id] in srcly's included symbol-graph example" width="1440" height="900" loading="lazy" /></a><figcaption>The <code>/notes/[id]</code> route trace in the included symbol-graph example is anchored at <code>NotePage</code>. It is partial: one callback handoff has no call sites to pair its values. Inspect the unproven handoff before relying on the path.</figcaption></figure>

## Open a trace

1. Analyze a supported repository in the app.
2. Select a file or function and switch to **Data flow**.
3. Choose an available anchor, such as a route, exported function, or file.
4. Select a graph item to inspect its source location and modeled relations.
5. Read the outcome and any assumptions, stops, or unavailable reason.

Depending on the anchor and language, srcly can show a route, value-flow trace, or function effects. A route graph may show where a route's values move; an anchor graph starts from a selected symbol. The exact view depends on available code facts and supported language constructs.

## Data-flow reports and findings

On a TypeScript project, the app and `srcly report` check data flow after each scan. The first run takes about 5 seconds, and srcly reuses it while the files match. `report --no-dataflow` skips it, and `SRCLY_DATAFLOW_AUTO=0` turns it off in the app. The checks add:

- Five finding rules, in the **Findings** view and in the Data flow section of `report.md`:

| Rule | What it finds |
| --- | --- |
| `dropped-promise` | A promise that nothing awaits, returns, stores or catches, so its failure is lost. |
| `impossible-defense` | A `??` or `?.` whose guarded value the types say is never null or undefined. |
| `repeated-fork` | A component that tests the same condition at several branches, including Solid `<Show>` and `<Match>`. |
| `context-relay` | A parent that reads a context hook and passes context-like props to a child in the same feature. |
| `broad-prop-bundle` | The same, with three or more plain props. |

- An Implicit state section: values that several functions write together, busy flags that one path never clears, and late answers that can replace newer ones. `srcly state` prints only this.
- Metrics for each TypeScript file: impossible defenses, repeated forks, dropped promises, outside writes, I/O sites and implicit state.

For the render paths, add `--dataflow`:

```bash
uvx srcly report . --out .srcly --dataflow
```

The engine then traces every render path in the TypeScript and TSX program, from a prop, signal, or local to the JSX that renders it. This takes minutes on a large app, so it runs only when you ask. It adds:

- `dataflow.md`: ranked work packets with candidate edits, the risk queue and a stop recommendation, then the defensive ledger, repeated forks, prop relay, context relay, and fan-out. `--dataflow-full` writes every row; by default each list is cut.
- Four more metrics per TS/TSX file: prop relay, shape changes, path depth, and value fan-out. After the run, the app colors the treemap and marks the code viewer with them while the files stay unchanged.

`uvx srcly compare --dataflow` runs the engine on both sides and diffs these metrics. It also traces each changed function and lists the flows, effects and reads that it gained or lost.

## Trace from the terminal

`trace` and `impact` give the same evidence as the graph, as text:

```bash
uvx srcly trace src/Card.tsx --symbol Card                 # where its values come from and go
uvx srcly trace src/save.ts:42:10 --direction back         # one expression, origins only
uvx srcly trace src/save.ts --symbol saveNote --effects    # what the function reads, writes and calls
uvx srcly impact src/format.ts --symbol formatPrice        # what a change can reach, and the tests to run
```

`--effects` reads TypeScript only. Run `impact` before you change a function, a field or a prop. Read its `status` line first. With `partial`, open each place where the trace stops before you call a change safe. `--format json` prints the full result.

## Requirements and language support

The bundled engine requires Node.js 18 or newer on `PATH`. Set `SRCLY_NODE` to choose another executable. The engine analyzes TypeScript, JavaScript, and Python roots. TypeScript and JavaScript projects are detected from project configuration or source files; loose files can also be analyzed. Python projects are detected from Python project files or `.py` files.

Python analysis has a different feature set from TypeScript. Python routes can open their handler in anchor mode; the TypeScript route graph does not apply to Python. Without project type configuration, some guarantees about null values are unavailable. Unsupported constructs and incomplete evidence can stop a trace early.

If Node or the engine is unavailable, srcly names the reason and leaves the rest of the scan available. An unavailable trace is not an empty proof. See [Configuration](../configuration/) for selecting Node and [Get started](../get-started/) for the base scan.

## Read outcomes honestly

Trace outcomes distinguish different evidence states. The app may show no status text for a landed, fully proven (`ok`) result. Other outcomes have visible labels or reasons:

| Outcome | How to use it |
| --- | --- |
| Proven (`ok`) | No status banner appears. The result landed without an assumed library step or a frontier; it remains limited to modeled language and library facts. |
| Assumed | The app says “Landed · assumes library code.” Read “Assumed library steps” in the inspector. A trace that also has a stop is labeled partial. |
| Partial | The app says “Partial: some paths stop at frontiers.” Inspect the frontier rows and locations before drawing a conclusion. |
| Stale | The app says “Source changed. Refresh.” Rebuild the graph from the current sources before using it. |
| Unsupported | The analysis names why it could not trace the selected anchor, such as “Nothing to trace.” Treat this as an analysis limit. |
| Stopped at budget | The app names the budget limit. The trace stopped before covering the full requested slice. |
| Not analyzed | The app says “Data flow N/A” and gives a reason such as Node.js not found or a timeout. Do not treat it as zero edges. |

The engine's graph is not a whole-program proof. It models selected language constructs and libraries. An empty graph, a missing edge, or a partial path does not prove that a value cannot flow. Check assumptions and source locations, then verify important conclusions in code and tests. See [Design decisions](../design/) for how srcly keeps modeled data flow separate from imports.

## A review sequence

1. State the path or symbol you want to investigate.
2. Pick a route or anchor that corresponds to that question.
3. Follow the graph and inspect the source behind each key edge.
4. Read the outcome, assumptions, and terminal or stop locations.
5. Confirm important behavior against source and tests.
6. If the trace is unavailable, decide whether the reason can be fixed through setup or reflects an unsupported case.

This keeps a plausible graph from becoming a stronger claim than its evidence supports. For other views, see [Explore](../explore/). For checker coverage and findings, see [Findings](../findings/).
