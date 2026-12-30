# How a scan works

A scan reads your files on your machine and measures them. Nothing is uploaded, and nothing is written to your repository. This page says which files srcly reads, what each language gets, and where the result is kept.

## Which files it reads

In a Git repository, srcly reads the files that Git tracks, and new files that Git does not ignore. It skips lockfiles, JSON, images and other binary files, and folders such as `node_modules`, `dist` and `build`. Outside Git, it walks the folder and follows `.gitignore`.

The **Imports** and **Symbols** graphs read JavaScript, TypeScript and Python files up to 1 MB. They leave out `.d.ts` files.

## What each language gets

| Files | Size and complexity | More |
| --- | --- | --- |
| TypeScript, JavaScript | Yes | Components, nesting, cognitive complexity, imports, symbols, data flow, srcly's rules, `tsc` and ESLint |
| Python | Yes | Nesting, cognitive complexity, imports, symbols, data flow, Ruff |
| Astro, Svelte, Vue | The script part | Nesting |
| CSS, SCSS | Size | srcly's UI rules |
| Markdown, notebooks | Size | Sections or cells |
| Go, Rust, Java, C++, C# and other languages that [Lizard](https://github.com/terryyin/lizard) reads | Yes | Function length and parameters |

In TypeScript, complexity starts at 1. Each `if`, loop, `catch`, `?:`, `case`, `&&`, `||`, `??` and logical assignment adds 1.

A function inside a function is its own tile. The lines of the outer function that remain are a tile too, so no line is counted twice.

## The checks

After the scan, srcly runs the [checks](../findings/#which-checks-run) in the background, each with a time limit. A check that is missing, fails or runs out of time leaves its files as N/A, with the reason.

## The cache

srcly keeps the last 20 repositories in your cache folder:

- macOS: `~/Library/Caches/srcly/analysis`
- Linux: `~/.cache/srcly/analysis`, or under `$XDG_CACHE_HOME`
- Windows: `%LOCALAPPDATA%\srcly\Cache\analysis`

`SRCLY_CACHE_DIR` moves it. A scan is used again while no file, and not srcly itself, has changed. `--refresh` scans again and reruns the checks. You can delete the folder at any time.

Every headless answer ends with an `Analysis:` line. It says whether the scan was new or reused, the Git commit, the files with uncommitted changes, and which checks ran.

## The local API

The app talks to a small HTTP server on your machine. You can call it too:

| Request | What it does |
| --- | --- |
| `GET /api/analysis?path=…` | The analysis tree. It scans only when a file changed. |
| `GET /api/analysis/context` | The root folder, with estimated file and folder counts. |
| `GET /api/analysis/dependencies?path=…` | The import graph. |
| `POST /api/analysis/refresh?path=…` | Scan again. |
| `POST /api/scans` | Start a scan, or join the one that runs. The body is `{"path": "…", "force": false}`. |
| `GET /api/scans/{id}` | Its progress. Add `/events` for a stream, or `/result` for the tree. |
| `DELETE /api/scans/{id}` | Cancel it. |
| `GET /api/files/content?path=…` | The text of one file. |
| `GET /api/files/suggest?path=…` | The contents of a folder, for a path picker. |

The API can change in any release. For a script, prefer the [commands](../cli/).
