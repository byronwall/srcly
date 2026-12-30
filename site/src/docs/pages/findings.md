# Work through findings

srcly runs your project's own checkers and its own rules, and puts the results in one list with the likely bugs on top. Select **Findings** in the app, or run:

```bash
uvx srcly findings . --top 5
```

```text
Act first: 5 of 686 findings, by stakes, then confidence, then file, at most 3 per rule. Tests, docs and vendored folders rank last.
- bug (throws or does the wrong thing on some input): 6, 3 shown
- dead (dead or unused code): 71, 2 shown
- style (works; about how the code reads): 609, 0 shown
```

<figure><a href="/srcly/screenshots/findings.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/findings.jpg" alt="The Findings view of srcly's own scan: rules grouped Bug, Dead and Style, ranked rows with full messages" width="1440" height="900" loading="lazy" /></a><figcaption>The Findings view on srcly's own source. Pick a rule at the left. Select a row to open the code at that line.</figcaption></figure>

## Read the order

A finding has two labels, for example `[bug, medium]`.

| Stakes | Meaning |
| --- | --- |
| **Bug** | The code throws, or does the wrong thing on some input. |
| **Dead** | Nothing runs or uses the code. |
| **Style** | The code works. The finding is about how it reads. |

| Confidence | Meaning |
| --- | --- |
| `high` | A second, separate check agrees. |
| `medium` | There is no second check for this rule. |
| `low` | The second check found a reason to doubt it. The message says which. |

Start with **Bug**. Most projects have hundreds of **Style** findings, and you do not have to clear them. Turn off the rules you do not care about.

[Rules](../rules/) shows the code that each srcly rule reports, and how to keep one place as it is.

## Delete dead code

```bash
uvx srcly fix .                                      # a diff of the safe fixes
uvx srcly fix . --write                              # apply them
uvx srcly findings . --rule unreachable-file --all   # files that nothing imports
```

`fix` acts only on `high` findings. Before it saves, it tries the fixes in a scratch copy and keeps the ones that pass your type check. It never deletes a file, because a framework can load a file with no import. Check each unreachable file, then delete it yourself.

## Prove a cleanup

Count one rule before and after:

```bash
uvx srcly findings . --rule duplicate-type --summary
```

Read a count of `N/A` as "not checked", not as zero.

## Which checks run

| Check | It runs when |
| --- | --- |
| `tsc` | The project has a `tsconfig.json` and TypeScript is installed. srcly checks at most 6 projects in a scan. |
| ESLint | The project has ESLint and its config. |
| Ruff | There are Python files. srcly brings Ruff. It uses your settings, or a small set of bug rules when you have none. |
| [srcly's rules](../rules/) | Always, on TypeScript, JavaScript and CSS. |
| Rules that need types | The `tsc` row is true. They are `dead-nullish-fallback` and `copied-type-cast`. |
| Data-flow rules | The project is TypeScript and Node.js 18 or newer is installed. The app and `report` show them, and `findings` does not. |
| [Your own ast-grep rules](../rule-packs/) | `.srcly/rules/` has rules and ast-grep is installed. |

The header of the view, and the end of the `findings` output, name each check that did not run and why. Fix that first when the answer matters. `--refresh` runs every check again.

## Findings in a report are different

`srcly report` also has a findings queue. That queue ranks whole **files** by a mix of complexity, size, nesting and history. It says "this file is hard to work in", not "this line is wrong". The line-by-line findings are under **Rule findings** in the same report.
