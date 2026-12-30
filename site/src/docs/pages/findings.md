# Findings and check coverage

Findings bring selected checker results into srcly's explorer, code viewer, and reports. Use them to find code worth reviewing, then confirm the issue with its source and tool. A finding is a triage signal, not a confirmed bug.

## The Findings view

Choose **Findings** in the view switch to read every finding of the scan in one list. The list is in the same order as `srcly findings`. A rule list at the left groups the rules as Bug, Dead and Style, with a true count on each rule. Each row shows the rule, the file and line, and the full message. Click a row to open the code at that line. Data-flow findings appear in the same list, but `srcly findings` does not print them.

Pick a rule and the tree beside the list gets a column for it. Each finding counts once in a folder, so the folder counts match `srcly findings --summary` for the rules it prints. You can also open the view from a Hot Spots row, from the 2×2 and from the code view. The header names the checks that ran and the checks that did not, so a missing check never reads as zero.

<figure><a href="/srcly/screenshots/findings.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/findings.jpg" alt="The Findings view of srcly's own scan: rules grouped Bug, Dead and Style, ranked rows with full messages" width="1440" height="900" loading="lazy" /></a><figcaption>The Findings view on srcly's own source. srcly runs at most 6 <code>tsc</code> projects per scan, and its repository has about 18 example projects, so the header says 25 not checked.</figcaption></figure>

## Check coverage before reading the queue

srcly selects checks based on the files and tools it finds. Checks run independently and have time limits. Missing tools, failures, and timeouts leave measurements unavailable with a reason. They do not count as zero findings. Read the coverage summary in the report or the checker status in the app before treating the queue as complete.

| Check | When srcly runs it | What an unavailable result means |
| --- | --- | --- |
| TypeScript compiler (`tsc --noEmit`) | TypeScript project configuration and compiler are available | The project configuration or compiler was not available, or the run failed or timed out. |
| ESLint | The project has ESLint and its configuration | ESLint was not detected, or its run failed or timed out. |
| Ruff | Python files are present; srcly ships Ruff | The run failed or timed out. srcly uses project Ruff settings when present, otherwise labeled srcly defaults. |
| srcly TypeScript rules | Always, on every TS file | A selected built-in pattern matched, or that rule set did not cover the file. |
| Reachability and Solid rules | Supported TypeScript graph and patterns are available | Entry-point detection or language coverage may not match the project. Configure entries when needed. |
| ast-grep rules | `.srcly/rules/` files exist and ast-grep is available | The optional binary or rule run is unavailable. |
| Declared boundaries (`boundary`) | `srcly.toml` has a `[boundaries]` table | An import srcly cannot resolve stops the walk; the rule names it as not fully checked. |
| UI rules (`weight-on-select`, `all-caps-label`, `left-accent`) | Always, on JS, TS, CSS and SCSS files | The run timed out, or a file could not be read. |
| Data-flow rules (`dropped-promise`, `impossible-defense`, `repeated-fork`, `context-relay`, `broad-prop-bundle`) | After each scan in the app and in `report`, on a TypeScript project with Node 18+; `report --no-dataflow` skips them | The engine is missing, the root is not TypeScript, or the run failed. The reason is in `report.md`. |

Every srcly rule is on by default. `srcly rules` lists them, and `srcly rules off <rule>` turns one off for the project; see [Configuration](../configuration/#turn-rules-off).

The exact checks vary by project. srcly runs `tsc` per detected TypeScript project, expands solution configurations, runs ESLint when configured, and runs Ruff for Python. Its built-in TS checks include selected patterns such as explicit `any`, suppression directives without a reason, non-null assertion chains, and `comment-restates-code` (a one-line comment whose words all name things on the next line; its message starts with `[low]` because it is noise, not a defect); these run on every TS file, and a project ESLint with the matching rule on reports the same place under its own rule name too. It also reports selected reachability, Solid, and await-in-loop signals (a loop that is serial on purpose in a way srcly cannot see takes a `// srcly: serial` comment on the line above it), and `settled-result-ignored`: `Promise.allSettled(...)` as a statement over database writes or outside calls, so a failed write is lost while the caller sees success (a "best effort" comment above it, or a `try` or `.catch` that handles each item, leaves it alone), `parent-then-children`: a row created, then rows of another model that point at it created in a loop or `Promise.all` with no transaction, so a failed child leaves the parent half built, `silent-catch-effect`: an empty `catch` with no comment around a database write or outside call (in a `(req, res)` handler it also says the request gets no response), and `duplicate-type`: a local object type that copies a type another file exports, so a change to the exported type does not reach the copy, and `duplicate-helper`: one helper function declared in 3 or more files of a package, with the copies whose bodies differ named, so a fix in one copy does not reach the others (a copy that takes other parameter types and does another job is left out), and `copied-type-cast`: a cast such as `fetchDoc(id) as Promise<DocDetail>` onto a type with the same name as the value's type but another declaration, which keeps tsc from comparing the two copies (it runs the project's own TypeScript checker once per `tsc` project), and `dead-nullish-fallback`: a `??` or `?.` on a value whose checked type has no null or undefined, so the fallback never runs (it shares that checker run; index and record lookups, casts, DOM feature checks, `"use server"` inputs and `ui/` component folders are left out, and a project without `strictNullChecks` is not checked). `import-cycle` reports files that import each other in a loop when they load, once per loop, on the import whose removal breaks most of it; imports used only as types and imports inside a function (`import()`, `require`, a Python `import`) do not count, because the first is dropped by the build and the second is how a loop is broken on purpose. An import through a barrel (`index.ts`, a package's `__init__.py`) loads the barrel first, so the loop goes through it. `boundary` checks the import promises a project writes in `srcly.toml` `[boundaries]`, such as "this entry never reaches React"; see [Configuration](../configuration/). Optional ast-grep YAML rules can add project-specific checks. See [Configuration](../configuration/) for setup.

## Read a finding

When you open a finding, check these fields:

| Field | Review question |
| --- | --- |
| Tool and rule | Which checker produced this result, and what pattern does the rule detect? |
| Location | Where should you inspect the source? |
| Message and evidence | What specific code caused the result? |
| Coverage | Which files did this checker analyze, and which did it leave unavailable? |
| Profile or rank | Why did this file appear in the queue, and which metric drove its position? |

The report's findings queue uses a profile such as `general`, `frontend`, `backend`, `typescript`, `python`, or `docs`. A profile weights available risk-related metrics to suggest a review order. It does not replace the checker's diagnostic. Hot Spots ranks one selected metric. A queue score and a checker message are different kinds of evidence.

## Files outside the default queue

The report classifies files as code, tests, docs, styles, fixtures, generated, vendored, config, or data based on their paths. It explains which classes were left out and why. This keeps a README, fixture, or generated file from becoming a refactor target by accident, while preserving the count and reason. Use `--include-class` when you intentionally want to rank one class.

Example: in the included `solid-route` project at revision `653037aa`, the `frontend` profile reported five ranked findings. Its first row pointed to `src/data/records.ts::isRecordItem` with complexity 8 and 24 LOC. That is an example of a review starting point, not a claim that the function contains a defect. Inspect the named source and tests before deciding what to do.

## Improve coverage when the answer matters

If a result is unavailable, use the stated reason to decide whether to install or configure the relevant checker. For TypeScript reachability, srcly detects common entries from routes, package metadata, scripts, and configuration. If the app has an entry pattern srcly does not detect, add it to `srcly.toml`:

```toml
[reachability]
entries = ["app/scripts/**/*.ts"]
```

Then rescan so the result reflects the new setup:

```bash
uvx srcly report . --refresh --out .srcly
```

For a particular report run, check `Analysis:`. It names the scan state, Git HEAD, uncommitted files, checkers and their coverage, code files no checker covers, and files that failed analysis. If you need source-level review, use [Reports](../reports/) to find the relevant artifact, then [Metrics](../metrics/) for N/A and aggregation rules.
