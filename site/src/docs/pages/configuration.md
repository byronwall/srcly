# Configuration

srcly needs no setup. When it reads your project wrong, correct it in one file: `srcly.toml`, at the root of the Git repository. Every table is optional.

```toml
# files that something outside the import graph loads
[reachability]
entries = ["scripts/**/*.ts"]

# what a file is, when srcly guesses wrong
[classes]
config = ["tools/**"]
fixture = ["demo/**"]

# srcly rules to turn off
[rules]
off = ["await-in-loop"]

# imports that must not happen
[boundaries]
"core never imports UI" = { from = ["src/lib/**"], import = ["src/components/**"] }

# the parts of the system, for Capabilities and boundaries
[layers]
client = ["client/**"]
server = ["server/**"]

# named groups of entry functions, for the Flows view
[flows]
"Jobs" = ["app/jobs/*.ts#run*"]
```

Globs start at the folder that holds `srcly.toml`. `*` stays inside one folder, and `**` crosses folders. Run the scan again after you edit the file.

## Entry points

srcly finds the files that start your program from routes, `package.json`, scripts and tool configs. It reports a file that no entry reaches as [`unreachable-file`](../rules/#unreachable-file). If something else loads the file, name it:

```toml
[reachability]
entries = ["app/scripts/**/*.ts"]
```

## File classes

Each file has one class: `code`, `test`, `docs`, `style`, `fixture`, `generated`, `vendored`, `config` or `data`. Only `code` is ranked in reports and held to the size budget. srcly decides from the path. Your glob wins over its guess, and the first glob that matches wins:

```toml
[classes]
config = ["tools/**", "infra/*.ts"]
```

## Turn rules off

```bash
uvx srcly rules                      # every rule, and which are on
uvx srcly rules off await-in-loop    # writes [rules] off in srcly.toml
uvx srcly rules on await-in-loop
```

A rule that is off is off everywhere: the app, `findings`, `report` and `fix`. `findings` names it on an `Off:` line. Rules of `tsc`, ESLint, Ruff and ast-grep stay in their own configs.

If the list in `srcly.toml` holds a comment, srcly does not edit it. It prints the line to write.

## Import boundaries

Projects promise a structure, such as "core code never imports UI". Write the promise down, and srcly reports each import that breaks it:

```toml
[boundaries]
"analysis runs without React" = { from = ["src/analysis.ts"], reach = ["react", "react-dom"], stakes = "bug" }
"core never imports UI" = { from = ["src/lib/**"], import = ["src/components/**"], except = ["src/components/format.ts"] }
"transforms never import UI" = { from = ["layer:transforms"], import = ["layer:ui"] }
```

| Key | Meaning |
| --- | --- |
| `from` | The files that make the promise. Tests are never included. |
| `import` | What those files must not import directly. |
| `reach` | What they must not reach through any chain of imports. |
| `except` | Files or packages to allow. |
| `stakes` | `"bug"` when a break fails at run time. The default is `"style"`. |

A target is a glob, a package name such as `@radix-ui/*`, or `layer:<name>` from the `[layers]` table. A rule uses `import` or `reach`, not both.

- srcly follows value imports through tsconfig paths, workspace packages and barrels. It does not follow imports that are used only as types.
- It does not follow a `reach` rule through `"use server"` code, because that code stays on the server.
- A `reach` finding names the whole chain, on the import where the chain first lands on a target.
- Several imports of one forbidden file are one finding, because moving that file fixes them all.
- srcly says that a rule is not fully checked when an import does not resolve, or when `from` matches no file. It notes a target that matches nothing, which is often a typo.

## Layers and flows

`[layers]` says which part of the system a file belongs to. The first glob that matches wins. The order of layers is not a rule: write a boundary for each direction that you want to check.

`[flows]` names groups for the **Flows** view. An entry is `<file glob>#<function glob>`. Use `called_by` for functions that another function registers:

```toml
[flows]
"Jobs" = ["app/jobs/*.ts#run*"]
"MCP tools" = { called_by = ["app/mcp/*.ts#register*Tools"] }
```

## Your own rules

Put ast-grep YAML rules in `.srcly/rules/`. srcly runs them beside its own when ast-grep is installed in the project or on `PATH`. [Your own rules](../rule-packs/) has the setup and examples.

If you ignore `.srcly/` in Git, because reports go there, write `.srcly/*` and then `!.srcly/rules/`. Git cannot keep a folder inside one that is ignored whole.

## Environment variables

| Variable | Default | What it does |
| --- | --- | --- |
| `SRCLY_NODE` | `node` on `PATH` | The Node.js for data flow. It must be 18 or newer. |
| `SRCLY_AST_GREP` | the project's, then `PATH` | The ast-grep program. |
| `SRCLY_CACHE_DIR` | [your cache folder](../scan/#the-cache) | Where srcly keeps scans. |
| `SRCLY_MAX_ANALYSIS_WORKERS` | cores minus 1 | How many processes a scan uses. |
| `SRCLY_FINDINGS_TIMEOUT` | 60 to 900 seconds, by check | The time limit of one check, in seconds. |
| `SRCLY_DATAFLOW_AUTO` | on | `0` stops the data-flow checks that the app runs after a scan. |
| `SRCLY_DATAFLOW_TIMEOUT` | by request | The time limit of one data-flow request, in seconds. |
| `SRCLY_DATAFLOW_MEMORY_MB` | `2560` | The memory limit of the data-flow engine. `0` removes it. |

## When something is missing

| You see | Do this |
| --- | --- |
| Data flow says N/A | Install Node.js 18 or newer, or point `SRCLY_NODE` at one. |
| `tsc` or ESLint says "not installed" | Install the project's packages, so that `node_modules/.bin` has the tool. |
| A check timed out | Raise `SRCLY_FINDINGS_TIMEOUT`, then run `report` with `--refresh`. |
| A used file is reported as unreachable | Add it to `[reachability]`. |
| Scripts or demos are ranked as code | Give the folder a class in `[classes]`. |
| Your ast-grep rules find nothing | Check that ast-grep is installed, and that the files in `.srcly/rules/` end in `.yml` or `.yaml`. |
| A metric says N/A | It does not apply to that file, or it was not measured. [Metrics](../metrics/#zero-or-na) explains the difference. |
