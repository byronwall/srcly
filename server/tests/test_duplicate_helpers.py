"""The ``duplicate-helper`` rule on ``rule_fixtures/duplicate_helpers``: each file's comment says what the rule must do."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.services.findings import duplicate_helpers
from app.services.findings.tools import run

FIXTURE = Path(__file__).parent / "rule_fixtures" / "duplicate_helpers"


def test_a_helper_copied_into_three_files_names_the_copy_that_differs():
    files = sorted(p.relative_to(FIXTURE).as_posix() for p in FIXTURE.rglob("*.ts"))
    found, checked = duplicate_helpers.check_files(FIXTURE.resolve(), files, "t", float("inf"))
    assert len(checked) == 3  # the test file is skipped
    assert [(Path(f.path).name, f.line, f.message, f.stakes, f.confidence) for f in found] == [
        (
            "admin.ts",
            2,
            "`formatBytes` is declared in 3 files. 2 have the same body (src/archive.ts:2, src/uploads.ts:2); "
            "src/admin.ts:2 differs. Check which is right, then keep one and import it.",
            "bug",  # a drift: callers in different files may get different answers,
            "low",  # but srcly cannot run the copies to prove it
        )
    ]


def test_a_folder_scan_counts_copies_outside_the_folder(tmp_path: Path):
    repo = tmp_path.resolve() / "repo"
    shutil.copytree(FIXTURE, repo)
    (repo / "src" / "admin").mkdir()
    (repo / "src" / "admin.ts").rename(repo / "src" / "admin" / "admin.ts")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    tool_run, found = run(duplicate_helpers.DuplicateHelperTool(repo / "src" / "admin"))
    assert tool_run.ok, tool_run.reason
    assert [(Path(f.path).name, f.line) for f in found] == [("admin.ts", 2)]
    assert "(src/archive.ts:2, src/uploads.ts:2)" in found[0].message
    # The other copies count it too, though they are outside the scanned folder.
    assert [(Path(s["path"]).relative_to(repo).as_posix(), s["line"]) for s in found[0].sites] == [("src/archive.ts", 2), ("src/uploads.ts", 2)]


def test_a_folder_scan_lists_a_finding_anchored_outside_the_folder_on_its_copy_inside(tmp_path: Path):
    repo = tmp_path.resolve() / "repo"
    shutil.copytree(FIXTURE, repo)
    (repo / "src" / "archive").mkdir()
    (repo / "src" / "archive.ts").rename(repo / "src" / "archive" / "archive.ts")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    tool_run, found = run(duplicate_helpers.DuplicateHelperTool(repo / "src" / "archive"))
    assert tool_run.ok, tool_run.reason
    # The anchor is admin.ts, the copy that differs; the copy in the folder must not read clean.
    assert [(Path(f.path).relative_to(repo).as_posix(), f.line) for f in found] == [("src/archive/archive.ts", 2)]


def test_string_text_counts_exactly_and_template_code_is_code():
    def body(code: str) -> str:
        return duplicate_helpers.helpers("a.ts", f"export function formatBytes(n: number) {{ {code} }}".encode())[0].body

    # Text is output: a space, a second space, an entity's `;` each change it.
    assert body("return `${n} B`;") != body("return `${n}B`;")
    assert body("return `${n}  B`;") != body("return `${n} B`;")
    assert body('return String(n).replace(/&/g, "&amp;");') != body('return String(n).replace(/&/g, "&amp");')
    # Code inside ${...} is code: its spacing does not count.
    assert body("return `${n / 1024} KB`;") == body("return `${n/1024} KB`")


def test_only_what_runs_counts():
    def body(code: str) -> str:
        return duplicate_helpers.helpers("a.ts", code.encode())[0].body

    same = [
        # A trailing comma (srcly's locationForNode, spanOf).
        ("function fooBar(a){ return { x: a, y: 1 }; }", "function fooBar(a){ return {\n x: a,\n y: 1,\n }; }"),
        # `=> e` is `{ return e }` (srcly's baseName, sameSpan, spanKey).
        ("const fooBar = (a: string) => a.slice(1);", "function fooBar(a: string): string { return a.slice(1); }"),
        # Types in the body (srcly's countBy).
        ("function fooBar(v: string[]) { return v.reduce((acc, x) => acc, {}); }",
         "function fooBar(v: string[]) { return v.reduce((acc: Record<string, number>, x) => acc, {} as Record<string, number>); }"),
        # Locals by position (explorEDA's toLinear, Visual Notes' addDays), braces and parentheses.
        ("function fooBar(a) { const next = a + 1; if (a) return next; for (const k of a) g(k); return a.map(x => ({ x })); }",
         "function fooBar(b) { const result = b + 1; if (b) { return result; } for (const j of b) { g(j); } return b.map((y) => { return { x: y }; }); }"),
        # Scopes: renaming only the callback's `g` changes nothing.
        ("function fooBar(fs) { const g = fs.length; return fs.map((g) => g + 1).concat([g]); }",
         "function fooBar(fs) { const g = fs.length; return fs.map((h) => h + 1).concat([g]); }"),
        # The parentheses an erased cast leaves.
        ("function fooBar(s: string) { return s.trim().toUpperCase(); }", "function fooBar(s: string) { return (s.trim() as string).toUpperCase(); }"),
    ]
    for a, b in same:
        assert body(a) == body(b), (a, b)
    differ = [
        # A shorthand property keeps its key.
        ("function fooBar(a){ const next = a; return { next }; }", "function fooBar(a){ const result = a; return { result }; }"),
        # `[a,,]` has 2 items, `[a,]` has 1.
        ("function fooBar(a){ return [a,,]; }", "function fooBar(a){ return [a,]; }"),
        ("function fooBar(a){ if (a) x(); else y(); }", "function fooBar(a){ if (a) { x(); y(); } }"),
        # A module-level name is not a local.
        ("function fooBar(a){ return g(a); }", "function fooBar(a){ return h(a); }"),
        # A parameter's default runs (explorEDA's layout).
        ("const fooBar = (x: number, h = 4) => ({ x, h });", "const fooBar = (x: number, h: number) => ({ x, h });"),
        # `(a?.b).c` throws where `a?.b.c` does not.
        ("function fooBar(a) { return (a?.b).c; }", "function fooBar(a) { return a?.b.c; }"),
    ]
    for a, b in differ:
        assert body(a) != body(b), (a, b)


def test_two_file_pairs_weak_names_and_file_local_reads(tmp_path: Path):
    files = {
        # A name in exactly 2 files: a group when the bodies match (digits in a name are fine) ...
        "a.ts": "export function sha256Hex(s: string) { return hash(s).hex(); }\n"
        # ... not when they are only somewhat alike.
        "export function labelFor(n: Node) { return n.kind + ':' + n.name; }\n"
        # A one-word name: 2 files with one body are not enough.
        "const clamp = (x: number) => Math.min(1, Math.max(0, x));\n"
        # Same body, but each file has its own key.
        'const COLLAPSED_KEY = "a.collapsed";\nfunction readCollapsed() { return localStorage.getItem(COLLAPSED_KEY) === "1"; }\n',
        "b.ts": "export function sha256Hex(s: string) { return hash(s).hex(); }\n"
        "export function labelFor(n: Node) { return `${n.name}`; }\n"
        "const clamp = (x: number) => Math.min(1, Math.max(0, x));\n"
        "function plural(n: number, w: string) { return n === 1 ? w : w + 's'; }\n"
        'const COLLAPSED_KEY = "b.collapsed";\nfunction readCollapsed() { return localStorage.getItem(COLLAPSED_KEY) === "1"; }\n',
        # A one-word name with one body in 3 files is a group.
        "c.ts": "function plural(count: number, word: string) { return count === 1 ? word : `${word}s`; }\n"
        'const COLLAPSED_KEY = "c.collapsed";\nconst readCollapsed = () => localStorage.getItem(COLLAPSED_KEY) === "1";\n',
        "d.ts": "function plural(n: number, w: string) { return n === 1 ? w : w + 's'; }\n",
        "e.ts": "function plural(n: number, w: string) { return n === 1 ? w : w + 's'; }\n",
        # Same body, but the seed each file keeps changes on every call, even from one start value: a value
        # parameter would drop that. A copy that calls such a function in its own file keeps state too.
        **{f"r{i}.ts": "let seed = 1;\nexport function nextRandom() { seed = (seed * 48271) % 2147483647; return seed; }\n"
           "export function noiseAt(x: number) { return nextRandom() * x; }\n" for i in range(3)},
        # Same body; KEY is local in k1.ts and imported from another module in k2.ts, from k1.ts itself in k3.ts.
        "k1.ts": 'export const KEY = "k1";\nexport function readKey() { return localStorage.getItem(KEY); }\n',
        "k2.ts": 'import { KEY } from "./keys";\nexport function readKey() { return localStorage.getItem(KEY); }\n',
        "k3.ts": 'import { KEY } from "./k1";\nexport function readKey() { return localStorage.getItem(KEY); }\n',
        "keys.ts": 'export const KEY = "other";\n',
        # One KEY through two re-exports: the same.
        "p1.ts": 'import { KEY } from "./star";\nexport function keyLabel() { return "key " + KEY; }\n',
        "p2.ts": 'import { KEY } from "./named";\nexport function keyLabel() { return "key " + KEY; }\n',
        "star.ts": 'export * from "./k1";\n',
        "named.ts": 'export { KEY } from "./k1";\n',
    }
    for name, code in files.items():
        (tmp_path / name).write_text(code)
    found, _ = duplicate_helpers.check_files(tmp_path.resolve(), sorted(files), "t", float("inf"))
    assert {f.stakes for f in found} == {None}  # plain copies rank at the rule's level
    assert sorted(f.message for f in found) == [
        "`keyLabel` is declared in 2 files with the same body: p1.ts:2, p2.ts:2. Keep one and import it.",
        "`nextRandom` is declared in 3 files with the same body: r0.ts:2, r1.ts:2, r2.ts:2. "
        "Same body, but each file keeps its own state in `seed`: "
        "keep one that makes the state and the function together, and have each file make its own.",
        "`noiseAt` is declared in 3 files with the same body: r0.ts:3, r1.ts:3, r2.ts:3. "
        "Same body, but each file keeps its own state in `nextRandom`: "
        "keep one that makes the state and the function together, and have each file make its own.",
        "`plural` is declared in 3 files with the same body: b.ts:4, d.ts:1, e.ts:1. Keep one and import it.",
        "`readCollapsed` is declared in 3 files with the same body: a.ts:5, b.ts:6, c.ts:3. "
        "Same body, but `COLLAPSED_KEY` differs per file: keep one that takes it as a parameter, and pass it in.",
        "`readKey` is declared in 3 files with the same body: k1.ts:2, k2.ts:2, k3.ts:2. "
        "Same body, but `KEY` differs per file: keep one that takes it as a parameter, and pass it in.",
        "`sha256Hex` is declared in 2 files with the same body: a.ts:1, b.ts:1. Keep one and import it.",
    ]


def test_copies_that_differ_only_in_numbers_say_the_units_may_differ(tmp_path: Path):
    # 839: one copy takes minutes, the other milliseconds; every parameter is a `number`.
    body = "export function formatDuration(value: number) {{ const hours = Math.floor(value / {d}); return `${{hours}}h ${{value % {d}}}m`; }}\n"
    (tmp_path / "minutes.ts").write_text(body.format(d=60))
    (tmp_path / "millis.ts").write_text(body.format(d=3600000))
    found, _ = duplicate_helpers.check_files(tmp_path.resolve(), ["millis.ts", "minutes.ts"], "t", float("inf"))
    assert [f.message for f in found] == [
        "`formatDuration` is declared in 2 files and no two bodies match: millis.ts:1, minutes.ts:1. "
        "Compare them: callers in different files may get different answers for one input. "
        "They differ only in their numbers (`3600000` against `60`): if those are units, the copies do different jobs, "
        "so give them names that say the unit instead of keeping one."
    ]


def test_a_function_its_file_assigns_again_is_a_slot_not_a_helper(tmp_path: Path):
    """#1046: a setter cannot assign an imported binding, so "import it" breaks these files."""
    root = tmp_path.resolve()
    installs = ["notify = fn;", "[notify] = [fn];", "({ notify } = { notify: fn });", "notify ??= fn;"]
    for i, install in enumerate(installs):
        (root / f"slot{i}.ts").write_text(
            "let notify = (text: string) => {};\n"
            f"export function setHost{i}(fn: (text: string) => void) {{ {install} }}\n"
            "export const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`;\n"
            # Another binding of the name: the top-level one is still a helper.
            f"export function count{i}() {{ let plural = 0; plural = 1; return plural; }}\n"
        )
    files = [f"slot{i}.ts" for i in range(4)]
    found, _ = duplicate_helpers.check_files(root, files, "t", float("inf"))
    assert [f.message.split(" is ")[0] for f in found] == ["`plural`"]
