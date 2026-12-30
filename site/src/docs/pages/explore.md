# Explore a codebase

Each view answers one question about the same scan. The selection stays when you switch, so you can find a function in one view and look at it in the next.

| Question | View |
| --- | --- |
| Where is the code, and where is it hard? | [Treemap](#read-the-treemap) |
| Which files or functions are the worst? | [Hot Spots](#rank-with-hot-spots) |
| What is bad in two ways at once? | [2×2](#compare-two-metrics) |
| What imports what? Who uses this? | [Graph](#see-who-uses-what) |
| What does this entry point run? | [Flows](#follow-an-entry-point) |
| What did we edit lately? | [Changes](../changes/) |
| What did the checks find? | [Findings](../findings/) |
| Where does this value come from? | [Data flow](../data-flow/) |
| Which code is behind a feature? | [Capabilities](../capabilities/) |
| How does a person get a job done? | [Journeys](../journeys/) |

## Read the treemap

<figure><a href="/srcly/screenshots/treemap.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/treemap.jpg" alt="srcly's treemap view of a scanned repository" width="1440" height="900" loading="lazy" /></a><figcaption>Area is lines of code. Color is the metric in the <b>Color</b> menu.</figcaption></figure>

Folders hold files, and files hold functions. Red is the hottest 3% of the code and yellow is the next 5%. The key under the **Color** menu gives the cut-offs.

Click to select, double-click to zoom in, and ⌘-click to open the code. A large pale tile is only large. Look at the red ones first.

If a tile is not your code, such as a vendored folder, ⌥-click it to hide it. To correct what srcly thinks a file is, set its [class](../configuration/#file-classes).

## Rank with Hot Spots

Hot Spots is the list form of the treemap. Pick a metric, then rank files or functions. A file's value for complexity is its worst function, and the row names that function. Click a row to select it, or ⌘-click to open its code. Files with no measurement are listed apart, never as 0.

## Compare two metrics

One bad number is often fine. Two bad numbers on one file are a better reason to act. The **2x2** view puts one metric on each axis and names the four corners.

<figure><a href="/srcly/screenshots/quadrant.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/quadrant.jpg" alt="Activity 2×2 for srcly's own repository, with the Hot mess quadrant selected" width="1440" height="900" loading="lazy" /></a><figcaption>The Activity preset. <b>Hot mess</b> holds the files that are complex and also change often.</figcaption></figure>

Start with a [preset](../metrics/#22-presets). **Activity** finds complex files that keep changing. **Blast radius** finds complex files that many others import. Drag a cut-off line to move the corners. Select a corner to list its files.

## See who uses what

The **Graph** view has two modes:

- **Imports** shows which modules import each other, in TypeScript, JavaScript and Python.
- **Symbols** puts one function, class or type in the middle. What uses it is on the left, and what it uses is on the right.

<figure><a href="/srcly/screenshots/symbols.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/symbols.jpg" alt="Symbols graph for NotePage in the included symbol-graph example" width="1440" height="900" loading="lazy" /></a><figcaption>Symbols mode. <code>NotePage</code> uses <code>fetchNote</code> and <code>NoteView</code>.</figcaption></figure>

In Symbols, press `/` to find a name. Select a box to read the lines that refer to it. Shift-click a box, or press `E`, to open its own neighbors in place.

Each line says how srcly matched the name. **Exact** and **typed** matches are sure. A **name-based** match can be another thing with the same name, so open it before you rely on it.

An import does not say that a value moves. For that, use [Data flow](../data-flow/).

## Follow an entry point

A flow is an entry function and every file that its calls reach, up to four calls deep. Use it to learn which files to read for one job, route or command.

<figure><a href="/srcly/screenshots/flows.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/flows.jpg" alt="The Flows grid: entry functions as rows, the files they read as columns" width="1440" height="900" loading="lazy" /></a><figcaption>Each row is a flow and each column is a file. A full column is shared code. A lone square is a file that only one flow needs.</figcaption></figure>

Pick a flow to read its calls in order. With no setup, the entries are the functions that nothing calls. To name your own groups, add [`[flows]`](../configuration/#layers-and-flows) to `srcly.toml`.
