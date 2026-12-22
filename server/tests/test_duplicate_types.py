import time
from pathlib import Path

import pytest

from app.services.findings import duplicate_types
from app.services.findings.duplicate_types import check_files
from app.services.findings import overlay, tools
from app.services.findings.model import FindingsResult
from app.services.findings.tools import ToolTimeout


def write(root: Path, rel: str, text: str) -> str:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return str(p)


def run(root: Path, files: list[str]):
    findings, _ = check_files(root.resolve(), files, "srcly-dup-types", time.monotonic() + 30)
    return {(Path(f.path).relative_to(root.resolve()).as_posix(), f.line): f.message for f in findings}


def test_a_local_copy_of_an_exported_type_is_reported_and_look_alikes_are_not(tmp_path: Path):
    files = [
        write(
            tmp_path,
            "src/api.ts",
            "export type Doc = { id: string; title: string; path?: string | null; createdAt: string; archive?: unknown };\n"
            "interface Run { id: string; status: string; startedAt: string }\n"
            "export { Run };\n"
            "export type Point = { x: number; y: number };\n",
        ),
        # A subset with quoted and optional keys: 4 of its 5 field names are in the exported Doc.
        write(
            tmp_path,
            "src/view.tsx",
            "type Doc = { id: string; 'title': string; path?: string | null; createdAt?: string; extra: number };\n",
        ),
        # An interface copy of a type exported through `export { Run }`.
        write(tmp_path, "src/runs.ts", "interface Run { id: string; status: string; startedAt: string; note?: string }\n"),
        # Two shared names are too common to mean a copy.
        write(tmp_path, "src/canvas.ts", "type Point = { x: number; y: number };\n"),
        # Same name, different shape: only 1 of 4 fields matches.
        write(tmp_path, "src/other.ts", "type Doc = { id: string; a: 1; b: 2; c: 3 };\n"),
        # Same field names, different field types: a layout tree is not the exported payload tree.
        write(tmp_path, "src/tree.ts", "export interface Node { name: string; path: string; kind: 'a' | 'b'; children?: Node[] }\n"),
        write(tmp_path, "src/layout.ts", "interface Node<T> { name: string; path: string; kind: 'x'; children?: Node<T>[] }\n"),
        # Literal types keep their spaces: "In Progress" is not "InProgress". Formatting and comments do not count.
        write(tmp_path, "src/status.ts", 'export type State = { a: "In Progress"; b: "On Hold"; c: "Not Set"; d: string | null };\n'),
        write(tmp_path, "src/board.ts", 'type State = { a: "InProgress"; b: "OnHold"; c: "NotSet"; d: string|null };\n'),
        write(tmp_path, "src/badge.ts", 'type State = { a: "In Progress" /* shown */; b:   "On Hold"; c: "Not Set"; d: string |\n null };\n'),
        # `export default Options` exports the interface declared above it.
        write(tmp_path, "src/opts.ts", "export interface Options { a: string; b: number; c: boolean }\n"),
        write(tmp_path, "src/plugin.ts", "interface Options { a: string; b: number; c: boolean }\nexport default Options;\n"),
        write(tmp_path, "src/plugin2.ts", "export default interface Options { a: string; b: number; c: boolean }\n"),
        # Exported on both sides: two public types, not a hidden copy.
        write(tmp_path, "src/public.ts", "export type Run = { id: string; status: string; startedAt: string };\n"),
        # Tests may restate a type on purpose.
        write(tmp_path, "src/view.test.ts", "type Doc = { id: string; title: string; path: string; createdAt: string };\n"),
    ]
    found = run(tmp_path, files)
    assert set(found) == {("src/view.tsx", 1), ("src/runs.ts", 1), ("src/badge.ts", 1)}
    assert "exported `Doc` in src/api.ts:1 (4 of its 5 fields" in found[("src/view.tsx", 1)]
    # Two exported `Run`s tie on shared fields; the first path wins, so the message is stable.
    assert "src/api.ts:2" in found[("src/runs.ts", 1)]


def test_oversized_files_are_skipped_and_an_expired_deadline_times_out(tmp_path: Path, monkeypatch):
    big = write(tmp_path, "src/generated.ts", "type Doc = { id: string; title: string; path: string };\n" * 40)
    small = write(tmp_path, "src/api.ts", "export type Doc = { id: string; title: string; path: string };\n")
    monkeypatch.setattr(duplicate_types, "MAX_ANALYZED_FILE_BYTES", 500)
    monkeypatch.setattr(duplicate_types, "object_types", lambda path, *a: pytest.fail(f"parsed {path}") if "generated" in path else [])
    _, checked = check_files(tmp_path.resolve(), [big, small], "t", time.monotonic() + 30)
    assert checked == [str(Path(small).resolve())]
    with pytest.raises(ToolTimeout):
        check_files(tmp_path.resolve(), [small], "t", time.monotonic() - 1)


def test_an_unreadable_file_makes_the_run_na_and_keeps_the_other_findings(tmp_path: Path, monkeypatch):
    shape = "{ id: string; title: string; path: string }"
    files = [
        write(tmp_path, "src/api.ts", f"export type Doc = {shape};\n"),
        write(tmp_path, "src/view.ts", f"type Doc = {shape};\n"),
        write(tmp_path, "src/locked.ts", f"type Doc = {shape};\n"),
    ]
    real = Path.read_bytes

    def read_bytes(self):
        if self.name == "locked.ts":
            raise PermissionError(13, "Permission denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    tool_run, findings = tools.run(duplicate_types.DuplicateTypeTool(tmp_path.resolve(), files))
    assert tool_run.status == "na"
    assert "src/locked.ts (Permission denied)" in tool_run.reason
    assert [Path(f.path).name for f in findings] == ["view.ts"]
    # The code viewer shows what was found as a lower bound: partial, with the failed run's reason. So does the
    # tree, which reads the same projection cell.
    result = FindingsResult(root=str(tmp_path.resolve()), status="ok", tools=[tool_run], findings=findings)
    shown = overlay.file_findings(findings[0].path, result)
    assert shown["status"] == "partial" and len(shown["findings"]) == 1
    assert "src/locked.ts (Permission denied)" in shown["reason"]
    assert overlay.file_counts(findings[0].path, result)[0] == 1
    tree = {"type": "folder", "path": str(tmp_path.resolve()), "children": [
        {"type": "file", "path": str(Path(f).resolve())} for f in files]}
    view = overlay.apply_to_tree(tree, result)["children"][1]["metrics"]
    assert view["finding_count"] == 1 and "src/locked.ts (Permission denied)" in view["partial_reasons"]["finding_count"]


def test_a_type_that_lacks_fields_is_not_offered_as_a_replacement(tmp_path: Path):
    """#1047: `Step` in steps.ts has no `parent` or `ready`; `WorkNode` has every field the copy uses."""
    steps = write(tmp_path, "steps.ts", "export interface Step { id: string; title: string; status: string; deps: string[]; kind: string }\n")
    node = write(tmp_path, "actions.ts", "export type WorkNode = { id: string; title: string; status: string; deps: string[]; parent: string; ready: boolean };\n")
    streams = write(
        tmp_path, "streams.ts",
        "type Step = { id: string; title: string; status: string; deps?: string[]; ready?: boolean; parent?: string };\n",
    )
    full = write(tmp_path, "view.ts", "type Step = { id: string; title: string; status: string };\n")

    got = run(tmp_path, [steps, node, streams, full])
    assert "Import that type" in got[("view.ts", 1)]
    message = got[("streams.ts", 1)]
    assert "`Step` there has no `parent`, `ready`" in message and "Import that type" not in message
    assert "`WorkNode` in actions.ts:1 has all of them" in message
    assert "`deps`, `parent`, `ready` are optional in only one" in message

    alone = run(tmp_path, [steps, streams])[("streams.ts", 1)]
    assert "Import that type" not in alone and "WorkNode" not in alone

    write(tmp_path, "steps.ts", "interface Base { parent?: string; ready?: boolean }\nexport interface Step extends Base { id: string; title: string; status: string; deps: string[] }\n")
    assert "extends another type, which may" in run(tmp_path, [steps, streams])[("streams.ts", 1)]


def test_a_copy_with_another_field_type_is_not_told_to_import(tmp_path: Path) -> None:
    """Break-it X3: every field name is there, but `status` holds something else."""
    write(tmp_path, "src/public.ts", "export interface Box { id: string; owner: string; at: string; status: number }\n")
    files = [write(tmp_path, "src/local.ts", "interface Box { id: string; owner: string; at: string; status: string }\n"), "src/public.ts"]
    found, _ = check_files(tmp_path.resolve(), files, "srcly-duplicate-types", float("inf"))
    assert len(found) == 1 and "`status` has another declared type there" in found[0].message
    assert "Import that type" not in found[0].message
