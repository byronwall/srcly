from pathlib import Path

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
    assert analyze(tmp_path) is None


def test_browser_extension_files_and_documented_scripts_are_entries(tmp_path: Path) -> None:
    """A manifest's scripts, its pages' scripts and injected files are reached; so is a script a doc names."""
    root = tmp_path.resolve()
    _write(root / "app" / "package.json", '{"name": "app"}')
    _write(root / "app" / "src" / "index.ts", "export {};\n")
    _write(root / "app" / "scripts" / "browser" / "example-check.mjs", "export {};\n")
    _write(root / "app" / "scripts" / "browser" / "forgotten.mjs", "export {};\n")
    # A longer name that holds the documented path is not the documented file.
    _write(root / "app" / "scripts" / "browser" / "example-check.mjsx.ts", "export {};\n")
    _write(root / "app" / "docs" / "checks.md", "Copy it: `cp scripts/browser/example-check.mjs tmp/`, or run other-scripts/browser/forgotten.mjs\n")
    # Two packages with the same script path: naming one in full keeps only that one.
    _write(root / "packages" / "api" / "scripts" / "db" / "seed.ts", "export {};\n")
    _write(root / "packages" / "web" / "scripts" / "db" / "seed.ts", "export {};\n")
    _write(root / "README.md", "Run packages/api/scripts/db/seed.ts.\n")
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

    got = sorted(Path(f.path).relative_to(root).as_posix() for f in analyze(root) if f.rule == "unreachable-file")

    assert got == [
        "app/scripts/browser/example-check.mjsx.ts",
        "app/scripts/browser/forgotten.mjs",
        "extension/popup.js",
        "extension/src/old.js",
        "extension/src/older.js",
        "extension/storage/index.js",
        "packages/web/scripts/db/seed.ts",
        "web/loose.js",
    ]


def test_messages_name_the_right_action(tmp_path: Path) -> None:
    """A re-export clause has no `export` to drop, and a test-only export says whether its file still needs the code."""
    app = tmp_path.resolve() / "app"
    _write(app / "package.json", '{"name": "app"}')
    _write(app / "src" / "rank.ts", "export const rankBetween = 1;\n")
    _write(app / "src" / "group.ts", 'import { rankBetween } from "./rank";\nexport { rankBetween };\nexport const g = rankBetween;\n')
    _write(app / "src" / "lib.ts", "export function used() { return inner(); }\nexport function inner() { return 1; }\nexport function lone() { return 2; }\n"
        "export const retry = 1;\nexport const again = (retry: number) => retry + 1;\n"
        "export type Element = {};\nexport const el = (): JSX.Element => null;\n")
    _write(app / "src" / "lib.test.ts", 'import { inner, lone, retry, Element } from "./lib";\nimport { spare } from "./alias";\ninner(); lone(); spare; retry;\n')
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
    assert held == ["`Domain` is used only in this file, but the type of `box` uses it: dropping `export` can break declaration output (TS4058), so no fix is offered"]

    assert got[("group.ts", 2, "unused-export")].endswith("is never imported from this file: delete it from the clause")
    assert got[("alias.ts", 1, "test-only-export")] == "`spare` is imported only by tests; no production code uses it"
    assert got[("own.ts", 1, "export-used-in-file-only")].startswith("`item` is used only in this file")
    assert got[("own.ts", 3, "unused-export")] == "`default` is exported but never used"
    # A parameter of the same name: which `retry` the arrow reads is not resolved, so neither claim.
    assert got[("lib.ts", 4, "test-only-export")] == "`retry` is imported only by tests"
    assert got[("lib.ts", 6, "test-only-export")] == "`Element` is imported only by tests; no production code uses it"
    assert got[("lib.ts", 2, "test-only-export")] == "`inner` is imported only by tests; its own file uses it too"
    assert got[("lib.ts", 3, "test-only-export")] == "`lone` is imported only by tests; no production code uses it"
