"""A map's ``code:`` links against the code: stamp, check, and what each says when a gesture changes (real engine)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app import run
from app.services import journeys, journeys_gestures
from app.services.dataflow import engine as dataflow_engine
from app.services.dataflow.availability import ENGINE_DIR
from app.services.dataflow.engine import EngineError

FIXTURE = ENGINE_DIR / "examples" / "gestures"
MAP = "docs/journeys/app.yaml"
needs_engine = pytest.mark.skipif(
    shutil.which("node") is None or not (ENGINE_DIR / "node_modules" / "tsx").is_dir(),
    reason="needs node and `cd engine && pnpm install`",
)
TEXT = """
map: app
title: App
surfaces:
  list: {title: List, files: [src/app.tsx]}
transitions: []
viewport:
  panes: {main: {title: Main, at: main}}
  states: {list: {title: List, shows: {main: list}, pick: null}}
  actions:
    - {in: list, object: a row, do: click, does: Picks it, back: click, code: "src/app.tsx::Row"}
    - {in: list, object: a row, do: cmd-click, does: Opens it, back: Esc, code: "src/app.tsx::Row"}
    - {in: list, object: a row, do: shift-click, does: Picks it, back: click, code: "src/app.tsx::Row"}
    - {in: list, object: a row, do: double-click, does: Opens it, back: Esc}
    - {do: key Up, does: Moves up, back: key Down, code: "src/app.tsx::List"}
    - {do: key Esc, does: Closes it, back: none, code: "src/app.tsx::List::onKey"}
"""


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    root = tmp_path / "app"
    shutil.copytree(FIXTURE, root)
    (root / "docs/journeys").mkdir(parents=True)
    (root / MAP).write_text(TEXT)
    return root


def _edit(root: Path, file: str, old: str, new: str) -> None:
    text = (root / file).read_text()
    assert old in text
    (root / file).write_text(text.replace(old, new))


def _check(root: Path, capsys) -> tuple[int, str]:
    code = journeys.run_check(root, [MAP], "text")
    return code, capsys.readouterr().out


@pytest.mark.parametrize(
    "text, want",
    [
        ("Cmd-click", ("click", "", ("cmd",))),
        ("ctrl-click", ("click", "", ("cmd",))),
        ("key Esc", ("key", "escape", ())),
        ("key Shift-F", ("key", "f", ("shift",))),
        ("key shift-Escape", ("key", "escape", ("shift",))),
        ("key /", ("key", "/", ())),
        ("double-click", ("double-click", "", ())),
    ],
)
def test_a_gesture_reads_the_same_from_a_map_and_from_the_code(text, want) -> None:
    assert tuple(journeys_gestures.parse_do(text)) == want


@needs_engine
def test_check_names_the_gesture_whose_code_changed_and_why(app: Path, capsys) -> None:
    journeys.stamp(app, MAP)
    code, out = _check(app, capsys)
    assert code == 0 and "5 linked to code · 5 current" in out

    # A helper in a file no surface links: the file rule sees nothing, and the arrow key moves two rows.
    _edit(app, "src/helpers.ts", "STEP = 1", "STEP = 2")
    code, out = _check(app, capsys)
    assert code == 1 and "1 changed, 4 current" in out
    assert "changed  src/helpers.ts::STEP\n             key Up · src/app.tsx::List" in out
    with pytest.raises(journeys.StampRefused, match="key Up"):
        journeys.stamp(app, MAP)

    # Reviewed: the stamp takes it. A comment and a rename then change the file and no gesture.
    journeys.stamp(app, MAP, reason="two rows on purpose")
    _edit(app, "src/app.tsx", "const press =", "// one handler for all clicks\n  const press =")
    code, out = _check(app, capsys)
    assert "5 current" in out and "changed  src/app.tsx" in out

    _edit(app, "src/app.tsx", "return props.onOpen(props.item);", "return props.onPick(props.item);")
    _, out = _check(app, capsys)
    assert "1 changed, 4 current" in out and "cmd-click · src/app.tsx::Row" in out
    m = journeys._load(app, MAP, links=journeys.compare_links(app, [MAP])[MAP])
    assert [a["do"] for a in m["viewport"]["actions"] if a["stale"]] == ["cmd-click"]


@needs_engine
def test_check_says_when_a_linked_gesture_is_gone_or_never_was(app: Path, capsys) -> None:
    _edit(app, MAP, "src/app.tsx::List::onKey", "src/app.tsx::List::onKeys")
    journeys.stamp(app, MAP)
    _edit(app, "src/app.tsx", 'else if (key === "ArrowUp") setIndex(moved(index(), -1));', "")
    code, out = _check(app, capsys)
    assert code == 1 and "gone     no such gesture in the code any more\n             key Up" in out
    assert "code-not-found" in out and "no key Esc in src/app.tsx::List::onKeys" in out


@needs_engine
def test_gestures_marks_what_the_map_lacks_and_offers_links(app: Path, capsys) -> None:
    run.main(["journeys", "gestures", str(app), "--map", MAP, "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    rows = {(c["code"], g["do"]): g for c in data["components"] for g in c["gestures"]}
    lacks = {do for (code, do), g in rows.items() if code.endswith("::Row") and not g["on_map"]}
    assert lacks == {"alt-click", "right-click"}
    assert [(u["do"], u["could_be"]) for u in data["unlinked"]] == [("double-click", ["src/app.tsx::Row"])]
    run.main(["journeys", "gestures", str(app), "--map", MAP])
    text = capsys.readouterr().out
    assert "+ alt-click on a Item" in text and "+ = not on the map" in text


@needs_engine
def test_check_finds_a_change_by_any_way_of_asking(app: Path, capsys) -> None:
    """A second button that a component link covers, an absolute map path, and a path alias that a tsconfig moved."""
    (app / "src/two.tsx").write_text(
        'import { go } from "~/go";\nimport { stay } from "./stay";\n'
        "export const Two = () => <p><b onClick={(e) => (e.metaKey ? go() : 0)}>one</b><b onClick={() => stay()}>two</b></p>;\n"
    )
    for name, to in (("go", "/one"), ("go2", "/two"), ("stay", "/stay")):
        (app / f"src/{name}.ts").write_text(f'export const {name.rstrip("2")} = () => location.assign("{to}");\n')
    config = json.loads((app / "tsconfig.json").read_text())
    (app / "config").mkdir()
    (app / "config/base.json").write_text('{"compilerOptions": {"paths": {"~/go": ["../src/go.ts"]}}}')
    (app / "tsconfig.json").write_text(json.dumps({"extends": "./config/base", **config}))
    _edit(app, MAP, "  actions:\n", '  actions:\n    - {in: list, object: two, do: cmd-click, does: Goes, back: Back, code: "src/two.tsx::Two"}\n')
    journeys.stamp(app, MAP)
    assert journeys.run_check(app, [MAP], "text") == 0
    assert "unknown-field" not in capsys.readouterr().out
    for file, old, new in (("src/stay.ts", "/stay", "/gone"), ("config/base.json", "src/go.ts", "src/go2.ts")):
        _edit(app, file, old, new)
        assert journeys.run_check(app, [str(app / MAP)], "text") == 1
        assert "cmd-click · src/two.tsx::Two" in capsys.readouterr().out
        _edit(app, file, new, old)


def test_links_that_cannot_be_compared_fall_back_to_their_files(app: Path, capsys, monkeypatch) -> None:
    def no_engine(*_a, **_k):
        raise EngineError("node-not-found", "Node.js was not found")

    monkeypatch.setattr(dataflow_engine.registry, "run_once", no_engine)
    journeys.stamp(app, MAP)
    code, out = _check(app, capsys)
    assert code == 0 and "5 linked, not compared (Node.js was not found)" in out
    _edit(app, "src/app.tsx", "const press =", "// moved\n  const press =")
    m = journeys._load(app, MAP, links=journeys.compare_links(app, [MAP])[MAP])
    assert [a["do"] for a in m["viewport"]["actions"] if a["stale"]] == ["click", "cmd-click", "shift-click", "key Up", "key Esc"]
