from pathlib import Path

import pytest

from app.services.findings.reachability import analyze


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_reachability_follows_imports_and_config_strings(tmp_path: Path) -> None:
    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app", "scripts": {"seed": "tsx tools/seed.ts"}}')
    _write(app / "vite.config.ts", 'export default { routes: { "/ws/jobs": "./src/ws/jobs.ts" } };\n')
    _write(
        app / "vitest.config.ts",
        'import { resolve } from "path";\nexport default { alias: { "server-only": resolve(__dirname, "src/test/server-only.ts") } };\n',
    )
    _write(app / "src" / "routes" / "index.tsx", 'import { format, forBoth } from "../lib/barrel";\nimport { other } from "../lib/b";\nimport { kept } from "../lib/c";\nexport default () => format(other, forBoth + kept);\n')
    _write(app / "src" / "lib" / "barrel.ts", 'export * from "./a";\nexport { passed } from "./c";\n')
    # Only the barrel names `passed`: dropping its `export` would break the barrel.
    _write(app / "src" / "lib" / "c.ts", "export const passed = 1;\nexport const kept = passed;\n")
    _write(
        app / "src" / "lib" / "a.ts",
        "export function format(a: number, b: number) { return a + b + local; }\n"
        "export const local = 1;\n"
        "export const forTests = 2;\n"
        "export const forBoth = 3;\n",
    )
    # Shares the name `format` with a.ts; only a.ts's is imported.
    _write(app / "src" / "lib" / "b.ts", "export const other = 1;\nexport function format() {}\n")
    # A test's own `export *` is no public surface: `forTests` stays test-only.
    _write(app / "src" / "lib" / "a.test.ts", 'import { forTests, forBoth } from "./a";\nexport * from "./a";\nforTests + forBoth;\n')
    _write(app / "src" / "lib" / "dead.ts", "export const dead = 1;\n")
    _write(app / "src" / "ws" / "jobs.ts", "export default {};\n")
    _write(app / "src" / "test" / "server-only.ts", "export {};\n")
    _write(app / "tools" / "seed.ts", "export {};\n")
    # A package entry's public surface: names it re-exports, by name or through `export *` (here two deep), stay exported.
    # 30 `export *` lines before it: a wide barrel (`@pandacss/shared` has 45) must not cut the walk short.
    for i in range(30):
        _write(app / "src" / "lib" / f"w{i}.ts", f"export const w{i} = {i};\n")
    wide = "".join(f'export * from "./lib/w{i}";\n' for i in range(30))
    _write(app / "src" / "index.ts", wide + 'export * from "./lib/pub";\nexport { named } from "./lib/named";\n')
    _write(app / "src" / "lib" / "pub.ts", 'export * from "./api";\n')
    _write(app / "src" / "lib" / "api.ts", "export function outer() { return inner(); }\nexport function inner() { return 1; }\n")
    _write(app / "src" / "lib" / "named.ts", "export const named = 1;\n")

    got = {(Path(f.path).relative_to(app).as_posix(), f.rule, f.line) for f in analyze(tmp_path)}

    assert got == {
        ("src/lib/dead.ts", "unreachable-file", 1),
        ("src/lib/a.ts", "export-used-in-file-only", 2),
        ("src/lib/a.ts", "test-only-export", 3),
        ("src/lib/b.ts", "unused-export", 2),
        ("src/lib/c.ts", "unused-export", 1),
    }


def test_no_entries_means_not_analyzed(tmp_path: Path) -> None:
    _write(tmp_path / "lib" / "a.ts", "export const a = 1;\n")
    _write(tmp_path / "lib" / "A.vue", '<script>\nimport { b } from "~lib/b";\n</script>\n')
    assert analyze(tmp_path) is None


def test_browser_extension_files_and_documented_scripts_are_entries(tmp_path: Path) -> None:
    """A manifest's scripts, its pages' scripts and injected files are reached; so is a script a doc names."""
    root = tmp_path.resolve()
    _write(root / "app" / "package.json", '{"name": "app"}')
    _write(root / "app" / "src" / "index.ts", 'import "./guide";\n')
    _write(root / "app" / "scripts" / "browser" / "example-check.mjs", "export {};\n")
    _write(root / "app" / "scripts" / "browser" / "forgotten.mjs", "export {};\n")
    # A longer name that holds the documented path is not the documented file.
    _write(root / "app" / "scripts" / "browser" / "example-check.mjsx.ts", "export {};\n")
    _write(root / "app" / "docs" / "checks.md", "Copy it: `cp scripts/browser/example-check.mjs tmp/`, or run other-scripts/browser/forgotten.mjs\n")
    # Two packages with the same script path: naming one in full keeps only that one.
    _write(root / "packages" / "api" / "scripts" / "db" / "seed.ts", "export {};\n")
    _write(root / "packages" / "web" / "scripts" / "db" / "seed.ts", "export {};\n")
    _write(root / "README.md", "Run packages/api/scripts/db/seed.ts.\n")
    # Files that are run, not imported: a doc's command (a fenced line or a code span), the script's own comment,
    # a shebang, a `?raw` import, Vite's `ssrLoadModule` and a bench file. Prose that says "node" runs nothing.
    _write(root / "app" / "docs" / "data.md", "Each node in tools/graph.ts is a point. Lint: `node node_modules/.bin/eslint tools/linted.ts`\n\n```sh\npnpm --filter app exec node --experimental-strip-types tools/prepare/wine.ts\n```\n")
    _write(root / "app" / "tools" / "prepare" / "wine.ts", "export {};\n")
    _write(root / "app" / "tools" / "graph.ts", "export {};\n")
    _write(root / "app" / "tools" / "linted.ts", "export {};\n")
    _write(root / "app" / "tools" / "solo.ts", "/**\n *   node --experimental-strip-types solo.ts <out.csv>\n */\nconsole.log(1);\n")
    _write(root / "app" / "tools" / "cli.ts", "#!/usr/bin/env node\nconsole.log(1);\n")
    _write(root / "app" / "src" / "guide.ts", 'import source from "./Example.tsx?raw";\nexport const guide = source;\n')
    _write(root / "app" / "src" / "Example.tsx", 'import { shown } from "./shown";\nexport function Example() { return shown; }\n')
    _write(root / "app" / "src" / "shown.ts", "export const shown = 1;\n")  # only the text imports it: nothing runs it
    _write(root / "app" / "vite.config.ts", 'export default { plugins: [{ load: (server) => server.ssrLoadModule("/src/prerender.tsx") }] };\n')
    _write(root / "app" / "src" / "prerender.tsx", "export function render() {}\n")
    _write(root / "app" / "src" / "plan.bench.ts", "export {};\n")
    ext = root / "extension"
    _write(
        ext / "manifest.json",
        '{"manifest_version": 3, "background": {"service_worker": "src/background.js"}, "action": {"default_popup": "ui/popup.html"},'
        ' "web_accessible_resources": [{"resources": ["src/shared/*.js"]}],'
        ' "permissions": ["storage"], "externally_connectable": {"ids": ["*"]}}',
    )
    # The page's script resolves from the page: `ui/popup.js`, not the unused `popup.js` at the root.
    _write(ext / "ui" / "popup.html", '<!-- <script src="../popup.js"></script> -->\n<script type="module" src = ./popup.js?v=1></script>\n')
    _write(ext / "ui" / "popup.js", "document.title = 'x';\n")
    _write(ext / "popup.js", "document.title = 'unused';\n")
    # Every source file is below the manifest's folder.
    _write(ext / "src" / "background.js", 'import { post } from "./api-client.js";\nchrome.scripting.executeScript({ target: {}, /* files: ["src/older.js"] */ files: ["src/content.js"] });\npost();\n')
    _write(ext / "src" / "api-client.js", "export function post() {}\n")
    _write(ext / "src" / "content.js", "document.title = 'y';\n")
    _write(ext / "src" / "shared" / "deep" / "page.js", "document.title = 'w';\n")
    # A permission name is no path.
    _write(ext / "storage" / "index.js", "document.title = 'v';\n")
    # A `files` list that is no injection call adds no entry.
    _write(ext / "src" / "old.js", 'const pack = { files: ["src/older.js"] };\n')
    _write(ext / "src" / "older.js", "document.title = 'z';\n")
    # A manifest.json that is not an extension manifest adds no entry.
    _write(root / "web" / "manifest.json", '{"name": "pwa", "start_url": "loose.js"}')
    _write(root / "web" / "loose.js", "export {};\n")

    found = analyze(root)
    got = sorted(Path(f.path).relative_to(root).as_posix() for f in found if f.rule == "unreachable-file")

    assert not [f for f in found if f.path.endswith("Example.tsx")]  # its text is used, not its exports
    assert got == [
        "app/scripts/browser/example-check.mjsx.ts",
        "app/scripts/browser/forgotten.mjs",
        "app/src/shown.ts",
        "app/tools/graph.ts",
        "app/tools/linted.ts",
        "extension/popup.js",
        "extension/src/old.js",
        "extension/src/older.js",
        "extension/storage/index.js",
        "packages/web/scripts/db/seed.ts",
        "web/loose.js",
    ]



def test_extension_entries_through_options_base_href_page_globs_and_quoted_doc_paths(tmp_path: Path) -> None:
    """#670 #681 #682 #683: each of these files is loaded, so none is in the delete plan."""
    root = tmp_path.resolve()
    ext = root / "extension"
    _write(
        ext / "manifest.json",
        '{"manifest_version": 3, "background": {"service_worker": "src/worker.js"}, "action": {"default_popup": "ui/popup.html"},'
        ' "web_accessible_resources": [{"resources": ["ui/*.html"]}]}',
    )
    # #670: the injected file is named in a const options object, not in the call.
    _write(ext / "src" / "worker.js", 'const options = { target: { tabId: 1 }, files: ["src/live.js"] };\nchrome.scripting.executeScript(options);\n')
    _write(ext / "src" / "live.js", "document.title = 'live';\n")
    # #682: the page's <base href> moves its scripts to `assets/`.
    _write(ext / "ui" / "popup.html", '<base href="/assets/">\n<script src="main.js"></script>\n')
    _write(ext / "assets" / "main.js", "document.title = 'main';\n")
    _write(ext / "ui" / "main.js", "document.title = 'not loaded';\n")
    # #681: a glob exposes `ui/help.html`, which loads `../src/help.js`.
    _write(ext / "ui" / "help.html", '<script src="../src/help.js"></script>\n')
    _write(ext / "src" / "help.js", "document.title = 'help';\n")
    # #683: a quoted script path with a space.
    _write(root / "README.md", 'Build: `node "scripts/sub/build assets.js"`\n')
    _write(root / "scripts" / "sub" / "build assets.js", "console.log(1);\n")
    _write(root / "scripts" / "sub" / "forgotten.js", "console.log(1);\n")

    found = analyze(root)
    got = sorted(Path(f.path).relative_to(root).as_posix() for f in found if f.rule == "unreachable-file")

    assert got == ["extension/ui/main.js", "scripts/sub/forgotten.js"]


def test_a_node_preload_is_no_main_script(tmp_path: Path) -> None:
    """#713: `node --import <preload> ... <script>` runs the preload and the script; the script's own arguments run nothing."""
    app = tmp_path.resolve() / "adapter-kit"
    _write(app / "package.json", '{"name": "kit"}')
    _write(app / "src" / "index.ts", "export {};\n")
    _write(
        app / "README.md",
        "```sh\nnode --import ./probes/d2-deny-network.mjs --import tsx probes/d2-probe.mts --out probes/d2-args.ts\n"
        "node -r ./probes/hook.cjs --env-file .env probes/run.ts\n"
        "node --eval \"import('./probes/evaled.ts')\"\n```\n",
    )
    for name in ("d2-deny-network.mjs", "d2-probe.mts", "d2-args.ts", "hook.cjs", "run.ts", "evaled.ts"):
        _write(app / "probes" / name, "export {};\n")

    got = sorted(Path(f.path).name for f in analyze(app) if f.rule == "unreachable-file")

    assert got == ["d2-args.ts", "evaled.ts"]


def _vite_site(root: Path) -> None:
    """diagram-studio's site: a Vite root with no package.json, served by a config at the package root."""
    _write(root / "package.json", '{"name": "studio", "scripts": {"site:build": "vite build -c vite.site.config.ts && node scripts/site-pages.ts", "docs:dev": "vite --port 5174 docs-site"}}')
    _write(root / "src" / "main.ts", "export {};\n")
    _write(root / "vite.site.config.ts", "import { defineConfig } from 'vite';\nexport default defineConfig({ root: 'site', build: { outDir: '../dist-site' } });\n")
    _write(root / "site" / "index.html", '<div id="root"></div>\n<script type="module" src="./main.tsx"></script>\n')
    _write(root / "site" / "main.tsx", 'import { Shell } from "./Shell";\nShell();\n')
    _write(root / "site" / "Shell.tsx", "export function Shell() {}\n")
    _write(root / "site" / "docs" / "content.ts", "export const pages = [];\n")
    _write(root / "site" / "dead.ts", "export {};\n")
    _write(
        root / "scripts" / "site-pages.ts",
        "import { createServer } from 'vite';\nconst server = await createServer({ configFile: 'vite.site.config.ts' });\n"
        "const docs = await server.ssrLoadModule('/docs/content.ts');\n",
    )
    # A root named on the command line, and a page that names its script from the Vite root.
    _write(root / "docs-site" / "index.html", '<script type="module" src="/app/boot.ts"></script>\n')
    _write(root / "docs-site" / "app" / "boot.ts", "export {};\n")


def test_a_vite_root_without_a_package_json_has_its_page_scripts_and_ssr_modules(tmp_path: Path) -> None:
    """#714 and #715: `root: 'site'` serves site/index.html, and `ssrLoadModule('/docs/content.ts')` loads from that root."""
    root = tmp_path.resolve()
    _vite_site(root)

    got = sorted(Path(f.path).relative_to(root).as_posix() for f in analyze(root) if f.rule == "unreachable-file")

    assert got == ["site/dead.ts"]


def test_an_ssr_module_path_built_from_strings_is_read(tmp_path: Path) -> None:
    """#835: draftably's `prove-frameworks.ts` writes a script that calls `ssrLoadModule(${JSON.stringify(...)})` with a
    path built by `replace` on a `const` of two literals. A path srcly cannot read (a parameter) adds nothing."""
    root = tmp_path.resolve()
    _write(root / "package.json", '{"name": "studio", "scripts": {"prove": "node scripts/prove.ts"}}')
    _write(root / "scripts" / "prove.ts", (
        "import { existsSync, writeFileSync } from 'node:fs';\n"
        "const entry = existsSync('src/entry-server.tsx') ? '/src/entry-server.tsx' : '/src/entry-server.ts';\n"
        "writeFileSync('proof.mjs', `const vite = await createServer();\n"
        "await vite.ssrLoadModule(${JSON.stringify(entry.replace('entry-server', 'proof-server'))});`);\n"
        "export async function load(vite: { ssrLoadModule(p: string): unknown }, path: string) {\n"
        "  await vite.ssrLoadModule(path);\n"
        "  return vite.ssrLoadModule(true ? '/src/direct.ts' : `/src/direct.ts`);\n"
        "}\n"
    ))
    _write(root / "src" / "proof-server.tsx", "export const render = () => '';\n")
    _write(root / "src" / "direct.ts", "export {};\n")
    _write(root / "src" / "dead.ts", "export {};\n")

    got = sorted(Path(f.path).relative_to(root).as_posix() for f in analyze(root) if f.rule == "unreachable-file")

    assert got == ["src/dead.ts"]


def test_a_subfolder_scan_reads_the_evidence_outside_it(tmp_path: Path) -> None:
    """#716: a scan of a subfolder lists exactly what a scan of the repository lists there, for every reach rule."""
    import subprocess

    root = tmp_path.resolve()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    _vite_site(root)
    # A published entry in the root package.json (Draftably's `runtime/host.ts`), and its import through a root tsconfig alias.
    _write(root / "package.json", '{"name": "studio", "exports": {"./host": "./src/runtime/host.ts"}, "scripts": {"site:build": "vite build -c vite.site.config.ts && node scripts/site-pages.ts", "docs:dev": "vite --port 5174 docs-site"}}')
    _write(root / "tsconfig.json", '{"compilerOptions": {"baseUrl": ".", "paths": {"~/*": ["./src/*"]}}}')
    _write(root / "src" / "runtime" / "host.ts", 'import { mount } from "~/editor/mount";\nexport const host = mount;\n')
    _write(root / "src" / "editor" / "mount.tsx", "export const mount = 1;\n")
    _write(root / "src" / "runtime" / "dead.ts", "export {};\n")
    # Only a test outside the scanned folder imports it.
    _write(root / "test" / "util.test.ts", 'import { util } from "../src/runtime/util";\nutil();\n')
    _write(root / "src" / "runtime" / "util.ts", "export const util = () => 1;\n")
    # A run command documented in a sibling package (explorEDA's apps/data-samples).
    _write(root / "apps" / "data-samples" / "package.json", '{"name": "samples"}')
    _write(root / "apps" / "data-samples" / "src" / "index.ts", "export {};\n")
    _write(root / "apps" / "data-samples" / "yield_gap.ts", "export {};\n")
    _write(root / "apps" / "data-samples" / "old.ts", "export {};\n")
    _write(root / "apps" / "app" / "README.md", "Load the samples: `node apps/data-samples/yield_gap.ts`\n")
    # A production module that a test outside the folder also imports: its use of `label` is production use.
    _write(root / "src" / "runtime" / "host.ts", 'import { mount } from "~/editor/mount";\nimport { panel } from "./panel";\nexport const host = [mount, panel];\n')
    _write(root / "src" / "runtime" / "panel.ts", 'import { label } from "./label";\nexport const panel = label;\n')
    _write(root / "src" / "runtime" / "label.ts", "export const label = 1;\n")
    _write(root / "test" / "panel.test.ts", 'import { panel } from "../src/runtime/panel";\npanel;\n')
    # A script outside the folder imports one name; the file's other export is used only in its own file.
    _write(root / "scripts" / "tokens.ts", 'import { highlight } from "../site/highlight";\nhighlight();\n')
    _write(root / "site" / "highlight.ts", "export type Kind = 1;\nexport const highlight = (k?: Kind) => k;\n")
    _write(root / "site" / "main.tsx", 'import { Shell } from "./Shell";\nimport { highlight } from "./highlight";\nShell(); highlight();\n')

    def found(scan: Path) -> list[tuple[str, int, str]]:
        return sorted((Path(f.path).relative_to(root).as_posix(), f.line, f.rule) for f in analyze(scan) or [])

    whole = found(root)
    assert [p for p, _, rule in whole if rule == "unreachable-file"] == ["apps/data-samples/old.ts", "site/dead.ts", "src/runtime/dead.ts"]
    assert ("site/highlight.ts", 1, "export-used-in-file-only") in whole
    for sub in ("src", "src/runtime", "src/editor", "site", "site/docs", "apps/data-samples", "scripts"):
        assert found(root / sub) == [hit for hit in whole if hit[0].startswith(sub + "/")], sub
    if (root / "SRC").is_dir():
        # A case-insensitive volume (macOS): `srcly findings SRC/Runtime` is the folder src/runtime.
        got = sorted((Path(f.path).relative_to(root).as_posix(), f.line, f.rule) for f in analyze(root / "SRC" / "Runtime") or [])
        assert got == [hit for hit in whole if hit[0].startswith("src/runtime/")]

def test_each_public_name_of_one_binding_is_its_own_export(tmp_path: Path) -> None:
    """#688: an importer of `a` does not hide the unused `spare`. #686: a specifier's advice is to delete it from the clause."""
    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "pair.ts", "export const a = 1;\nexport { a as spare };\n")
    _write(app / "src" / "own.ts", "const option = 1;\nexport const read = () => option;\nexport { option as renamed };\n")
    _write(app / "src" / "index.ts", 'import { a } from "./pair";\nimport { read } from "./own";\nread(a);\n')

    got = {(Path(f.path).name, f.line, f.rule): f.message for f in analyze(tmp_path)}
    assert got == {
        ("pair.ts", 2, "unused-export"): "`spare` is never imported, but its binding is used as `a`: delete it from the `export { }` clause",
        ("own.ts", 3, "export-used-in-file-only"): "`renamed` is used only in this file: delete it from the `export { }` clause",
    }


def test_a_binding_imported_as_the_default_is_not_never_used(tmp_path: Path) -> None:
    """#1030: `export const X` and `export default X`, imported as the default: the binding is used, only the name is not."""
    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "Toc.tsx", "export const Toc = () => 1;\nexport default Toc;\n")
    _write(app / "src" / "index.ts", 'import Toc from "./Toc";\nToc();\n')

    found = analyze(tmp_path)
    got = {(Path(f.path).name, f.line, f.rule): f.message for f in found}
    assert got == {("Toc.tsx", 1, "unused-export"): "`Toc` is never imported, but its binding is used as `default`: drop `export`"}
    fix = next(f.fix for f in found if f.path.endswith("Toc.tsx"))
    assert fix and fix["title"] == "drop `export` from `Toc`"


def test_messages_name_the_right_action(tmp_path: Path) -> None:
    """A re-export clause has no `export` to drop, and a test-only export says whether its file still needs the code."""
    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "rank.ts", "export const rankBetween = 1;\n")
    _write(app / "src" / "group.ts", 'import { rankBetween } from "./rank";\nexport { rankBetween };\nexport const g = rankBetween;\n')
    _write(app / "src" / "lib.ts", "export function used() { return inner(); }\nexport function inner() { return 1; }\nexport function lone() { return 2; }\n"
        "export const retry = 1;\nexport const again = (retry: number) => retry + 1;\n"
        "export type Element = {};\nexport const el = (): JSX.Element => null;\n"
        # #687: a call to itself is no use by the file; a namespace merged into a function is a second binding.
        "export function walk(n: number): number { return n ? walk(n - 1) : 0; }\n"
        "export function tag() {}\nexport namespace tag { export const x = 1; }\n")
    _write(app / "src" / "lib.test.ts", 'import { inner, lone, retry, Element, walk, tag } from "./lib";\nimport { spare } from "./alias";\ninner(); lone(); spare; retry;\n')
    _write(app / "src" / "alias.ts", 'import { rankBetween } from "./rank";\nexport { rankBetween as spare };\n')
    # A destructured local in an `export { }` clause is the file's own; a default export of a local is no use of it.
    _write(app / "src" / "own.ts", "const [item] = [1];\nconsole.log(item);\nconst feature = 1;\nexport { item };\nexport default feature;\n")
    _write(app / "src" / "index.ts", 'import "./group";\nimport "./alias";\nimport "./own";\nimport { used } from "./lib";\nimport { box } from "./plan";\nused(); box();\n')
    # The type of an export another file uses needs `Domain` (through `make`, whose name it never needs). In a
    # package that writes `.d.ts` files, dropping its `export` breaks the build (TS4058); in an app it does not.
    plan = "export interface Domain { n: number }\nexport function box() { return { d: make() }; }\nfunction make(): Domain { return { n: 1 }; }\n" \
        "export type Free = string;\nconst free: Free = '';\nconsole.log(free);\n"
    _write(app / "src" / "plan.ts", plan)
    lib = tmp_path.resolve() / "lib"
    _write(lib / "package.json", '{"name": "lib", "main": "src/index.ts", "types": "src/index.ts"}')
    _write(lib / "src" / "index.ts", 'import { box } from "./plan";\nexport const boxed = () => box().d;\n')
    _write(lib / "src" / "plan.ts", plan)

    found = analyze(tmp_path)
    got = {(Path(f.path).name, f.line, f.rule): f.message for f in found}
    fixed = {(Path(f.path).parts[-3], f.line) for f in found if f.rule == "export-used-in-file-only" and f.fix}
    assert fixed == {("app", 1), ("app", 4), ("lib", 4)}
    held = [f.message for f in found if f.rule == "export-used-in-file-only" and not f.fix and "plan.ts" in f.path]
    assert held == ["`Domain` is used only in this file, but keep `export`: the type of `box` uses it, and declaration output can need the name (TS4058)"]

    assert got[("group.ts", 2, "unused-export")].endswith("is never imported from this file: delete it from the clause")
    assert got[("alias.ts", 2, "test-only-export")] == "`spare` is imported only by tests; no production code uses it"
    assert got[("own.ts", 4, "export-used-in-file-only")] == "`item` is used only in this file: delete it from the `export { }` clause"
    assert got[("own.ts", 3, "unused-export")] == "`default` is exported but never used"
    # A parameter of the same name: which `retry` the arrow reads is not resolved, so neither claim.
    assert got[("lib.ts", 4, "test-only-export")] == "`retry` is imported only by tests"
    assert got[("lib.ts", 6, "test-only-export")] == "`Element` is imported only by tests; no production code uses it"
    assert got[("lib.ts", 2, "test-only-export")] == "`inner` is imported only by tests; its own file uses it too"
    assert got[("lib.ts", 3, "test-only-export")] == "`lone` is imported only by tests; no production code uses it"
    assert got[("lib.ts", 8, "test-only-export")] == "`walk` is imported only by tests; no production code uses it"
    assert got[("lib.ts", 9, "test-only-export")] == "`tag` is imported only by tests"


def test_a_published_library_keeps_its_api_through_its_build_config(tmp_path: Path) -> None:
    """`exports` names `dist/`; the build config's entry object (from a JSON file it imports) maps it back to source."""
    root = tmp_path.resolve()
    lib = root / "packages" / "lib"
    _write(root / "package.json", '{"name": "repo", "private": true}')
    _write(
        lib / "package.json",
        '{"name": "lib", "main": "./dist/Main.cjs", "exports": {".": {"types": "./dist/Main.d.ts", "import": "./dist/Main.js"},'
        ' "./core": "./dist/core.js", "./charts/*": "./dist/charts/*.js"}}',
    )
    _write(lib / "entries.json", '{"entries": {"Main": "src/components/Main.tsx", "core": "src/charts/registry.ts", "charts/bar": "src/charts/bar/definition.ts"}}')
    _write(lib / "tsup.config.ts", 'import { entries } from "./entries.json";\nexport default { entry: entries, outDir: "dist" };\n')
    _write(lib / "src" / "components" / "Main.tsx", 'export { formatDsl } from "../lib/dsl";\nexport function Main() { return null; }\n')
    _write(lib / "src" / "lib" / "dsl.ts", "export const formatDsl = 1;\nexport const internal = 2;\nexport const viaName = 3;\n")
    _write(lib / "src" / "charts" / "registry.ts", "export function registerChart() {}\n")
    _write(lib / "src" / "charts" / "bar" / "definition.ts", "export const barChart = {};\n")
    _write(lib / "src" / "lib" / "dead.ts", "export const dead = 1;\n")
    # An app imports the library by its package name: a deep path and, as a whole, the root entry.
    app = root / "apps" / "web"
    _write(app / "package.json", '{"name": "web"}')
    _write(
        app / "src" / "main.ts",
        'import { viaName } from "lib/src/lib/dsl";\nimport { panel } from "formats/panel";\nvoid import("lib").then((m) => m.Main(viaName, panel));\n',
    )

    # Outputs in `dist/` itself and in one folder per module format, and no config that maps them. `dist/panel/` is no format folder: it is not `src/index.ts`.
    formats = root / "packages" / "formats"
    _write(
        formats / "package.json",
        '{"name": "formats", "exports": {".": "./dist/esm/index.js", "./utils": {"types": "./dist/types/utils.d.ts", "require": "./dist/cjs/utils.cjs"},'
        ' "./hooks/*": "./dist/esm/production/hooks/*.js", "./panel": "./dist/panel/index.js",'
        ' "./flat/a": "./dist/flat/a.js", "./deep/b": {"require": "./dist/cjs/deep/b.cjs"}}}',
    )
    for name in ("index", "utils", "hooks/use", "panel", "flat/a", "deep/b", "dead"):
        _write(formats / "src" / f"{name}.ts", f"export const {name.split('/')[-1]} = 1;\n")

    # A package with no `src/` (`tldts-core`): its outputs come from the files beside its package.json.
    flat = root / "packages" / "flat"
    _write(flat / "package.json", '{"name": "flat", "main": "dist/cjs/index.js", "module": "dist/es6/index.js", "exports": {"./panel": "./dist/panel/util.js"}}')
    _write(flat / "index.ts", "export const flat = 1;\n")
    _write(flat / "util.ts", "export const util = 1;\n")

    # A package with no source of its own, built from the shared `src/`: its declarations mirror that tree.
    _write(root / "packages" / "runtime" / "package.json", '{"name": "runtime", "exports": {"./host": {"types": "./dist/types/src/runtime/host.d.ts"}}}')
    _write(root / "src" / "runtime" / "host.ts", 'export type EventName = "open";\nexport function on(name: EventName) { return name; }\n')

    # An example outside the workspace installs the published build: its import is no use of the source.
    _write(root / "pnpm-workspace.yaml", 'packages:\n  - "packages/*"\n  - "apps/*"\n')
    _write(root / "integration" / "demo" / "package.json", '{"name": "demo", "dependencies": {"lib": "file:lib.tgz"}}')
    _write(root / "integration" / "demo" / "src" / "main.ts", 'import { internal } from "lib/src/lib/dsl";\nvoid internal;\n')

    got = {(Path(f.path).relative_to(root).as_posix(), f.rule, f.line) for f in analyze(root)}

    # `internal` stays unused: the whole-module import of "lib" uses what Main.tsx exports, not every name of dsl.ts.
    assert got == {
        ("packages/lib/src/lib/dsl.ts", "unused-export", 2),
        ("packages/lib/src/lib/dead.ts", "unreachable-file", 1),
        ("packages/formats/src/dead.ts", "unreachable-file", 1),
        ("packages/flat/util.ts", "unreachable-file", 1),
    }


def test_a_second_check_sets_each_reach_finding_tier(tmp_path: Path) -> None:
    """explorEDA's shapes (TASK-0123): hand-run data scripts named by a data file, test seams."""
    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "index.ts", 'import { edgeScrollSpeed } from "./drag";\nimport { stats } from "./stats";\nimport { profile } from "./profiles";\nimport { rows } from "./rows";\nedgeScrollSpeed(); stats(); profile(); rows();\n')
    # Live: named by a data file (not a command the graph reads), and what it imports without an extension (closure).
    _write(app / "public" / "datasets" / "sources.json", '{"battery": "data-samples/battery_day.ts"}\n')
    _write(app / "data-samples" / "battery_day.ts", 'import { load } from "./prepare/shared";\nload();\n')
    _write(app / "data-samples" / "prepare" / "shared.ts", "export const load = () => 1;\n")
    _write(app / "data-samples" / "yield_gap.ts", "// Usage: pnpm tsx data-samples/yield_gap.ts\nexport {};\n")
    # Dead: only a docs/ page and another dead file name them.
    _write(app / "src" / "hooks" / "use-mobile.ts", 'import { cloneDeep } from "./cloneDeep";\nexport const m = cloneDeep(1);\n')
    _write(app / "src" / "hooks" / "cloneDeep.ts", "export const cloneDeep = (x: number) => x;\n")
    _write(app / "docs" / "hooks.md", "See `src/hooks/use-mobile.ts`.\n")
    # #743: live, named only by code in a docs/ folder (the graph skips docs/ code as sample data).
    _write(app / "docs" / "site" / "build.ts", 'import "../../src/widgets/table-view.ts";\n')
    _write(app / "src" / "widgets" / "table-view.ts", "export {};\n")
    # A test seam (the file uses it) and test-only code (it does not).
    _write(app / "src" / "drag.ts", "export const edgeScrollSpeed = () => speed();\nexport const speed = () => 1;\nexport const unusedHelper = () => 2;\n")
    _write(app / "src" / "drag.test.ts", 'import { speed, unusedHelper } from "./drag";\nspeed(); unusedHelper();\n')
    # An import through an alias the graph cannot resolve (visual-notes' `~/server/notes/note-views`) is a use it missed;
    # a same-named local in a file that imports something else from the module is not.
    _write(app / "src" / "stats.ts", "export interface CategoryStatistics { n: number }\nexport const stats = (): CategoryStatistics => ({ n: 1 });\n")
    _write(app / "src" / "profiles.ts", 'import { stats } from "./stats";\nimport type { CategoryStatistics as C } from "~/src/stats";\nexport const profile = (c?: C) => stats;\n')
    _write(app / "src" / "rows.ts", "export interface CategoryStatistics { m: number }\nexport const rows = (): CategoryStatistics => ({ m: 1 });\n")

    _, findings = run(ReachabilityTool(app))
    got = {(Path(f.path).relative_to(app).as_posix(), f.rule, f.line): f.confidence for f in findings}

    assert got == {
        ("data-samples/battery_day.ts", "unreachable-file", 1): "low",
        ("data-samples/prepare/shared.ts", "unreachable-file", 1): "low",
        ("data-samples/yield_gap.ts", "unreachable-file", 1): "low",
        ("src/hooks/use-mobile.ts", "unreachable-file", 1): "high",
        ("src/hooks/cloneDeep.ts", "unreachable-file", 1): "high",
        ("src/widgets/table-view.ts", "unreachable-file", 1): "low",
        ("src/drag.ts", "test-only-export", 2): "low",
        ("src/drag.ts", "test-only-export", 3): "high",
        ("src/stats.ts", "export-used-in-file-only", 1): "low",
        ("src/rows.ts", "export-used-in-file-only", 1): "high",
    }
    why = {(Path(f.path).name, f.line): f.why for f in findings}
    assert why[("battery_day.ts", 1)] == "named by public/datasets/sources.json: it may be run or loaded by name"
    assert why[("drag.ts", 2)] == "its own file uses it: a test seam"


def test_git_state_sets_the_unreachable_tier_and_the_cache_key(tmp_path: Path) -> None:
    """Break-it X7 and X8 (TASK-0127): git cannot restore an untracked file, and staging a file that names a hit refreshes the tier."""
    import shutil
    import subprocess

    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    app = tmp_path.resolve() / "app"
    git = ["git", "-C", str(app), "-c", "user.name=t", "-c", "user.email=t@t"]
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "routes" / "index.ts", "export default () => 1;\n")
    _write(app / "data" / "old.ts", "export {};\n")
    subprocess.run(["git", "init", "-q", str(app)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    _write(app / "data" / "draft.ts", "export {};\n")
    # Only tracked files are read, so an untracked file that names `old.ts` changes nothing until it is staged.
    _write(app / "jobs.json", '{"job": "data/old.ts"}\n')

    def tiers() -> tuple[str, dict[str, str]]:
        tool = ReachabilityTool(app)
        got = {Path(f.path).relative_to(app).as_posix(): f.confidence for f in run(tool)[1]}
        # What `fix` acts on: every high file, deleted in a copy, comes back byte for byte from `git restore`.
        copy = tmp_path / f"restore-{len(list(tmp_path.glob('restore-*')))}"
        shutil.copytree(app, copy, symlinks=True)
        for rel in (r for r, tier in got.items() if tier == "high"):
            data = (copy / rel).read_bytes()
            (copy / rel).unlink()
            subprocess.run(["git", "-C", str(copy), "restore", rel], check=True)
            assert (copy / rel).read_bytes() == data, rel
        return tool.signature(), got

    key, got = tiers()
    assert got == {"data/old.ts": "high", "data/draft.ts": "low"}
    subprocess.run([*git, "add", "jobs.json"], check=True)
    staged, got = tiers()
    assert staged != key
    assert got == {"data/old.ts": "low", "data/draft.ts": "low"}

    # #717: `git add -N` lists a file in the index with no bytes, so `git restore` would give back an empty file.
    subprocess.run([*git, "add", "-N", "data/draft.ts"], check=True)
    ita, got = tiers()
    assert ita != staged
    assert got == {"data/old.ts": "low", "data/draft.ts": "low"}
    # A tracked file whose edits are only on disk is not restorable either; staging them makes it so,
    # and unstaging them (no change on disk) must refresh the cached tier.
    subprocess.run([*git, "rm", "-q", "--cached", "data/draft.ts"], check=True)
    _write(app / "data" / "old.ts", "export {};\n// edited\n")
    subprocess.run([*git, "rm", "-q", "--cached", "jobs.json"], check=True)
    assert tiers()[1] == {"data/old.ts": "low", "data/draft.ts": "low"}
    subprocess.run([*git, "add", "data/old.ts"], check=True)
    added, got = tiers()
    assert got == {"data/old.ts": "high", "data/draft.ts": "low"}
    subprocess.run([*git, "reset", "-q", "data/old.ts"], check=True)
    reset, got = tiers()
    assert reset != added
    assert got == {"data/old.ts": "low", "data/draft.ts": "low"}

    # #727: a `.git` whose index git cannot read is not "outside git". No hit is high, and each says why.
    subprocess.run([*git, "add", "data/old.ts"], check=True)
    assert tiers()[1] == {"data/old.ts": "high", "data/draft.ts": "low"}
    (app / ".git" / "index").write_bytes(b"garbage\n")
    tool = ReachabilityTool(app)
    findings = run(tool)[1]
    assert {Path(f.path).name: (f.confidence, f.why) for f in findings} == {
        name: ("low", "git cannot read the index: srcly cannot check that git can restore it")
        for name in ("old.ts", "draft.ts")
    }
    assert tool.signature() != added


def test_a_repo_below_a_folder_outside_git_vouches_for_its_own_hits(tmp_path: Path) -> None:
    """#731: a scan of a folder with no git walks into the checkouts below it. Only their own index can make a hit there high."""
    import subprocess

    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    ws = tmp_path.resolve() / "ws"
    app = ws / "child"
    git = ["git", "-C", str(app), "-c", "user.name=t", "-c", "user.email=t@t"]
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "routes" / "index.ts", "export default () => 1;\n")
    _write(app / "data" / "old.ts", "export {};\n")
    subprocess.run(["git", "init", "-q", str(app)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    # The low draft imports `./plain` and `./plain.ts`, as a file outside the checkout is named: a path in one
    # checkout cannot reach another, so the draft does not lower it (#731 break-it X1 and X6).
    _write(app / "data" / "draft.ts", 'import "./plain";\nimport "./plain.ts";\nexport {};\n')
    # No git around it: the walk's high stays.
    _write(ws / "loose" / "data" / "plain.ts", "export {};\n")

    def tiers() -> tuple[str, dict[str, tuple[str, str]]]:
        tool = ReachabilityTool(ws)
        return tool.signature(), {Path(f.path).relative_to(ws).as_posix(): (f.confidence, f.why) for f in run(tool)[1]}

    key, got = tiers()
    untracked = "git holds no copy of its bytes (untracked, unstaged edits or git add -N): git cannot restore it"
    assert {r: c for r, (c, _) in got.items()} == {
        "child/data/old.ts": "high", "child/data/draft.ts": "low", "loose/data/plain.ts": "high"
    }
    assert got["child/data/draft.ts"][1] == untracked
    # Staging the draft changes nothing on disk, but the child's index is an input of the tier.
    subprocess.run([*git, "add", "data/draft.ts"], check=True)
    staged, got = tiers()
    assert staged != key
    assert got["child/data/draft.ts"][0] == "high"
    # A `.git` file that points nowhere (a pruned worktree): git cannot vouch for anything in it.
    subprocess.run(["mv", str(app / ".git"), str(tmp_path / "moved.git")], check=True)
    _write(app / ".git", "gitdir: /nowhere\n")
    _, got = tiers()
    assert {r: c for r, (c, _) in got.items()} == {
        "child/data/old.ts": "low", "child/data/draft.ts": "low", "loose/data/plain.ts": "high"
    }
    assert got["child/data/old.ts"][1] == "git cannot read the index: srcly cannot check that git can restore it"

def test_a_repo_nested_in_a_repo_vouches_for_its_own_hits(tmp_path: Path) -> None:
    """#827: inside git, a hit below a nested `.git` (no submodule) is checked against that repo's index."""
    import subprocess

    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    outer = tmp_path.resolve() / "outer"
    inner = outer / "child"

    def git(repo: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)

    _write(outer / "package.json", '{"name": "outer"}')
    _write(outer / "src" / "routes" / "index.ts", "export default () => 1;\n")
    _write(inner / "package.json", '{"name": "child"}')
    _write(inner / "src" / "routes" / "index.ts", "export default () => 1;\n")
    _write(inner / "data" / "old.ts", "export {};\n")
    git(outer, "init", "-q")
    git(inner, "init", "-q")
    git(inner, "add", "-A")
    git(inner, "commit", "-qm", "init")
    _write(inner / "data" / "draft.ts", "export {};\n")
    git(outer, "add", "package.json", "src")
    git(outer, "commit", "-qm", "init")

    tool = ReachabilityTool(outer)
    got = {Path(f.path).relative_to(outer).as_posix(): f.confidence for f in run(tool)[1] if f.rule == "unreachable-file"}
    # The child's commit holds old.ts; draft.ts is new work there.
    assert got == {"child/data/old.ts": "high", "child/data/draft.ts": "low"}
    # Staging the draft in the child changes nothing on disk, but the child's index is an input of the tier.
    key = tool.signature()
    git(inner, "add", "data/draft.ts")
    assert ReachabilityTool(outer).signature() != key


def test_next_app_router_files_are_entries(tmp_path: Path) -> None:
    """#772: Next.js app-router special files under app/ and the package middleware are entries."""
    site = tmp_path.resolve() / "site"
    _write(site / "package.json", '{"name": "site", "dependencies": {"next": "15.0.0"}}')
    _write(site / "next.config.js", "export default {};\n")
    _write(site / "middleware.ts", "export function middleware() { return null; }\n")
    _write(site / "app" / "layout.tsx", "export default function RootLayout() { return null; }\n")
    _write(site / "app" / "page.tsx", 'import { Hero } from "./components/Hero";\nexport default function Page() { return Hero(); }\n')
    _write(site / "app" / "components" / "Hero.tsx", "export function Hero() { return null; }\n")
    _write(site / "app" / "about" / "page.tsx", "export default function About() { return null; }\n")
    _write(site / "app" / "api" / "health" / "route.ts", "export function GET() { return null; }\n")
    _write(site / "app" / "loading.tsx", "export default function Loading() { return null; }\n")
    _write(site / "app" / "error.tsx", "export default function Error() { return null; }\n")
    _write(site / "app" / "not-found.tsx", 'import { Art } from "./not-found-art";\nexport default function NotFound() { return Art(); }\n')
    _write(site / "app" / "not-found-art.tsx", "export function Art() { return null; }\n")
    _write(site / "app" / "dead.ts", "export const dead = 1;\n")
    # Files Next.js loads by name with no import, including in parallel-route slots.
    _write(site / "app" / "template.tsx", "export default function Template() { return null; }\n")
    _write(site / "app" / "global-error.tsx", "export default function GlobalError() { return null; }\n")
    _write(site / "app" / "@modal" / "default.tsx", "export default function Default() { return null; }\n")
    _write(site / "app" / "sitemap.ts", "export default function sitemap() { return []; }\n")
    _write(site / "instrumentation.ts", "export function register() {}\n")
    # A `page` file outside the package's app folder is not a route.
    _write(site / "components" / "app" / "page.tsx", "export default function Stray() { return null; }\n")
    # A package that does not use Next.js keeps its `app/page` file checked.
    other = tmp_path.resolve() / "other"
    _write(other / "package.json", '{"name": "other"}')
    _write(other / "app" / "page.tsx", "export default function Page() { return null; }\n")

    got = sorted(Path(f.path).relative_to(tmp_path).as_posix() for f in analyze(tmp_path) if f.rule == "unreachable-file")

    assert got == ["other/app/page.tsx", "site/app/dead.ts", "site/components/app/page.tsx"]


@pytest.mark.parametrize("source", ["", "app/", "web/"])
def test_files_nuxt_loads_by_folder_are_entries(tmp_path: Path, source: str) -> None:
    """Nuxt's documented folders (nuxt.com/docs/4.x/directory-structure), at the root (Nuxt 3), in app/ or in `srcDir`."""
    site = tmp_path.resolve() / "site"
    live = [
        "middleware/auth.global.ts", "middleware/admin/index.ts", "plugins/api.client.ts", "plugins/store/index.ts",
        "composables/useCounter.ts", "utils/format.ts", "components/base/Chip.ts", "layouts/wide/plain.tsx", "router.options.ts",
        "plugins/named/one.ts",
    ]
    top = [
        "server/api/users/[id].get.ts", "server/routes/feed.ts", "server/middleware/log.ts", "server/plugins/db.ts", "server/utils/db.ts",
        "server/tasks/db/seed.ts", "shared/utils/lower.ts", "shared/types/user.ts",
        "modules/one.ts", "modules/two/runtime/plugin.ts", "modules/two/extra/plugin.ts",
    ]
    dead = ["middleware/admin/dead.ts", "plugins/store/dead.ts", "composables/nested/dead.ts", "utils/nested/dead.ts", "lib/dead.ts"]
    top_dead = ["server/lib/dead.ts", "shared/dead.ts", "shared/utils/nested/dead.ts", "modules/two/extra/dead.ts"]
    for folder in ("", "layers/base/"):
        for name in [*live, *dead]:
            _write(site / folder / source / name, "export default 1;\n")
        for name in [*top, *top_dead]:
            _write(site / folder / name, "export default 1;\n")
        _write(site / folder / "modules" / "two" / "index.ts", 'export default defineNuxtModule({ setup() { addPlugin(resolve("./extra/plugin")); } });\n')
        src_dir = f'srcDir: "{source}", ' if source == "web/" else ""
        _write(site / folder / "nuxt.config.ts", f'export default defineNuxtConfig({{ {src_dir}plugins: ["~/plugins/named/one"] }});\n')
    _write(site / source / "app.vue", '<script setup>\nimport upper from "#shared/case/upper";\n</script>\n')
    _write(site / "shared" / "case" / "upper.ts", "export default 1;\n")
    _write(site / "package.json", '{"name": "site", "dependencies": {"nuxt": "4.0.0"}}')
    # A package that does not use Nuxt keeps the same folders checked.
    _write(tmp_path / "other" / "package.json", '{"name": "other"}')
    _write(tmp_path / "other" / "plugins" / "dead.ts", "export default 1;\n")

    def unreachable() -> list[str]:
        return sorted(Path(f.path).relative_to(tmp_path.resolve()).as_posix() for f in analyze(tmp_path) if f.rule == "unreachable-file")

    rest = [f"site/{folder}{name}" for folder in ("", "layers/base/") for name in [*(source + d for d in dead), *top_dead]]
    assert unreachable() == sorted(["other/plugins/dead.ts", *rest])

    # The documented setting that scans more folders, by a glob or by name.
    _write(site / "nuxt.config.ts", f'export default defineNuxtConfig({{ "srcDir": "{source or "."}", imports: {{ dirs: ["~/composables/**", "utils/nested"] }}, plugins: ["~/plugins/named/one"] }});\n')
    assert unreachable() == sorted({"other/plugins/dead.ts", *rest} - {f"site/{source}composables/nested/dead.ts", f"site/{source}utils/nested/dead.ts"})


def test_a_nuxt_project_with_no_component_resolves_its_aliases(tmp_path: Path) -> None:
    """The server handler and the plugin are entries, so the files they import through Nuxt's aliases are used."""
    root = tmp_path.resolve()
    _write(root / "package.json", '{"name": "api", "dependencies": {"nuxt": "4.0.0"}}')
    _write(root / "nuxt.config.ts", 'export default defineNuxtConfig({ srcDir: "web/" });\n')
    _write(root / "server" / "api" / "pay.ts", 'import { check } from "#shared/check";\nexport default () => check();\n')
    _write(root / "shared" / "check.ts", "export const check = () => 1;\n")
    _write(root / "web" / "plugins" / "http.ts", 'import { http } from "~/lib/http";\nexport default http;\n')
    _write(root / "web" / "lib" / "http.ts", "export const http = 1;\n")
    _write(root / "web" / "lib" / "dead.ts", "export const dead = 1;\n")
    # A package is a Nuxt project by its dependencies alone, too.
    _write(root / "bare" / "package.json", '{"name": "bare", "devDependencies": {"nuxt": "4.0.0"}}')
    _write(root / "bare" / "app" / "plugins" / "live.ts", "export default 1;\n")

    assert [Path(f.path).relative_to(root).as_posix() for f in analyze(root)] == ["web/lib/dead.ts"]


def test_a_nuxt_project_keeps_what_its_modules_load_by_folder(tmp_path: Path) -> None:
    """@nuxtjs/i18n reads `langDir` from `i18n/` (v9 on) or the source folder (v8), and @pinia/nuxt auto-imports `stores/`."""
    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    root = tmp_path.resolve()
    live = [
        "i18n/locales/en.ts", "app/words/fr.ts", "app/lang/de.ts", "app/stores/cart.ts", "state/a/deep.ts", "layers/base/app/stores/user.ts",
        "tools/icons/set.ts", "extra/scan/a.ts", "local/scan/b.ts", "app/providers/mine.ts",
    ]
    dead = ["app/lib/dead.ts", "server/mcp/tools/ping.ts", "layers/base/app/lib/dead.ts"]
    for name in [*live, *dead]:
        _write(root / name, "export default 1;\n")
    _write(root / "package.json", '{"name": "site", "dependencies": {"nuxt": "4.0.0"}}')
    _write(root / "app" / "app.vue", "<template><p /></template>\n")
    _write(root / "layers" / "base" / "nuxt.config.ts", "export default defineNuxtConfig({});\n")
    _write(
        root / "nuxt.config.ts",
        'import { i18n } from "./config/i18n";\n'
        'export default defineNuxtConfig({ extends: ["./layers/base"], srcDir: "app/", modules: ["@nuxtjs/i18n", "./local/module"], i18n,\n'
        '  image: { provider: "~/providers/mine" }, pinia: { storesDirs: ["./state/**"] }, icons: `${root}/tools/icons` });\n',
    )
    # The first path climbs out of `i18n/`, as mealie's does; the second is v8's, from the source folder.
    _write(root / "config" / "i18n.ts", 'export const i18n = { langDir: "./../app/words", old: { langDir: "lang/" }, locales: [{ file: "fr.ts" }] };\n')
    _write(root / "local" / "module.ts", 'export default defineNuxtModule({ setup() { addImportsDir(resolve("./scan")); } });\n')
    _write(root / "modules" / "scan.ts", 'export default defineNuxtModule({ setup() { addImportsDir(resolve("../extra/scan")); } });\n')
    # Another package keeps the same folders checked, and its dead files can be deleted.
    _write(root / "other" / "package.json", '{"name": "other"}')
    _write(root / "other" / "stores" / "dead.ts", "export default 1;\n")

    found = {Path(f.path).relative_to(root).as_posix(): f for f in run(ReachabilityTool(root))[1] if f.rule == "unreachable-file"}
    assert sorted(found) == sorted([*dead, "other/stores/dead.ts"])
    # A module can load any folder (@nuxtjs/mcp-toolkit: `server/mcp/`), so `srcly fix` deletes no file of a Nuxt project.
    assert {name: (f.confidence, f.fix is None) for name, f in found.items()} == {**dict.fromkeys(dead, ("medium", True)), "other/stores/dead.ts": ("high", False)}
    # A scan of a folder inside the project, with no repository around it, still knows the project.
    _write(root / "app" / "routes" / "index.ts", "export default 1;\n")
    below = [f for f in run(ReachabilityTool(root / "app"))[1] if f.rule == "unreachable-file"]
    assert below and all(f.confidence != "high" and f.fix is None for f in below)


def test_a_package_script_holding_a_double_slash_does_not_crash(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    _write(root / "package.json", '{"name": "app", "scripts": {"ping": "curl https://example.com//x && echo // done"}}')
    _write(root / "src" / "a.ts", "export const a = 1;\n")
    analyze(root)


def test_an_import_of_another_file_with_the_same_module_name_is_not_a_use_of_this_one(tmp_path: Path) -> None:
    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "routes" / "index.ts", 'import { shared } from "../b/user";\nimport { other } from "../a/util";\nexport default () => shared + other;\n')
    _write(app / "src" / "a" / "util.ts", "export const shared = 1;\nexport const other = 1;\n")
    _write(app / "src" / "b" / "util.ts", "export const shared = 2;\n")
    _write(app / "src" / "b" / "user.ts", 'import { shared } from "./util";\nexport { shared };\n')
    found = [f for f in run(ReachabilityTool(app))[1] if f.rule == "unused-export"]
    assert [(Path(f.path).relative_to(app).as_posix(), f.confidence) for f in found] == [("src/a/util.ts", "high")]


def test_a_file_git_restore_would_not_give_back_as_is_is_not_high(tmp_path: Path) -> None:
    """#822: a skip-worktree path and a CRLF file under `eol=lf` match their index blobs, but `git restore` skips or rewrites them."""
    import subprocess

    from app.services.findings.reachability import ReachabilityTool
    from app.services.findings.tools import run

    app = tmp_path.resolve() / "app"
    git = ["git", "-C", str(app), "-c", "user.name=t", "-c", "user.email=t@t"]
    _write(app / "package.json", '{"name": "app"}')
    _write(app / ".gitattributes", "*.ts text eol=lf\n")
    _write(app / "src" / "routes" / "index.ts", "export default () => 1;\n")
    for name in ("plain", "skipped", "crlf"):
        _write(app / "data" / f"{name}.ts", "export {};\n")
    subprocess.run(["git", "init", "-q", str(app)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    subprocess.run([*git, "update-index", "--skip-worktree", "data/skipped.ts"], check=True)
    (app / "data" / "crlf.ts").write_bytes(b"export {};\r\n")
    got = {Path(f.path).relative_to(app).as_posix(): f.confidence for f in run(ReachabilityTool(app))[1]}
    assert got == {"data/plain.ts": "high", "data/skipped.ts": "low", "data/crlf.ts": "low"}


def test_a_dispatch_table_a_static_page_and_a_spawned_preload_are_followed(tmp_path: Path) -> None:
    """#1057 and #1058, in the shapes of Planboard's cli.ts, site/ and scripts/record-demo.ts."""
    root = tmp_path.resolve()
    _write(root / "package.json", '{"name": "board", "bin": {"board": "cli.ts"}}')
    _write(
        root / "cli.ts",
        'const COMMANDS: Record<string, string> = { init: "init.ts", "follow-up": "follow-up.ts" };\n'
        'const LAZY = { a: "./lazy.ts" } as const;\n'
        'const HELP = ["orphan.ts", "./other.ts"];\n'
        "const script = new URL(COMMANDS[process.argv[2]], import.meta.url);\n"
        "await import(script.href);\nawait import(LAZY.a);\nconsole.log(HELP);\n",
    )
    for name in ("init", "follow-up", "lazy", "orphan", "other", "scripts/demo/data", "scripts/demo/server", "site/landing", "site/unused", "web/src/page"):
        _write(root / f"{name}.ts", "export {};\n")
    _write(root / "site/index.html", '<script src="landing.js" defer></script>')
    _write(root / "site/about.html", '<script src="/dist/page.js"></script>')
    _write(root / "examples/demo.html", '<script src="../orphan.js"></script>')
    _write(root / "scripts/demo/clock.ts", 'import "./tick";\n')
    _write(root / "scripts/demo/tick.ts", "export {};\n")
    _write(
        root / "scripts/record.ts",
        'import { spawn } from "node:child_process";\n'
        'spawn(process.execPath, ["--no-warnings", "--import", join(repo, "scripts/demo/clock.ts"), join(repo, "scripts/demo/server.ts"), "scripts/demo/data.ts"]);\n'
        'spawn("git", ["add", "other.ts"]);\n',
    )

    got = {Path(f.path).relative_to(root).as_posix() for f in analyze(root) if f.rule == "unreachable-file"}
    assert got == {"orphan.ts", "other.ts", "scripts/demo/data.ts", "site/unused.ts", "web/src/page.ts"}


def test_a_worker_started_in_another_folder_and_a_rebuilt_ignored_page_are_followed(tmp_path: Path) -> None:
    """Break-it X1, X2: a `cwd` moves the folder a script path is from, and a page Git ignores can change between runs."""
    from app.services import inputs

    root = tmp_path.resolve()
    _write(root / "package.json", '{"name": "app", "main": "src/main.mjs"}')
    _write(root / "src" / "main.mjs", 'import { spawnSync } from "node:child_process";\n'
           'spawnSync(process.execPath, ["worker.mjs"], { cwd: jobs });\n')
    _write(root / "jobs" / "worker.mjs", "console.log(1);\n")
    _write(root / "jobs" / "idle.mjs", "console.log(2);\n")
    _write(root / "dist" / "preview.html", "<p>no script</p>\n")
    with inputs.recording() as stamps:
        got = {Path(f.path).relative_to(root).as_posix() for f in analyze(root) if f.rule == "unreachable-file"}
    assert got == {"jobs/idle.mjs"}
    assert root / "dist" / "preview.html" in stamps
    # #1232: the set of pages is an input too. A page Git ignores is in no scan fingerprint, so only its stamp shows it.
    _write(root / "dist" / "notes.txt", "x\n")
    assert inputs.unchanged(stamps)
    _write(root / "dist" / "site" / "new.html", '<script src="/jobs/idle.mjs"></script>\n')
    assert not inputs.unchanged(stamps)
    assert analyze(root) == []


def test_a_file_only_a_component_file_imports_is_used(tmp_path: Path) -> None:
    """#1237: the finding deletes the file, so every way an Astro, Svelte or Vue file loads a module counts."""
    root = tmp_path.resolve()
    _write(root / "package.json", '{"name": "app"}')
    # Vue: the script can follow the template, an attribute can hold code, and a `lang="tsx"` script is read as text.
    _write(root / "src" / "App.vue", '<template>\n  <b @click="open = true">{{ fmt(1) }}</b>\n</template>\n<script setup lang="ts">import { fmt } from "./fmt"</script>\n<script>import "./setup"</script>\n')
    _write(root / "src" / "Work.vue", '<script setup>\nnew Worker(new URL("./worker.ts", import.meta.url));\n// import "./old";\n</script>\n')
    _write(root / "src" / "Cell.vue", '<script lang="tsx">\nimport { cell } from "@/cell";\nexport default () => <b>{cell}</b>;\n</script>\n')
    _write(root / "src" / "Ext.vue", '<template><i /></template>\n<script src="./ext.ts"></script>\n')
    _write(root / "src" / "Page.astro", '---\nimport { title } from "./title";\n---\n<h1>{title}</h1>\n<script>import { boot } from "./boot"; boot();</script>\n')
    # A tool loads `.eslintrc.cjs` by name. Component files alone would be no app.
    _write(root / ".eslintrc.cjs", "module.exports = {};\n")
    # Svelte: `$lib` is SvelteKit's own alias; the tsconfig that sets it is generated. Vue's `@` can be in a jsconfig.
    _write(root / "src" / "Panel.svelte", '<script lang="ts">\n  import { rows } from "$lib/rows";\n</script>\n{#await import("./lazy") then m}{m.lazy(rows)}{/await}\n')
    _write(root / "src" / "lib" / "rows.ts", 'export { rows } from "$lib/data";\n')
    _write(root / "src" / "lib" / "data.ts", "export const rows = 1;\n")
    # A component on a test path is a test: what only it imports is test-only.
    _write(root / "tests" / "Harness.vue", '<script setup>\nimport { probe } from "../src/fmt";\n</script>\n')
    _write(root / "src" / "fmt.ts", "export const fmt = 1;\nexport const probe = 2;\nexport const spare = 3;\n")
    for name in ("setup", "worker", "cell", "ext", "title", "boot", "lazy", "old", "dead"):
        _write(root / "src" / f"{name}.ts", f"export const {name} = 1;\n")

    got = {(Path(f.path).relative_to(root).as_posix(), f.rule, f.line) for f in analyze(root)}

    assert got == {
        ("src/old.ts", "unreachable-file", 1),
        ("src/dead.ts", "unreachable-file", 1),
        ("src/fmt.ts", "test-only-export", 2),
        ("src/fmt.ts", "unused-export", 3),
        ("src/setup.ts", "unused-export", 1),
    }
