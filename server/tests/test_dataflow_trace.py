"""``srcly trace`` / ``srcly impact`` on the engine's example projects. Skips without Node or engine/node_modules."""

import json
import os
import shutil
from argparse import Namespace
from pathlib import Path

import pytest

from app.services.dataflow import trace
from app.services.dataflow.availability import ENGINE_DIR

EXAMPLES = ENGINE_DIR / "examples"
SNAPSHOT = Path(__file__).parent / "snapshots" / "trace-save-name.md"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None or not (ENGINE_DIR / "node_modules" / "tsx").is_dir(),
    reason="needs node and `cd engine && pnpm install`",
)


@pytest.fixture(autouse=True)
def _dev_engine(monkeypatch):
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")


def _run(capsys, target: str, command: str = "trace", **options) -> tuple[int, str, str]:
    args = Namespace(
        command=command, target=str(EXAMPLES / target), symbol=None, direction="both", format="md",
        depth=None, root=None, limit=12, effects=False, impact=False,
    )
    for key, value in options.items():
        setattr(args, key, value)
    status = trace.run(args)
    out = capsys.readouterr()
    return status, out.out, out.err


def _json(capsys, target: str, **options) -> dict:
    status, out, _ = _run(capsys, target, format="json", **options)
    assert status == 0
    return json.loads(out)


def _ends(result: dict) -> set[tuple[str, int]]:
    return {(n["elementKind"], n["line"]) for n in trace.Graph(result).ends()}


def test_ts_function_forward(capsys):
    result = _json(capsys, "value-flow-basics/src/function-body.ts", symbol="saveName", direction="forward")
    assert result["outcome"] == "ok"
    assert _ends(result) == {("external-effect", 7), ("return", 8)}
    status, text, _ = _run(capsys, "value-flow-basics/src/function-body.ts", symbol="saveName", direction="forward")
    expected = SNAPSHOT.read_text() if SNAPSHOT.is_file() else None
    if expected is None or os.environ.get("SRCLY_UPDATE_SNAPSHOTS"):
        SNAPSHOT.write_text(text)
        expected = text
    assert text == expected


def test_solid_prop_comes_from_its_bindings(capsys):
    result = _json(capsys, "solid-route/src/components/MetricCard.tsx:4:18")
    assert result["outcome"] == "ok" and result["anchor"]["text"] == "props.label"
    origins = {(n["file"], n["label"]) for n in trace.Graph(result).origins()}
    assert ("src/components/RecordSummary.tsx", '"Visible records"') in origins
    assert _ends(result) == {("render-terminal", 4)}


def test_signal_reaches_its_render(capsys):
    result = _json(capsys, "value-flow-basics/src/component-state.tsx", symbol="count")
    assert result["outcome"] == "ok" and result["anchor"]["typeText"] == "Accessor<number>"
    assert _ends(result) == {("render-terminal", 9)}
    assert any(n["label"] == "0" for n in trace.Graph(result).origins())


def test_python_handler_parameter(capsys):
    result = _json(capsys, "python-fastapi/app/routers/items.py", symbol="body")
    assert result["outcome"] == "ok"
    assert [n["label"] for n in trace.Graph(result).origins()] == ["POST /v1/items request body → body"]
    ends = {(n["file"], n["line"]) for n in trace.Graph(result).ends()}
    assert {("app/routers/items.py", 14), ("app/routers/items.py", 15)} <= ends


def test_partial_trace_names_its_stop_and_impact_claims_nothing_safe(capsys):
    result = _json(capsys, "symbol-graph/src/lib/notes.ts", symbol="toDetail")
    assert result["outcome"] == "partial"
    assert {n["reason"] for n in trace.Graph(result).stops()} == {"unproven-handoff", "framework-runtime"}
    # `root` scopes the refs index to the example: the Git root would index all of srcly (about 40 s).
    status, text, _ = _run(capsys, "symbol-graph/src/lib/notes.ts", command="impact", symbol="toDetail", root=str(EXAMPLES / "symbol-graph"))
    assert status == 0
    # The uses `srcly refs` binds are listed too, each with how it was bound.
    assert "## References (1 outside tests, 0 in tests; each row says how it was bound" in text
    assert [line for line in text.splitlines() if "fetchNote · call" in line] == ["- src/server/notes.ts:8 fetchNote · call exact"]
    assert "fields read: `id`, `sourceId`, `tagsJson`, `title`" in text
    assert "- src/server/notes.ts: fetchNote:8" in text
    assert "- Safe to change (0):\n  - nothing proven safe" in text
    assert "unproven-handoff at src/lib/notes.ts:7" in text


def test_impact_on_a_type_alias_lists_its_references(capsys):
    # `refs` declares a type alias (and an interface); impact asks it for the References it lists (#689).
    status, text, _ = _run(capsys, "symbol-graph/src/lib/notes.ts:3", command="impact", symbol="NoteDetail", root=str(EXAMPLES / "symbol-graph"))
    assert "## References (" in text
    assert "toDetail · type" in text


def test_ambiguous_name_lists_candidates(capsys):
    status, out, err = _run(capsys, "value-flow-basics/src/function-body.ts", symbol="name")
    assert status == 2 and out == ""
    assert "parameter `name` line 6" in err and "parameter `name` line 12" in err


def test_effects_and_clear_failures(capsys):
    status, text, _ = _run(capsys, "symbol-graph/src/server/notes.ts", effects=True)
    assert status == 0
    assert "function `fetchNote`" in text and "throw `new Error(`No note ${id}`)`" in text
    status, out, err = _run(capsys, "python-fastapi/app/store.py", effects=True)
    assert status == 1 and out == "" and "TypeScript-only" in err
    status, _, err = _run(capsys, "value-flow-basics/README.md", symbol="x")
    assert status == 1 and "unsupported language" in err


def test_impact_on_a_type_member_lists_the_uses_the_checker_binds(capsys):
    # `Label.label` (a field of a store's state type): its reads in any file, never `other`'s own `label`.
    target = "value-flow-basics/src/zustand-vanilla.tsx:8"
    status, text, _ = _run(capsys, target, command="impact", symbol="label")
    assert status == 0  # not traced, but answered
    assert "## Uses the checker binds to this member (1 in 1 file: 1 read)" in text
    assert "- src/zustand-vanilla.tsx:13 read `return <b>{labels.getState().label}</b>;" in text
    assert "zustand-vanilla.tsx:16" not in text
    assert "Found by name" not in text
    # A props type's member keeps the trace of its read in its own file: the bindings that set it.
    status, text, _ = _run(capsys, "solid-route/src/components/MetricCard.tsx:1", command="impact", symbol="label")
    assert status == 0
    assert '- src/components/RecordSummary.tsx:7 component-prop-binding `label="Visible records"`' in text
    assert "## Uses the checker binds to this member (1 in 1 file: 1 read)" in text


def test_impact_selects_a_quoted_type_member(capsys, tmp_path):
    # #816, #741: `'aria-label'` is a member's name too; `--symbol aria-label` picks it and lists its bound uses.
    (tmp_path / "tsconfig.json").write_text('{ "compilerOptions": { "strict": true, "target": "es2022" }, "include": ["src"] }\n')
    src = tmp_path / "src"
    src.mkdir()
    (src / "props.ts").write_text("export type Props = {\n  'aria-label': string;\n  title: string;\n};\n")
    # #741: `Props["aria-label"]` in a type is a use of the member too.
    (src / "use.ts").write_text('import type { Props } from "./props";\nexport type Label = Props["aria-label"];\nexport const label = (p: Props): Label => p["aria-label"];\n')
    status, text, err = _run(capsys, str(src / "props.ts"), command="impact", symbol="aria-label", root=str(tmp_path))
    assert status == 0, err
    assert "# Impact of type member aria-label (src/props.ts:2)" in text
    assert "## Uses the checker binds to this member (2 in 1 file: 1 read, 1 type)" in text
    assert "- src/use.ts:2 type `export type Label" in text
    assert "- src/use.ts:3 read" in text


def test_impact_keeps_its_trace_when_the_bound_uses_fail(capsys, monkeypatch):
    # #817: a failed `symbolRefs` after a good trace names the missing part; the trace still prints.
    query = trace.Session.query

    def failing(self, op, params):
        if op == "symbolRefs":
            raise trace.TraceError("Data flow not analyzed (timed-out): symbolRefs did not answer")
        return query(self, op, params)

    monkeypatch.setattr(trace.Session, "query", failing)
    status, text, err = _run(capsys, "solid-route/src/components/MetricCard.tsx:1", command="impact", symbol="label")
    assert status == 0, err
    assert '- src/components/RecordSummary.tsx:7 component-prop-binding `label="Visible records"`' in text
    assert "## Uses the checker binds to this member\n- Data flow not analyzed (timed-out): symbolRefs did not answer" in text


def test_impact_lists_callers_that_discard_the_result(capsys, tmp_path):
    # #667: `await runDelete(id)` keeps no result, so Readers is 0; the call is still a proven caller.
    (tmp_path / "tsconfig.json").write_text('{ "compilerOptions": { "strict": true, "target": "es2022" }, "include": ["src"] }\n')
    src = tmp_path / "src"
    src.mkdir()
    (src / "umap.ts").write_text(
        "type Action<A extends unknown[], R> = ((...args: A) => Promise<R>) & { url: string };\n"
        "declare function action<A extends unknown[], R>(fn: (...args: A) => Promise<R>): Action<A, R>;\n"
        "declare function useAction<A extends unknown[], R>(a: Action<A, R>): (...args: A) => Promise<R>;\n"
        "const deleteUmap = action(async (id: string) => ({ id }));\n"
        "export function Page(props: { id: string }) {\n"
        "  const runDelete = useAction(deleteUmap);\n"
        "  return async () => {\n"
        "    await runDelete(props.id);\n"
        "  };\n"
        "}\n"
    )
    status, text, _ = _run(capsys, str(src / "umap.ts"), command="impact", symbol="runDelete", root=str(tmp_path))
    assert status == 0
    assert "## Readers (0)\n- none drawn: each call under Callers discards its result" in text
    assert "## Callers (1)\n- src/umap.ts:8 call `runDelete(props.id)`" in text
    assert "  - src/umap.ts:8 call `runDelete(props.id)`" in text  # a place to check


def test_impact_lists_references_for_a_file_outside_the_program(capsys, tmp_path):
    # #1015: the index reads `ref/a.js`, the tsconfig leaves it out. `refs` lists its uses; `impact` must too.
    (tmp_path / "tsconfig.json").write_text('{ "compilerOptions": { "strict": true }, "include": ["src"] }\n')
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ok.ts").write_text("export const ok = 1;\n")
    (tmp_path / "ref").mkdir()
    (tmp_path / "ref" / "a.js").write_text("var scope = {};\nscope.x = 1;\nconsole.log(scope);\n")
    status, text, err = _run(capsys, str(tmp_path / "ref" / "a.js") + ":1", command="impact", symbol="scope", root=str(tmp_path))
    assert "Data flow not analyzed (not-found)" in text + err
    assert "## References" in text
    assert "## References (2 outside tests" in text


def test_member_read_columns_count_utf16_units_like_the_engine(tmp_path):
    # #742: "é" is 2 UTF-8 bytes and "😀" 4, but 1 and 2 UTF-16 units; a byte column missed the engine's read.
    f = tmp_path / "card.ts"
    f.write_text('const t = "é😀" + props.label;\n', encoding="utf-8")
    [(line, start, end, text, col)] = trace.member_reads(f, "label")
    prefix = 'const t = "é😀" + '
    assert (line, text) == (1, "props.label")
    assert start == len(prefix.encode("utf-16-le")) // 2 + 1 == 19  # 11 + é 1 + 😀 2 + 4 units, then 1-based
    assert (end, col) == (start + len("props.label"), start + len("props."))
