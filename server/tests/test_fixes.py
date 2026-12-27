import json
import os
import subprocess
from pathlib import Path

import pytest

from app.services.findings import fixes

TSC = Path(__file__).resolve().parents[2] / "client" / "node_modules" / ".bin" / "tsc"

FILES = {
    "tsconfig.json": '{"compilerOptions": {"strict": true, "noEmit": true, "baseUrl": ".", "paths": {"solid-js": ["src/solid-stub.ts"]}}, "include": ["src"]}',
    "src/solid-stub.ts": (
        "export function onMount(fn: () => void): void { fn(); }\n"
        "export function createEffect(fn: () => void): void { fn(); }\n"
        "export function onCleanup(fn: () => void): void { fn(); }\n"
    ),
    "src/routes/index.ts": 'import { helper, mount } from "../lib/a";\nexport default () => helper() + mount();\n',
    "src/lib/a.ts": (
        'import { createEffect, onMount } from "solid-js";\n'
        "export function inner() { return 1; }\n"
        "export const helper = () => inner();\n"
        "export function mount() {\n"
        "  onMount(() => {\n"
        "    const t = setTimeout(() => {}, 10);\n"
        "    return () => clearTimeout(t);\n"
        "  });\n"
        "  createEffect(() => {\n"
        "    return function stop() {};\n"
        "  });\n"
        "  return 1;\n"
        "}\n"
    ),
    "src/lib/dead.ts": "export const dead = 1;\n",
}


def _tsc(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(TSC), "-p", str(root)], capture_output=True, text=True)


@pytest.mark.skipif(not TSC.exists(), reason="needs client/node_modules (pnpm install in client/)")
def test_fixes_keep_tsc_passing(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    for rel, text in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    assert _tsc(root).returncode == 0

    dry = fixes.run(root)
    assert "Would apply 3 fixes in 1 files." in dry
    assert (root / "src/lib/a.ts").read_text() == FILES["src/lib/a.ts"]

    fixes.run(root, apply=True)
    # No rule deletes a file, named or not: `unreachable-file` is only listed, and `fix` says how.
    for rules, write in [({"unreachable-file"}, False), ({"unreachable-file"}, True), ({"unreachable-file", "export-used-in-file-only"}, True)]:
        assert "srcly only lists unreachable files" in fixes.run(root, rules, apply=write)
    assert (root / "src/lib/dead.ts").read_text() == FILES["src/lib/dead.ts"]

    out = _tsc(root)
    assert out.returncode == 0, out.stdout
    a = (root / "src/lib/a.ts").read_text()
    assert a.startswith('import { createEffect, onMount, onCleanup } from "solid-js";\nfunction inner()')
    assert "    onCleanup(() => clearTimeout(t));\n" in a
    assert "    onCleanup(function stop() {});\n" in a


def test_fix_names_the_findings_it_cannot_fix(tmp_path: Path) -> None:
    """A destructured export has no safe edit: the summary lists it, so the fix count does not read as complete."""
    root = tmp_path.resolve()
    files = {
        "package.json": '{"name": "x"}',
        "src/index.ts": 'import { a } from "./state";\na();\nexport * from "./api";\n',
        # Re-exported by the entry: `inner` is public, so no fix drops its `export`.
        "src/api.ts": "export function outer() { return inner(); }\nexport function inner() { return 1; }\n",
        "src/state.ts": "export const [a, setA] = [() => setA, () => 1];\nexport function local() { return 1; }\nlocal();\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")

    dry = fixes.run(root)
    assert "Would apply 1 fixes in 1 files." in dry
    assert "api.ts" not in dry
    assert "1 findings of these rules have no safe automatic fix; edit them by hand:\n  src/state.ts:1 export-used-in-file-only `setA`" in dry

    assert "Run `srcly findings --refresh` again" in fixes.run(root, apply=True)

    # With no automatic fix left, the manual one is still named.
    again = fixes.run(root)
    assert "Would apply 0 fixes in 0 files." in again
    assert "src/state.ts:1 export-used-in-file-only `setA`" in again


@pytest.mark.skipif(not TSC.exists(), reason="needs client/node_modules (pnpm install in client/)")
def test_verify_drops_the_fix_that_breaks_the_check(tmp_path: Path) -> None:
    """Un-exporting the function half of `tag` breaks the merge with its namespace (TS2395); --verify drops it."""
    root = tmp_path.resolve()
    files = {
        ".gitignore": "out/\n",
        "package.json": json.dumps({
            "name": "lib",
            "types": "./out/index.d.ts",
            "scripts": {"check-types": f"{TSC} -p . --noEmit"},
        }),
        "tsconfig.json": '{"compilerOptions": {"strict": true, "rootDir": "src"}, "include": ["src"]}',
        "src/index.ts": 'export { s } from "./b";\n',
        "src/a.ts": (
            "export function helper(): number { return 2; }\n"
            "export function tag(): number { return 1; }\n"
            "export namespace tag { export const x = 1; }\n"
            "export function make(): number { return helper() + tag() + tag.x; }\n"
        ),
        "src/b.ts": 'import { make } from "./a";\nexport const s = make();\n',
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=env)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, env=env).stdout

    dry = fixes.run(root, verify=True)
    assert "Verified 1 of 2 fixes with . check-types" in dry
    assert "src/a.ts:2 export-used-in-file-only `tag`: . check-types: src/a.ts: error TS2395" in dry
    assert "Would apply 1 fixes in 1 files." in dry
    assert (root / "src/a.ts").read_text() == files["src/a.ts"]
    assert subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, env=env).stdout == status
    assert not (root / "out").exists()

    fixes.run(root, apply=True, verify=True)
    a = (root / "src/a.ts").read_text()
    assert a.startswith("function helper()")
    assert "\nexport function tag()" in a

    # A check script that cannot start checks nothing: its fixes are unverified, never "verified".
    manifest = json.loads((root / "package.json").read_text())
    manifest["scripts"]["check-types"] = "node no-such-checker.js"
    (root / "package.json").write_text(json.dumps(manifest))
    broken = fixes.run(root, verify=True)
    assert "Verified" not in broken
    assert "Unverified 1 fixes, not applied: . check-types fails on the unchanged copy without a type error" in broken
    assert "Would apply 0 fixes in 0 files." in broken


@pytest.mark.skipif(not TSC.exists(), reason="needs client/node_modules (pnpm install in client/)")
def test_verify_writes_nothing_over_a_save_made_while_it_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve()
    check = f'if [ -f "$RAN" ]; then echo "// saved" >> "$SAVE_TO"; fi; touch "$RAN"; {TSC} -p . --noEmit'
    env = _git_repo(root, {
        **STALE,
        "package.json": json.dumps({"name": "app", "scripts": {"check-types": check}}),
        "tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}',
    })
    a = root / "src/a.ts"
    monkeypatch.setenv("SAVE_TO", str(a))
    monkeypatch.setenv("RAN", str(root / ".git" / "ran"))
    # The save shows in git status, so the status guard can stop the write before the bytes guard does.
    with pytest.raises(SystemExit, match="srcly wrote no(thing| fix)"):
        fixes.run(root, apply=True, verify=True)
    assert a.read_text() == STALE["src/a.ts"] + "// saved\n"


def _git_repo(root: Path, files: dict[str, str]) -> dict[str, str]:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=env)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, env=env)
    return env


STALE = {
    "package.json": '{"name": "app"}',
    "src/main.ts": 'import { helper } from "./a";\nimport { other } from "./b";\nconsole.log(helper(), other());\n',
    "src/a.ts": "export function inner() { return 1; }\nexport const helper = () => inner();\n",
    "src/b.ts": "export function deep() { return 2; }\nexport const other = () => deep();\n",
}


def _save_after(monkeypatch: pytest.MonkeyPatch, module, name: str, save) -> None:
    """Run ``save`` right after ``module.name`` returns: an editor save between srcly's read and its write."""
    real = getattr(module, name)

    def wrapped(*args, **kwargs):
        out = real(*args, **kwargs)
        save()
        return out

    monkeypatch.setattr(module, name, wrapped)


def test_write_keeps_a_save_made_after_the_check_read_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#737: a save after the findings read a file is never overwritten."""
    from app.services.findings import runner

    root = tmp_path.resolve()
    _git_repo(root, STALE)
    a = root / "src/a.ts"
    saved_a = "// a note\n" + STALE["src/a.ts"]

    _save_after(monkeypatch, runner, "run_tools", lambda: a.write_text(saved_a))
    out = fixes.run(root, apply=True)
    assert a.read_text() == saved_a
    assert "Applied 1 fixes in 1 files." in out
    assert "Skipped export-used-in-file-only at src/a.ts:1: the file changed after srcly read it" in out


def test_write_is_all_or_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#737, Break-it X2: a save of one file after the plan stops the whole run, so a set of fixes is never written in part."""
    root = tmp_path.resolve()
    _git_repo(root, STALE)
    a, b = root / "src/a.ts", root / "src/b.ts"

    _save_after(monkeypatch, fixes, "plan", lambda: a.write_text("export const a = 3;\n"))
    out = fixes.run(root, apply=True)
    assert a.read_text() == "export const a = 3;\n"
    assert b.read_text() == STALE["src/b.ts"]
    assert "Applied 0 fixes: srcly writes all 2 files of a run or none, and 1 could not be written." in out
    assert "Stopped by: src/a.ts: the file changed after srcly read it" in out
    assert sorted(p.name for p in root.joinpath("src").iterdir()) == ["a.ts", "b.ts", "main.ts"]

    # A save while the file is moved aside makes a new file: srcly leaves it and keeps its own copy beside it.
    monkeypatch.undo()
    a.write_text(STALE["src/a.ts"])
    real_hold = fixes._hold

    def hold(path: Path, data: bytes, held: dict):
        why = real_hold(path, data, held)
        if path == a:
            path.write_text("export const a = 5;\n")
        return why

    monkeypatch.setattr(fixes, "_hold", hold)
    out = fixes.run(root, apply=True)
    assert a.read_text() == "export const a = 5;\n"
    assert b.read_text() == STALE["src/b.ts"]
    kept = list(a.parent.glob(".a.ts.srcly-fix-*"))
    assert [p.read_text() for p in kept] == [STALE["src/a.ts"]]
    assert f"src/a.ts: a file was saved at its path while srcly held it: srcly left the save as it is and what it held in {kept[0].name}" in out
    assert "Applied 0 fixes" in out


def test_write_keeps_the_file_a_handle_writes_to(tmp_path: Path) -> None:
    """Break-it X1: an edit keeps the file's inode, so a later write through a handle opened before srcly ran lands in it."""
    root = tmp_path.resolve() / "repo"
    root.mkdir()
    _git_repo(root, STALE)
    a = root / "src/a.ts"
    os.link(a, tmp_path / "a-link.ts")
    with open(a, "r+b") as handle:
        out = fixes.run(root, {"export-used-in-file-only"}, apply=True)
        assert "Applied 2 fixes in 2 files." in out
        assert a.read_text() == STALE["src/a.ts"].replace("export function inner", "function inner")
        handle.seek(0)
        handle.truncate()
        handle.write(b"export const saved = 1;\n")
    assert a.read_text() == "export const saved = 1;\n"
    assert (tmp_path / "a-link.ts").read_text() == "export const saved = 1;\n"


@pytest.mark.skipif(not TSC.exists(), reason="needs client/node_modules (pnpm install in client/)")
def test_fix_keeps_the_declaration_build_passing(tmp_path: Path) -> None:
    """
    #723, #740: a type that declaration output names through a shorthand field, a destructured binding, an
    unannotated default parameter or an overload signature keeps `export`; an overload set loses `export` on every signature or none (TS2383).
    """
    root = tmp_path.resolve()
    lib = (
        "export interface Short { a: number }\n"
        "export interface Destr { b: number }\n"
        "export interface Over { c: number }\n"
        "export interface Gone { d: number }\n"
        "export interface Dflt { e: number }\n"
        "const DEF: Dflt = { e: 1 };\n"
        "export function fill(o = DEF) { return o; }\n"
        "const short: Short = { a: 1 };\n"
        "const { destr } = { destr: { b: 1 } as Destr };\n"
        "export function make() { return { short, destr }; }\n"
        "export function layout(o: number): Over;\n"
        "export function layout(o: string): string;\n"
        "export function layout(o: unknown): unknown { return o; }\n"
        "export function pick(a: string): number;\n"
        "export function pick(a: number): number;\n"
        "export function pick(a: unknown): number { return a ? 1 : 0; }\n"
        "const gone: Gone = { d: pick(1) };\n"
        "console.log(gone);\n"
    )
    files = {
        "package.json": json.dumps({"name": "lib", "main": "./src/index.ts", "types": "./out/index.d.ts"}),
        "tsconfig.json": json.dumps({"compilerOptions": {"strict": True, "declaration": True, "emitDeclarationOnly": True, "outDir": "out", "rootDir": "src"}, "include": ["src"]}),
        # Another file's declaration output names lib.ts's types through the import: each must stay exported.
        "src/index.ts": 'import { make, layout, fill } from "./lib";\nexport function use() { return [make(), layout(1), fill()] as const; }\n',
        "src/lib.ts": lib,
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    assert _tsc(root).returncode == 0

    fixes.run(root, apply=True)
    out = _tsc(root)
    assert out.returncode == 0, out.stdout
    after = (root / "src/lib.ts").read_text()
    assert after == (
        lib.replace("export interface Gone", "interface Gone").replace("export function pick", "function pick")
    ), after


def test_a_refused_write_puts_every_file_back(tmp_path: Path) -> None:
    """Break-it X12: a file srcly may move but not write (read-only, in a writable folder) stops the run, and every file stays."""
    root = tmp_path.resolve()
    _git_repo(root, STALE)
    (root / "src/b.ts").chmod(0o444)
    out = fixes.run(root, {"export-used-in-file-only"}, apply=True)
    assert "Applied 0 fixes: srcly writes all 2 files of a run or none, and 1 could not be written." in out
    assert "Stopped by: src/b.ts: could not write it: Permission denied" in out
    assert {p.name: p.read_text() for p in (root / "src").iterdir()} == {Path(r).name: t for r, t in STALE.items() if r.startswith("src/")}


def test_a_write_that_fails_part_way_puts_every_file_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#769: a full volume cuts srcly's write short. The file gets its old bytes back, and no file stays held aside,
    also when putting the old bytes back fails too."""
    import errno

    root = tmp_path.resolve()
    _git_repo(root, STALE)
    real = Path.write_bytes
    calls: list[str] = []

    def full(self: Path, data: bytes) -> int:
        if self.name.startswith(".a.ts.srcly-fix-") and (len(calls) < 1 or always):
            calls.append(self.name)
            real(self, data[: len(data) // 2])
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", full)
    for always in (False, True):
        calls.clear()
        out = fixes.run(root, apply=True)
        assert "Applied 0 fixes" in out, out
        assert "src/a.ts: could not write it: No space left on device" in out, out
        names = sorted(p.name for p in root.joinpath("src").iterdir())
        if not always:
            assert names == ["a.ts", "b.ts", "main.ts"], names
            assert {p: (root / p).read_text() for p in STALE} == STALE
        else:
            # The old bytes could not be written back either: no file is left held aside, and srcly names where they are.
            assert "b.ts" in names and "main.ts" in names and not any(n.endswith(".held") for n in names), names
            assert (root / "src/b.ts").read_text() == STALE["src/b.ts"]
            kept = next(line for line in out.splitlines() if "src/a.ts" in line)
            saved = Path(kept.split("its old bytes are in ")[1].rstrip("."))
            assert saved.read_text() == STALE["src/a.ts"], kept


def test_a_root_typed_in_another_case_is_spelled_as_on_disk(tmp_path: Path) -> None:
    (tmp_path / "client").mkdir()
    typed = tmp_path / "CLIENT"
    if not typed.exists():
        pytest.skip("case-sensitive volume: `CLIENT` is another folder")
    assert fixes.on_disk(typed) == tmp_path / "client"


def test_copy_ignored_fills_an_ignored_folder_the_copy_already_holds_for_a_venv(tmp_path):
    from app.services.findings import verify

    top, copy = tmp_path / "top", tmp_path / "copy"
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    (top / ".gitignore").write_text("build/\n")
    (top / "build" / "python-env").mkdir(parents=True)
    (top / "build" / "gen").mkdir()
    (top / "build" / "gen" / "types.d.ts").write_text("export type T = 1;\n")
    (top / "build" / "index.d.ts").write_text("export {};\n")
    # `copy_checkout` made `build/` only to hold the venv's link.
    (copy / "build" / "python-env").mkdir(parents=True)
    verify.copy_ignored(copy, top, {"."})
    assert (copy / "build" / "gen" / "types.d.ts").is_file() and (copy / "build" / "index.d.ts").is_file()
