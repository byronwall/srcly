# Explore a codebase

Use srcly's linked views to move from a broad signal to the source behind it. This guide helps you choose a view, inspect its evidence, and decide whether the result needs follow-up.

<figure><a href="/srcly/screenshots/treemap.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/treemap.jpg" alt="srcly's treemap view of a scanned repository" width="1440" height="900" loading="lazy" /></a><figcaption>Treemap view of a repository in srcly. Area represents LOC; color follows the selected metric.</figcaption></figure>

## Choose the view for your question

| Question | View | What to inspect next |
| --- | --- | --- |
| Where is code concentrated? | Treemap | Open the largest folder or file, then inspect its children. |
| Which files or functions rank highest for one signal? | Hot Spots | Check the metric, cohort, value, and witness. |
| Which items have two signals at once? | 2×2 | Read the axis names and cut-offs; select points to inspect members. |
| What imports this TypeScript or Python module? | Graph: Imports | Follow direct import relationships and their source locations. |
| How does a modeled value move through supported code? | Data flow | Read the outcome, assumptions, and stop points. |
| What did a branch or a week of work change? | [Changes](../changes/) | Start with the chunks listed for review. |
| Which files must I read to follow one entry point? | Flows | Pick a flow, then read its call tree. |
| What did the checks report? | [Findings](../findings/) | Read the rule and the source line. |
| How does a person get a job done in this app? | [Journeys](../journeys/) | Open a scenario and find its hardest step. |
| Which code and tests stand behind a feature? | Capabilities | Open a capability and read its tests. |

These views are not interchangeable. The dependency graph describes imports; it does not establish runtime calls or value movement. Data flow traces selected modeled relations and has different language coverage. See [Data-flow analysis](../data-flow/) before interpreting a trace.

### Symbols mode

Switch the graph from Imports to **Symbols** to inspect references around one symbol. The focus appears in the middle; referrers appear on the left and referenced symbols on the right, grouped by their source files and classes. Press `/` to search symbols. Select a box to read its reference lines in the inspector. Shift-click a box or press `E` to open its own hop in place. Use the kind chips and Tests control to narrow the graph. The edge's resolution label matters: exact, typed, and name-based matches are different levels of evidence. Follow an edge into source before relying on it.

<figure><a href="/srcly/screenshots/symbols.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/symbols.jpg" alt="Symbols graph for NotePage in the included symbol-graph example" width="1440" height="900" loading="lazy" /></a><figcaption>Symbols mode centers <code>NotePage</code> and shows its references to <code>fetchNote</code> and <code>NoteView</code>. The inspector provides source locations and reference counts.</figcaption></figure>

## Read the treemap

Each rectangle represents a folder, file, function, or code fragment. Area represents lines of code (LOC). Choose a metric in the Color picker. Only the hottest few units turn red or yellow; the key gives the cut-offs, and every other tile stays calm. Open a folder or file to focus the map. Use the path and file-type controls to narrow the visible scope. Hiding a path changes the view; it does not alter source files or the scan.

A large tile is not automatically a problem. It may reflect a legitimate module or generated content that should be excluded. Use the tile to choose where to inspect, then confirm its classification and contents in the explorer or code viewer.

## Rank candidates with Hot Spots

Hot Spots ranks files or functions for one selected metric and cohort. Select a metric, then choose whether to rank files or functions where the control is available. The list orders measured values worst first and presents a witness when the value is an aggregate. N/A results are grouped separately because they cannot be ranked as measured values.

Open a row to focus the corresponding source. Check the metric definition and cohort before comparing two entries. A file rank compares files; a function rank compares functions. A high value means “inspect this,” not “change this.” The [Metrics guide](../metrics/) explains aggregation and availability.

## Compare two signals in the 2×2 view

The 2×2 view places files, functions, or supported components on two metric axes. Presets include activity, blast radius, component weight, comment noise, and findings. Choose the preset and cohort, then read the axis labels. Drag the cut-offs to explore how different thresholds change quadrant membership. Select a group or point to inspect its members.

<figure><a href="/srcly/screenshots/quadrant.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/quadrant.jpg" alt="Activity 2×2 for srcly's own repository, with the Hot mess quadrant selected" width="1440" height="900" loading="lazy" /></a><figcaption>Activity 2×2 of srcly's own repository: maximum complexity against commits. The selected Hot mess group lists files beyond both cut-offs.</figcaption></figure>

The cut-offs help you ask a question; they are not universal risk boundaries. A preset can omit unavailable points or show that it has no usable data. Read the selected metrics, cohort, and cut-offs before comparing groups. A point's position is not an overall quality grade.

## Inspect source and relationships

Select a file or function from a tile or row to open the code viewer. Review the source, metric values, checker findings, and line evidence together. For a folder maximum, follow its witness function. For a checker finding, note the rule and tool that produced it. Some file classes, such as tests, docs, fixtures, generated, or vendored files, may be counted but left out of a default findings rank; see [Findings](../findings/).

Use the dependency graph to understand direct TypeScript, JavaScript and Python imports, including nearby path aliases and external packages when available. Use Data flow for modeled routes, values, or function effects. A missing edge is not proof that no relationship exists. The dependency graph may not cover other languages; data flow can stop at unsupported constructs. See [Configuration](../configuration/) for setup limits.

## Follow an entry point in Flows

A flow is an entry function and the files that its static calls reach, up to four calls deep. The **Flows** view draws one row for each flow and one column for each file. A full column is shared code. A lone square is a file that only one flow needs. Pick a flow to read its call tree in order.

<figure><a href="/srcly/screenshots/flows.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/flows.jpg" alt="The Flows grid: entry functions as rows, the files they read as columns" width="1440" height="900" loading="lazy" /></a><figcaption>The Flows view of srcly's own repository.</figcaption></figure>

With no setup, the entries are functions that nothing calls. To name your own groups, such as jobs or API routes, see [Configuration](../configuration/#name-flows-and-layers).

## See what the product does in Capabilities

A capabilities map is a set of YAML files in `docs/capabilities/`. Each entry states one promise your product makes, and lists the code and tests behind it. When a repository has a map, the **Capabilities** view draws it and shows how much test code each promise has. See the [capabilities guide](https://github.com/byronwall/srcly/blob/main/docs/capabilities.md).

## A practical review sequence

1. State the question before choosing a metric.
2. Choose the matching view and check its legend, cohort, or axes.
3. Select a high or unexpected item and open its source.
4. Read the metric definition, witness, checker identity, and coverage status.
5. Confirm a suspected issue with source, tests, or the project's checker.
6. Record the decision and any evidence gap.

This sequence avoids treating size, complexity, or a static-analysis message as proof of a bug. If you need a saved investigation, use `uvx srcly report . --out .srcly`, then narrow it with `uvx srcly explain . --at path/to/file`. The [Reports guide](../reports/) maps artifacts to questions.
