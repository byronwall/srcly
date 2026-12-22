# Generic Analysis & Lizard Support

## Overview

For languages without a dedicated analyzer (e.g., Java, C++, Go), the system falls back to [Lizard](https://github.com/terryyin/lizard), a language-agnostic Cyclomatic Complexity analyzer. TypeScript, JavaScript, Astro, Svelte, Vue, Python, CSS, Markdown and notebooks have their own analyzers (`analyze_single_file` in `server/app/services/analysis.py`).

## Catch-All Analysis

### Supported Languages

Lizard supports a wide variety of languages including:

- Java
- C/C++
- C#
- Go
- Rust
- Ruby
- Swift
- PHP

### Metrics

For these languages, metrics are limited to what Lizard provides:

- **NLOC**: Non-Comment Lines of Code.
- **CCN**: Cyclomatic Complexity Number.
- **Token Count**: Number of tokens in the code.
- **Parameter Count**: Number of function parameters.

### Structure

- **File Level**: Aggregate stats for the file.
- **Function Level**: Lizard identifies functions and methods, providing a basic 1-level deep list of functions. Nested functions or classes are often flattened or not fully detected depending on the language support in Lizard.

### Closures differ by reader

Each language has its own Lizard reader, and they disagree on a closure inside a named function. Measured with Lizard 1.24.1 on one function that holds a closure with one `if`:

| Reader | Functions | Where the closure's branch counts |
| --- | --- | --- |
| Go | 2: `outer` (CCN 1) and an unnamed one (CCN 2) | the closure's own function |
| Java, C++, C#, PHP, Ruby, Rust, Swift | 1: `outer` (CCN 2) | the enclosing function |

So the same code has one more function, and a lower worst CCN, in Go than in Java. Compare function counts and per-function CCN across these languages with care. srcly does not correct for it: a fix belongs in Lizard's readers, not in srcly. The analyzers srcly owns (TypeScript, JavaScript, Python) list each closure as a function nested in its holder, with its own CCN.

## Ignore Logic

The analysis engine respects exclusion rules to avoid scanning unrelated files (dependencies, build artifacts, etc.).

### .gitignore Support

- The system parses `.gitignore` files relative to the repository root.
- Supports nested `.gitignore` files in subdirectories.
- Implements standard git-style matching (wildcards, negations).

### Built-in Ignores

The following are automatically ignored via configuration:

- **Directories**: `.git`, `node_modules`, `venv`, `__pycache__`, `.pytest_cache`, `dist`, `build`, `coverage`.
- **Files**: `.DS_Store`, `package-lock.json`, `yarn.lock`.
- **Extensions**: Binary files (images, zips) are skipped for analysis to save performance, though they may appear in file listings.
