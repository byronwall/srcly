# TypeScript & JavaScript Analysis

## Overview

The analysis engine uses [tree-sitter](https://tree-sitter.github.io/tree-sitter/) to perform deep static analysis of TypeScript (`.ts`, `.tsx`) and JavaScript files. It goes beyond simple line counting to understand the semantic structure of the code, including function definitions, class hierarchies, and React component structures.

## Astro Components

An `.astro` file holds TypeScript and an HTML template in one file. A scanner finds the parts that hold code (`astro_regions` in `server/app/services/typescript/template_regions.py`). It needs no Astro grammar: a grammar would only find the same parts, and the code in them is TypeScript.

- **Frontmatter**: the TypeScript between the `---` fences. The TypeScript grammar parses it.
- **Template expressions**: each `{...}` in the template or in an attribute, on any tag (`define:vars` on `<style>` and `<script>` included). A `{/* comment */}` holds no code and is skipped. The TSX grammar parses each one as one expression, so a `.map()` callback is a scope and its JSX is read as JSX.
- **Inline scripts**: `<script>` blocks with no `type`, or with `module` or a JavaScript or TypeScript MIME type. A script with any other `type`, such as JSON-LD, is not code.

Each part is parsed at its own byte offsets in the file, so every line number, scope and marker points at the `.astro` source. HTML, `<style>` and HTML comments are not code. They count toward LOC only.

Astro compiles the frontmatter and template into one render function, so srcly reads each file as one scope, `(component)`, that holds every other scope. Every branch in the file counts on it, the inline scripts' module-level code included, so a scope's value and the lines Code View marks for it agree. A callback in the template or a function in the frontmatter is its own scope inside it.

Astro files get the TypeScript metrics (language `astro`). They get no React/Solid component metrics: those measure a component function's hooks and props.

## Svelte and Vue Components

`.svelte` and `.vue` files work the same way: the same scanner (`svelte_regions`, `vue_regions`) finds the code, each part is parsed in place, and the file is one `(component)` scope. They get the TypeScript metrics (languages `svelte` and `vue`).

- **Scripts**: every `<script>` with no `lang` or a JavaScript or TypeScript `lang` (Svelte's instance and module scripts, Vue's `<script>` and `<script setup>`). A script with another `lang`, such as CoffeeScript, is not code.
- **Svelte template**: each `{...}` in the template, in an attribute, and inside a quoted attribute value (`class="a {b}"`). In a block tag, only the expression is code: `x` in `{#if x}` and `{:else if x}`, `items` in `{#each items as item}`, `p` in `{#await p then v}`, and the expression of `{#key}`, `{@html}` and `{@render}`. `{@const a = b}` is a declaration. `{:else}`, `{/if}`, `{#snippet …}` and `{@debug …}` hold no expression.
- **Vue template**: each `{{ ... }}` interpolation, and the value of each directive: `:prop`/`v-bind`, `v-if`, `v-else-if`, `v-show`, `v-model`, `v-html` and the source of `v-for` (`items` in `item in items`). An `@event`/`v-on` value is parsed as statements, so `count++; save()` works. Slot props (`v-slot`, `#name`) are parameter lists, not code. A plain attribute value is never code, even when it holds `{{ }}`.

A template block that branches or loops adds 1 to the component's complexity: `{#if}`, `{:else if}` and `{#each}` in Svelte, `v-if`, `v-else-if` and `v-for` in Vue. Code View marks it on the block's expression with the block's name as the note, so `{#if}` reads like an `if`.
 The Imports, Symbols and Data flow views and the findings checkers do not read `.astro` files.

## Static Analysis

### Scope Detection

The analyzer builds a hierarchy of "scopes" to visualize code structure in the treemap. Supported scopes include:

- **Functions**: Declarations, expressions, arrow functions, and methods.
- **Classes & Interfaces**: Full support for object-oriented constructs.
- **Types**: Type aliases and interface definitions.
- **Object Literals**: Groups properties and methods within objects.
- **JSX/TSX**:
  - **Components**: Functional components are detected and named.
  - **Elements**: JSX elements that define inline functions or have complex logic are treated as scopes.
  - **Fragments**: Virtual `<fragment>` roots are created to group TSX structures within a function.

### Metrics Computed

Field-specific metrics are calculated and attached to the file and function nodes:

| Metric                    | Description                                                                  |
| ------------------------- | ---------------------------------------------------------------------------- |
| **LOC**                   | Physical Lines of Code (non-empty).                                          |
| **Cyclomatic Complexity** | Calculated using control flow keywords (`if`, `for`, `while`, `catch`, `&&`, |
| **Max Nesting Depth**     | The deepest level of nested control flow structures.                         |
| **Comment Lines**         | Total lines of comments (including block comments).                          |
| **TODO Count**            | Occurrences of `TODO` or `FIXME` in comments.                                |
| **Parameter Count**       | Number of arguments in function definitions.                                 |

### TypeScript-Specific Metrics

- **Type/Interface Count**: Number of type definitions.
- **Any Usage**: Counts of explicit `any` types.
- **Ignore Count**: Counts of `@ts-ignore` and `@ts-expect-error` directives.
- **Import Coupling**: Number of unique external modules imported.
- **Export Count**: Number of exported symbols (named and default).

### React/TSX Metrics

- **Prop Count**: Number of props passed to JSX elements.
- **UseEffect Count**: Number of `useEffect` hooks used.
- **Anonymous Handlers**: Inline arrow functions used in event handlers (e.g., `onClick={() => ...}`).
- **Render Branching**: Ternary or logical operators used within JSX expressions.
- **Hardcoded Strings**: Volume of raw string literals inside JSX.

## Dependency Analysis

The analyzer extracts import and export statements to understand module coupling:

- **Imports**: Resolves source paths and imported symbols (named or default). Ignores `import type` to focus on runtime dependencies.
- **Exports**: Identifies named exports (`export const x = ...`) and default exports.

## Optimization & Extensibility

### Single-Pass Analysis

The analysis engine uses a **single-pass visitor pattern** to maximize performance. Instead of traversing the AST multiple times for different metrics (which becomes exponentially slower with large files), `_scan_nodes` makes one pass over the nodes that some metric counts. A tree-sitter query (`server/app/services/visit.py`) finds those nodes in C, so punctuation and identifiers never become Python objects. The Python and Markdown analyzers work the same way.

During this single traversal, it:

1. Updates file-level metrics (e.g., classes, exports, imports).
2. Maintains a stack of `active_scopes` to attribute code to the correct function/container.
3. Calculates complexity, nesting, and TSX-specific metrics for the current scope.
4. Detects new scopes (functions, interfaces, etc.) and pushes them onto the stack.

### How to Add a New Metric

To add a new metric, you must integrate it into the single-pass traversal. Do **not** create a new recursive method.

1. **Define the Metric**: Add the field to `FunctionMetrics` or `FileMetrics` in `app/services/analysis_types.py`.
2. **Initialize**:
    - For file-level metrics: Initialize the counter in `TreeSitterAnalyzer.analyze_file` (e.g. `self._file_new_metric = 0`).
    - For scope-level metrics: Initialize in `_create_scope_metrics`.
3. **Visit the node**: If the metric counts a node type that is not in `_SCANNED` (or `COMPONENT_NODES` in `components.py`), add it. A type that is missing there is never visited.
4. **Implement Logic in `_visit`**:
    - Locate the `node_type` check relevant to your metric.
    - Update the file-level counter or `active_scopes[-1]['metrics'].new_metric`.
5. **Expose**: Update the return value in `analyze_file` to include your new file-level metric.
