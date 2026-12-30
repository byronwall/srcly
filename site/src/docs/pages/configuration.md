# Configuration

Most users can start srcly without a configuration file. Use this page when you need to choose a scan root, add TypeScript entry points, enable optional rules, or understand why a check is unavailable.

## Choose the scan root

Pass a directory to the interactive command or a headless command:

```bash
uvx srcly /path/to/repository
uvx srcly report /path/to/repository --out .srcly
```

Without a path, srcly uses the enclosing Git repository or the current directory when no repository contains it. In a Git repository, discovery includes tracked files and nonignored untracked files. srcly follows Git ignore rules and skips common generated, hidden, dependency, and build paths. Start at a subdirectory when you want a narrower review.

The interactive server binds to `127.0.0.1` by default and chooses an available port. Use `--host` or `--port` when you need to change those settings. The local app reads repository files through this server; keep the default local interface unless you have a specific reason to bind elsewhere.

## Configure TypeScript reachability entries

srcly detects common TypeScript entry points from routes, package metadata, scripts, and configuration. If your application uses another entry pattern, add globs to `srcly.toml` at the Git root. Patterns are relative to that file:

```toml
[reachability]
entries = ["app/scripts/**/*.ts"]
```

Reachability follows the TypeScript and JavaScript import graph from entries. An unreachable-file signal is a prompt to inspect runtime entry points, dynamic loading, and project structure. It is not proof that a file is unused. After changing entries, refresh the report so the new analysis is used:

```bash
uvx srcly report . --refresh --out .srcly
```

## Override file classes

srcly gives each file a class from its path: `code`, `test`, `docs`, `style`, `fixture`, `generated`, `vendored`, `config` or `data`. Only `code` files are ranked as findings, sized in the capability map and held to the size budget. When the built-in rules miss your layout, for example a `tools/` folder of scripts that are not product code, set the class by glob in `srcly.toml`:

```toml
[classes]
config = ["tools/**", "infra/*.ts"]
fixture = ["demo/**"]
```

Globs are relative to the Git root. `*` matches inside one folder and `**` matches across folders. A matching glob wins over the built-in rules, and the first match in file order wins. The reason srcly shows for the file names the glob, for example `srcly.toml [classes] config = "tools/**"`. The override applies in reports, findings, the size budget, the Change lens and the capabilities check.

## Declare import boundaries

A README or AGENTS.md often promises a structure, such as "the analysis entry runs without React" or "core code never imports UI". Write the promise in `srcly.toml`, and the `boundary` finding reports each import that breaks it:

```toml
[boundaries]
"analysis runs without React" = { from = ["src/analysis.ts"], reach = ["react", "react-dom", "@radix-ui/*"] }
"core never imports UI" = { from = ["src/lib/**"], import = ["src/components/**"] }
```

Each rule has `from`, globs of the files it covers, and one of two kinds:

- `reach`: no file that a `from` file reaches over value imports may import a target. A target is a package name (`react`, `@radix-ui/*`) or a glob of files.
- `import`: a `from` file must not import a target directly.

`from`, `reach` and `import` also accept `layer:<name>`, the files your `[layers]` table puts in that layer, so a rule does not repeat its globs. An optional `except` lists files or packages the rule leaves out: a `from` file that matches it is not checked, and an import is allowed when the file or package it resolves to matches it, or the barrel or package entry it goes through does (so `except = ["src/index.ts"]` allows the public entry):

```toml
"transforms never import UI" = { from = ["layer:transforms"], import = ["layer:ui"], except = ["src/ui/format.ts"] }
```

A rule may set `stakes = "bug"` when a break throws or does the wrong thing at run time, such as React in a headless bundle; the default is `"style"`, since a misplaced module usually does neither. Stakes decide where the rule's findings rank in `srcly findings` and the report.

Layer order is not a rule by itself: `[layers]` order only says which glob wins, and two layers may import each other by design. Write each direction you want checked as a rule. Test files (`*.test.ts`, `__tests__/`, `tests/`) are never `from` files, because a test may import what its subject may not.

A target that matches no file, that no file imports and that no `package.json` declares is likely a typo (`fastapii`) or a stale path. The rule's other targets are still checked, so the count stands, and `srcly findings` adds a note that names the target: `Note on boundary: "jobs touch no database": pgg is imported by no file and declared in no package.json, so that target checks nothing`. A rule whose `from` matches no file checks nothing, so srcly names it as not checked instead of clean. A `layer:<name>` that `[layers]` does not have is a config error.

srcly follows its import graph, so tsconfig paths, workspace packages and barrels resolve as in the Imports view. An import whose names are used only as types is not followed, with or without the `type` keyword, because the build drops it. A file that starts with `"use server"` is not followed either: its imports stay on the server. In a file whose functions say `"use server"`, such as SolidStart's `query(async () => { "use server"; ... })`, a `reach` rule does not follow an import that only those functions (and helpers only they call) use; the other imports are followed. An `import` rule still reports such an import, because the file imports it. A worker URL, `new URL("./x.worker.ts", import.meta.url)`, is followed when it names a code file. A reach finding sits on the import where the path first lands on a target and names the whole path, for example `analysis.ts → lib/dsl/compile.ts → charts/registry.ts:8 (react)`; a target behind that import, such as `@prisma/client` behind `server/db.ts`, is listed in the same finding, because the same cut removes it. Imports of one forbidden file are one finding, on the first importer, that lists every importer: nine UI files that import `server/lib/markdown.ts` are one fix, to move that file. The finding still counts on every importer it lists: `srcly explain --at` on any of them shows it, and so do the file's finding count and its code view. The file is the first forbidden one the import names, a barrel before the files it passes through; an import of two forbidden files is in both findings. A match on a package name or a written subpath only, such as `react` or `exploreda/analysis`, is one finding per import. An import that srcly cannot resolve could lead anywhere, so the rule is named as not fully checked, with the import, instead of clean. srcly never guesses boundaries: without a `[boundaries]` table there are no `boundary` findings.

## Name flows and layers

`[flows]` names groups of entry functions for the **Flows** view. `[layers]` says which part of the system a file belongs to. The Capabilities view, `srcly capabilities shape` and `layer:` in a boundary rule use it:

```toml
[flows]
"Jobs" = ["app/jobs/*.ts#run*"]
"MCP tools" = { called_by = ["app/mcp/*.ts#register*Tools"] }

[layers]
client = ["client/**"]
server = ["server/**"]
```

A flow entry is `<file glob>#<function glob>`. Use `called_by` when the entries are what a function registers.

## Turn rules off

Every srcly rule is on by default. Turn one off when it finds too much, or too little of use, in your project:

```bash
uvx srcly rules
uvx srcly rules off await-in-loop
uvx srcly rules on await-in-loop
```

`srcly rules` lists each rule, what it finds and whether it is on. `off` and `on` take one or more rules and edit `srcly.toml` at the Git root:

```toml
[rules]
off = ["await-in-loop"]
```

srcly rewrites only that list. When it cannot do so safely, such as when the list holds a comment, it changes nothing and prints the line to write.

A rule that is off is off in `srcly findings`, the report, the app and `srcly fix`. `srcly findings` names each one on an `Off:` line, with the command that turns it on again. The `boundary` rule is on that list until you declare a boundary. Metrics do not change: a data-flow rule that is off still counts in its metric column.

The rules of `tsc`, ESLint, Ruff and ast-grep are not part of this list. Turn those off in the tool's own config.

## UI rules

Three rules check how a screen looks:

- `weight-on-select`: the font weight changes only in the selected, active, current or checked state. Bolder text is wider, so a selection can move the items beside it. srcly skips breadcrumbs and items whose own classes fix their width, such as `w-full`.
- `all-caps-label`: text drawn in capitals with `uppercase` or `text-transform: uppercase`.
- `left-accent`: a colored left border of 2px or more on an element with no full border. srcly skips gray ones, such as tree guides.

srcly reads Tailwind classes, CSS and SCSS files, and style objects and props in JS and TS files. It does not read styles in tagged templates or in Vue, Svelte and Astro files. When the project has such component files, `srcly findings` adds a note with their number.

A rule reads source, not the page, so it cannot tell whether something really moves. To keep one place as it is, put a comment with `srcly: ui-ok` and the reason on that line or the line above.

## Add ast-grep rules

Put ast-grep YAML rules under `.srcly/rules/` in the project. srcly discovers `.yml` and `.yaml` files there. Install ast-grep in the project or on `PATH`, or select it with `SRCLY_AST_GREP`. If the binary is unavailable, srcly reports the check as unavailable rather than reporting zero matches.

[Rule packs](../rule-packs/) explains the setup. See the [rule-pack examples](https://github.com/byronwall/srcly/tree/main/docs/rule-packs) for syntax and sample rules. Rerun the scan after adding rules or changing the checker environment.

## Set environment variables

| Variable | Purpose |
| --- | --- |
| `SRCLY_NODE` | Select the Node executable for data-flow analysis. Defaults to `node` on `PATH`; Node.js 18 or newer is required. |
| `SRCLY_CACHE_DIR` | Select the local analysis cache directory. |
| `SRCLY_FINDINGS_TIMEOUT` | Set the timeout for checker jobs. |
| `SRCLY_DATAFLOW_TIMEOUT` | Override data-flow request timeouts. |
| `SRCLY_DATAFLOW_AUTO` | Set to `0` to stop the app's data-flow checks after each scan. |
| `SRCLY_DATAFLOW_MEMORY_MB` | Set the memory limit of the data-flow engine. The default is 2560, and `0` removes the limit. |
| `SRCLY_MAX_ANALYSIS_WORKERS` | Set how many processes a scan uses. The default is one less than the number of cores. |
| `SRCLY_AST_GREP` | Select the ast-grep executable and override project and `PATH` discovery. |

Cache data is stored in your user cache directory, not in the analyzed repository. A changed file or checker signature can trigger fresh analysis. Use `--refresh` when a command supports it and you need to rerun the checks without relying on cached results.

## Troubleshoot a missing result

| Symptom | Check | Next step |
| --- | --- | --- |
| Data flow says not analyzed | Node version and `SRCLY_NODE`; project type detection and supported language | Install or select Node 18+, then rerun. If the code pattern is unsupported, treat it as an evidence limit. |
| Checker coverage is N/A | Report's `Analysis:` line and checker reason | Install/configure the project tool or accept the gap; use `--refresh` after setup changes. |
| A script or demo folder is ranked as code | The file's class and its reason in the report | Add a `[classes]` glob in `srcly.toml`. |
| Reachability marks an entry file unused | Detected entries and dynamic imports | Add an entry glob in `srcly.toml`, then refresh. Confirm any finding against the runtime. |
| ast-grep has no results or is unavailable | Rule file location, YAML extension, binary discovery | Put files in `.srcly/rules/` and install or select ast-grep. |
| Metrics appear as N/A | Node type, language support, analyzer status, or missing history | Read the reason; N/A means unavailable or not applicable, not zero. |

For the full command list, use the [CLI reference](../cli/). For N/A interpretation, see [Metrics](../metrics/); for checker behavior, see [Findings](../findings/).
