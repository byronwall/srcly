# Get started

You need [uv](https://docs.astral.sh/uv/), and nothing else. uv gets srcly and the Python it needs.

## 1. Open your repository

```bash
cd ~/code/my-app
uvx srcly
```

The app opens in your browser and scans the repository. A second visit is faster, because srcly keeps the scan until a file changes. Press `Ctrl+C` in the terminal to stop it.

To look at another folder, type its path in the path bar and select **Analyze**.

## 2. Find the hard code

<figure><a href="/srcly/screenshots/treemap.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/treemap.jpg" alt="The treemap of srcly's own repository, colored by complexity" width="1440" height="900" loading="lazy" /></a><figcaption>srcly's own repository. Each tile is a file or a function. A bigger tile has more lines of code.</figcaption></figure>

Red tiles are the most complex code in the repository, and yellow tiles come next. Everything else stays pale, so your eye goes to the few places that matter.

- **Click** a tile to select it.
- **Double-click** to zoom in. The path bar takes you back out.
- **⌘-click** (Ctrl-click on Windows and Linux) to open its code.

The **Color** menu picks another metric, such as commits or findings.

## 3. Read the worst function

Open **Hot Spots** in the panel. It ranks the same code as a list. ⌘-click the first row to open its code.

<figure><a href="/srcly/screenshots/code-inspector.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/code-inspector.jpg" alt="The code viewer with a function's source, metrics and findings" width="1440" height="900" loading="lazy" /></a><figcaption>The code viewer. The metrics and the findings are next to the lines that cause them.</figcaption></figure>

Now decide. A big switch statement can score high and be easy to read. A function with deep nesting, many commits and no test is worth your time.

## 4. See what you changed this week

Select **Changes**, then **7 days**. The map now holds only the functions that you edited, and the panel lists what to review first. [Review changes](../changes/) explains the view.

## 5. Do the same from the terminal

```bash
uvx srcly report . --out .srcly        # the worst files, in .srcly/report.md
uvx srcly explain . --at src           # one folder
uvx srcly findings .                   # what the checks found, bugs first
```

Add `.srcly/` to your `.gitignore`. A coding agent can run the same commands: [Agents and CI](../reports/) has the setup.

## If something says N/A

srcly did not measure it, and gives the reason. The usual fixes are to install your project's packages, so that `tsc` and ESLint can run, and to install Node.js 18 or newer for data flow. [Configuration](../configuration/#when-something-is-missing) lists the rest.
