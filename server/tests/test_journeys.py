"""User flow maps ("journeys"): loading schema v0, checking references, and freshness against a stamp."""

from __future__ import annotations

import json

from pathlib import Path

import pytest

from app import run
from app.services import journeys

MAP = """
map: demo
title: Demo app
groups: {start: Start}
surfaces:
  home: {title: Home, group: start, files: [src/home.ts], capability: home-page, shots: [shots/home.png]}
  list: {title: List, files: [src/list.ts], summary: rows and a filter}
  other: {title: Other app page, files: [elsewhere/page.ts]}
  p_find: {title: Find anything, status: proposed}
transitions:
  - {from: home, to: list, label: Open list}
  - {from: list, to: nowhere, label: Broken}
verbs:
  Ponder: {does: Think it over, kind: think}
  Ask: Send a question to the agent.
scenarios:
  - id: s1
    title: Find a row
    paths:
      - name: Today
        kind: click
        steps:
          - {at: home, verbs: [Click], do: Open list, p: 0.8, shot: {src: steps/1.png, full: steps/1-full.png}, capture: {act: click}}
          - {at: list, via: [home], verbs: [Scan, Ponder], p: 1.5}
          - {at: list, verbs: [Juggle]}
"""


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "src/home.ts").write_text("export const home = 1;\n")
    (tmp_path / "src/list.ts").write_text("export const list = 1;\n")
    (tmp_path / "docs/journeys").mkdir(parents=True)
    (tmp_path / "docs/journeys/demo.yaml").write_text(MAP)
    return tmp_path


def test_load_normalizes_schema_v0_and_names_bad_references(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    m = journeys.load(root, "docs/journeys/demo.yaml")

    assert [s["id"] for s in m["surfaces"]] == ["home", "list", "other", "p_find"]
    assert m["surfaces"][0]["capabilities"] == ["home-page"]
    assert m["surfaces"][0]["shots"] == [{"src": "shots/home.png"}]
    assert m["surfaces"][1]["summary"] == "rows and a filter"
    assert m["surfaces"][3]["status"] == "proposed"
    step1, step2, step3 = m["scenarios"][0]["paths"][0]["steps"]
    assert step1["shots"] == [{"src": "steps/1.png", "full": "steps/1-full.png"}] and "capture" not in step1
    assert step2["via"] == ["home"] and step2["p"] is None  # an estimate outside 0..1 is dropped, and named
    # A map's verbs extend the default list: a mapping gives the family, a sentence describes it.
    assert m["verbs"]["Ponder"] == "think" and m["verb_docs"]["Ask"] == "Send a question to the agent."
    messages = " | ".join(p["message"] for p in m["problems"])
    assert "'nowhere' is not a surface" in messages
    assert "p must be an estimate from 0 to 1" in messages
    assert "verb 'Juggle'" in messages
    # No capability map in this repo: the ID is kept, unresolved, with no warning.
    assert m["capabilities"] == {"map": False, "ids": {"home-page": {"exists": None}}}


def test_capability_ids_resolve_against_the_capability_map(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs/capabilities").mkdir()
    (root / "docs/capabilities/app.yaml").write_text("home-screen:\n  title: Home\n  promise: Shows the home page.\n")
    m = journeys.load(root, "docs/journeys/demo.yaml")
    assert m["capabilities"]["ids"]["home-page"] == {"exists": False}
    assert any("capability 'home-page' is not in docs/capabilities" in p["message"] for p in m["problems"])


def test_freshness_warns_when_a_linked_file_changes_after_the_stamp(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    rel = "docs/journeys/demo.yaml"

    first = journeys.load(root, rel)["freshness"]
    assert first["status"] == "unstamped"
    states = {f["path"]: f["state"] for f in first["files"]}
    assert states == {"src/home.ts": "unstamped", "src/list.ts": "unstamped", "elsewhere/page.ts": "not-in-repo"}

    stamped = journeys.stamp(root, rel)["freshness"]
    assert stamped["status"] == "fresh" and (root / "docs/journeys/demo.lock.json").is_file()
    # Fresh, but the demo map has errors (a move to a surface it lacks, odds of 1.5), and errors fail the check.
    assert journeys.run_check(root, [], "text") == 1

    (root / "src/list.ts").write_text("export const list = 2;\n")
    (root / "src/home.ts").unlink()
    after = journeys.load(root, rel)["freshness"]
    assert after["status"] == "needs-review"
    assert {f["path"]: f["state"] for f in after["files"]} == {
        "src/home.ts": "missing",
        "src/list.ts": "changed",
        "elsewhere/page.ts": "not-in-repo",
    }
    assert after["stale_surfaces"] == ["home", "list"]
    assert journeys.run_check(root, [], "text") == 1
    # The check never edits the map.
    assert (root / rel).read_text() == MAP


def test_a_stamp_covers_proposals_and_cited_code(tmp_path: Path) -> None:
    # #863: a proposal edit, a change to code only a step cites, and a lock from before both were stamped.
    root = _repo(tmp_path)
    rel = "docs/journeys/demo.yaml"
    (root / "src/loan.ts").write_text("export function createLoan() { return 1; }\n")
    (root / rel).write_text(MAP.replace("{at: list, verbs: [Juggle]}", "{at: list, verbs: [Juggle], outcome: wrong-result, cite: src/loan.ts::createLoan}"))
    (root / "docs/journeys/demo").mkdir()
    (root / "docs/journeys/demo/renew.yaml").write_text("proposal: Renew\nsummary: Renew from the list\n")
    journeys.stamp(root, rel)
    lock = json.loads((root / "docs/journeys/demo.lock.json").read_text())
    assert "src/loan.ts" in lock["files"] and list(lock["proposals"]) == ["renew.yaml"]
    assert journeys.load(root, rel)["freshness"]["status"] == "fresh"

    (root / "docs/journeys/demo/renew.yaml").write_text("proposal: Renew\nsummary: Renew from the book page\n")
    fr = journeys.load(root, rel)["freshness"]
    assert fr["status"] == "needs-review" and fr["map_edited"] and fr["proposals"] == [{"file": "renew.yaml", "state": "changed"}]
    assert "proposals renew.yaml changed" in journeys_digest.render_map(journeys.load(root, rel))
    journeys.stamp(root, rel)  # the map was edited, so no reason is needed

    (root / "src/loan.ts").write_text("export function createLoan() { return 2; }\n")
    m = journeys.load(root, rel)
    fr = m["freshness"]
    assert fr["status"] == "needs-review" and not fr["map_edited"] and fr["stale_cites"] == [{"scenario": "s1", "path": "s1-1", "step": 3}]
    assert {"path": "s1-1", "step": 3, "at": "list"} in m["analysis"]["scenarios"][0]["stale_steps"]
    assert "cited code src/loan.ts changed (cited by s1 · s1-1 step 3)" in journeys_digest.render_map(m)
    with pytest.raises(journeys.StampRefused):
        journeys.stamp(root, rel)
    assert journeys.stamp(root, rel, reason="same result")["freshness"]["status"] == "fresh"

    # A lock written before proposals and cited code were stamped needs review until it is stamped again.
    lock = json.loads((root / "docs/journeys/demo.lock.json").read_text())
    del lock["proposals"]
    (root / "docs/journeys/demo.lock.json").write_text(json.dumps(lock))
    fr = journeys.load(root, rel)["freshness"]
    assert fr["status"] == "needs-review" and fr["coverage"] == "incomplete"
    assert journeys.stamp(root, rel)["freshness"]["coverage"] == "complete"


def test_list_and_paths_outside_the_repo(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs/journeys/broken.yaml").write_text("surfaces: {a: {title: A}\n")
    listed = {m["file"]: m for m in journeys.list_maps(root)}
    assert listed["docs/journeys/demo.yaml"]["surfaces"] == 4
    assert "not valid YAML" in listed["docs/journeys/broken.yaml"]["error"]
    with pytest.raises(journeys.MapError):
        journeys.load(root, "../outside.yaml")
    with pytest.raises(journeys.MapError):
        journeys.load(root, "src/home.ts")


def test_asset_follows_shots_base_and_serves_only_images(tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    pictures = tmp_path / "planning/feature-map"
    (pictures / "steps").mkdir(parents=True)
    (pictures / "steps/1.png").write_bytes(b"\x89PNG")
    (pictures / "notes.txt").write_text("secret")
    text = (root / "docs/journeys/demo.yaml").read_text()
    (root / "docs/journeys/demo.yaml").write_text("shots_base: ../../../planning/feature-map\n" + text)

    assert journeys.asset(root, "docs/journeys/demo.yaml", "steps/1.png") == (pictures / "steps/1.png").resolve()
    assert journeys.asset(root, "docs/journeys/demo.yaml", "notes.txt") is None
    assert journeys.asset(root, "docs/journeys/demo.yaml", "steps/missing.png") is None


def test_unmapped_moves_are_problems_that_point_at_the_step(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs/journeys/jump.yaml").write_text(
        """
surfaces: {a: {title: A}, b: {title: B}, c: {title: C}}
transitions: [{from: a, to: b}]
scenarios:
  - id: s
    paths:
      - id: today
        steps:
          - {at: a}
          - {at: b}
          - {at: c}
          - {at: b, via: [a]}
"""
    )
    m = journeys.load(root, "docs/journeys/jump.yaml")
    moves = [p for p in m["problems"] if "no move" in p["message"]]
    # b → c has no transition; the last step starts at its via (a → b exists), so it needs no move from c.
    assert [(p["path"], p["step"]) for p in moves] == [("today", 3)]
    assert moves[0]["scenario"] == "s" and "from B to C" in moves[0]["message"]


def test_maps_are_found_anywhere_under_docs_by_shape(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs/intent/examples").mkdir(parents=True)
    (root / "docs/intent/examples/other.yaml").write_text("map: other\nsurfaces: {x: {title: X}}\ntransitions: []\n")
    (root / "docs/intent/examples/notes.yaml").write_text("title: not a map\nitems: [1, 2]\n")
    found = journeys.find_maps(root)
    assert found == ["docs/journeys/demo.yaml", "docs/intent/examples/other.yaml"]
    listed = {m["file"]: m for m in journeys.list_maps(root)}
    assert listed["docs/intent/examples/other.yaml"]["folder"] == "docs/intent/examples"
    assert listed["docs/journeys/demo.yaml"]["problems"] > 0


def test_version_moves_when_a_linked_file_changes(tmp_path: Path) -> None:
    import os

    root = _repo(tmp_path)
    before = journeys.version(root, "docs/journeys/demo.yaml")
    assert journeys.version(root, "docs/journeys/demo.yaml") == before
    target = root / "src/list.ts"
    target.write_text("export const list = 2;\n")
    st = target.stat()
    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert journeys.version(root, "docs/journeys/demo.yaml") != before


def test_the_stream_sends_the_version_at_once_and_again_when_a_linked_file_changes(tmp_path: Path) -> None:
    import asyncio
    import os

    from app.routers import journeys as routes

    root = _repo(tmp_path)
    rel = "docs/journeys/demo.yaml"

    class Open:
        async def is_disconnected(self) -> bool:
            return False

    async def read() -> None:
        first = journeys.version(root, rel)
        events = routes.version_events(root, rel, first, Open(), tick=0.01)
        assert await anext(events) == f"retry: 2000\n\ndata: {first}\n\n"
        assert await anext(events) == ": keep-alive\n\n"
        target = root / "src/list.ts"
        st = target.stat()
        os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        moved = journeys.version(root, rel)
        assert await anext(events) == f"data: {moved}\n\n" and moved != first
        assert journeys.load(root, rel)["version"] == moved  # the view compares the two
        routes.stopping.set()  # Ctrl+C
        try:
            with pytest.raises(StopAsyncIteration):
                await anext(events)
        finally:
            routes.stopping.clear()

    asyncio.run(read())


def test_a_load_is_reused_until_its_version_moves_and_then_matches_a_fresh_load(tmp_path: Path) -> None:
    import os
    import threading

    root = _repo(tmp_path)
    rel = "docs/journeys/demo.yaml"
    # A step cites a file no surface links: editing it must refresh the cached map too.
    (root / "src/util.ts").write_text("export const other = 1;\n")
    (root / rel).write_text(MAP.replace("p: 0.8,", "p: 0.8, cite: src/util.ts::helper,"))
    loads = []
    real = journeys._load
    journeys._load = lambda *a, **k: loads.append(1) or real(*a, **k)
    try:
        threads = [threading.Thread(target=journeys.load, args=(root, rel)) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        journeys.list_maps(root)
        journeys.file_index(root)
        assert len(loads) == 1, "the list, the file index and concurrent opens share one load"

        def touch(f: str, text: str) -> None:
            p = root / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
            st = p.stat()
            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

        def cite_found() -> bool:
            step = journeys.load(root, rel)["scenarios"][0]["paths"][0]["steps"][0]
            return step["cites"][0]["found"]

        assert not cite_found()
        touch("src/util.ts", "export function helper() {}\n")
        assert cite_found()
        touch("docs/capabilities/app.yaml", "home-page:\n  title: Home\n  promise: Shows home.\n")
        assert journeys.load(root, rel)["capabilities"]["ids"]["home-page"]["exists"] is True
        journeys.stamp(root, rel)
        assert journeys.load(root, rel)["freshness"]["status"] == "fresh"
        touch("src/list.ts", "export const list = 3;\n")
        assert journeys.load(root, rel)["freshness"]["status"] == "needs-review"
        n = len(loads)
        assert journeys.load(root, rel) == {**real(root, rel), "version": journeys.version(root, rel)}
        assert len(loads) == n
    finally:
        journeys._load = real


def test_file_index_names_the_surfaces_and_steps_behind_a_file(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    idx = journeys.file_index(root)
    [entry] = idx["src/list.ts"]
    assert entry["surface"] == "list" and entry["map"] == "docs/journeys/demo.yaml"
    assert entry["steps"] == 2  # two steps of s1 stand on the list surface
    assert entry["state"] == "unstamped"


# ---- Teaching check, digest, drift -----------------------------------------------------------------------

import subprocess  # noqa: E402

from app.services import journeys_digest, journeys_drift  # noqa: E402

FLOW = """
map: flow
groups: {shell: On every screen, pages: Pages}
surfaces:
  sidebar: {title: Sidebar, group: shell}
  ask: {title: Ask box, group: shell}
  home: {title: Home, group: pages, files: [src/home.tsx]}
  list: {title: List, group: pages, controls: [Open list, Filter rows]}
  convo: {title: Answer, group: pages}
  p_find: {title: Find anything, status: proposed}
transitions:
  - {from: home, to: list, label: Open list}
  - {from: ask, to: convo, label: Enter}
  - {from: sidebar, to: list, label: List}
  - {from: p_find, to: list, label: Enter, status: proposed}
scenarios:
  - id: s1
    title: Find a row
    gaps: [Search by name]
    paths:
      - {name: Click, kind: click, steps: [{at: home, verbs: [Click], p: 0.9, why: plain}, {at: list, verbs: [Scan], p: 0.4, why: long}, {at: convo, verbs: [Ask], p: 0.5, why: guess}]}
      - {name: Ask, kind: agent, steps: [{at: convo, verbs: [Ask], p: 0.6, why: ok, sees: typo}]}
      - {name: Proposed, kind: proposed, steps: [{at: p_find, verbs: [Type], p: 0.9, why: new, adds: A search box}, {at: list, verbs: [Read], p: 0.5}]}
"""


def _flow(tmp_path: Path, text: str = FLOW) -> Path:
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src/home.tsx").write_text('export const Home = () => <button title="Open list">Open list</button>;\n')
    (tmp_path / "docs/journeys").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs/journeys/flow.yaml").write_text(text)
    return tmp_path


def _codes(m: dict) -> dict:
    out: dict = {}
    for p in m["problems"]:
        out.setdefault(p["code"], []).append(p)
    return out


def test_check_names_each_rule_with_the_yaml_that_fixes_it(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path), "docs/journeys/flow.yaml")
    codes = _codes(m)
    # list → convo has no transition; the ask box is on every screen and leads there, so the fix names it.
    (move,) = codes["missing-move"]
    assert move["move"] == {"from": "list", "to": "convo"} and (move["scenario"], move["step"]) == ("s1", 3)
    assert "{from: list, to: convo" in move["fix"] and "via: [ask]" in move["fix"] and "surfaces.ask.global: true" in move["fix"]
    # A typo'd field is named with the field it meant; a proposed step with no adds and odds with no why are hints.
    (typo,) = codes["unknown-field"]
    assert "'sees'" in typo["message"] and "'see'" in typo["fix"] and typo["step"] == 1
    assert codes["odds-without-why"][0]["severity"] == "hint" and codes["odds-without-why"][0]["step"] == 2
    assert [p["severity"] for p in codes.get("proposed-step-no-adds", [])] == ["hint"]


def test_a_global_surface_clears_moves_through_it(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, FLOW.replace("ask: {title: Ask box, group: shell}", "ask: {title: Ask box, group: shell, global: true}")), "docs/journeys/flow.yaml")
    assert "missing-move" not in _codes(m)
    assert next(s for s in m["surfaces"] if s["id"] == "ask")["global"] is True


def test_a_today_path_on_a_proposed_surface_is_named(tmp_path: Path) -> None:
    text = FLOW.replace("{at: convo, verbs: [Ask], p: 0.6, why: ok, sees: typo}", "{at: p_find, verbs: [Ask], p: 0.6, why: ok}")
    (p,) = _codes(journeys.load(_flow(tmp_path, text), "docs/journeys/flow.yaml"))["today-on-proposed"]
    assert p["path"] == "s1-2" and "Find anything" in p["message"]


def test_analysis_gives_odds_hardest_step_and_what_the_proposal_needs(tmp_path: Path) -> None:
    a = journeys.load(_flow(tmp_path), "docs/journeys/flow.yaml")["analysis"]
    (s,) = a["scenarios"]
    click, ask, proposed = s["paths"]
    assert click["odds"] == pytest.approx(0.9 * 0.4 * 0.5) and click["hardest"] == {"step": 2, "p": 0.4, "at": "list"}
    # The step that loses the most people is not always the hardest one: step 2 loses 54 of 100, step 3 only 18.
    assert click["biggest_loss"]["step"] == 2
    assert (s["best_today"], s["best_proposed"]) == ("s1-2", "s1-3")
    # 0.45 for the proposal is below Ask's 0.6 today: the flag says so instead of leaving the reader to compare.
    assert proposed["odds"] == pytest.approx(0.45) and "proposal-not-better" in s["flags"]
    assert s["needs"] == [{"step": 1, "at": "p_find", "adds": "A search box", "new_surface": True}]
    assert a["build"][0]["surface"] == "p_find" and a["build"][0]["scenarios"] == ["s1"]
    assert a["headline"].startswith("1 of 1 scenarios work today") and "beat the best path today in 0 of 1" in a["headline"]


def test_analysis_decides_whether_the_proposal_is_worth_building(tmp_path: Path) -> None:
    a = journeys.load(_flow(tmp_path), "docs/journeys/flow.yaml")["analysis"]
    (s,) = a["scenarios"]
    click = s["paths"][0]
    # The funnel: share still on the path after each step; 0.9, then x0.4, then x0.5.
    assert click["survival"] == pytest.approx([0.9, 0.36, 0.18])
    assert (click["estimates"], click["reasons"]) == (3, 3)
    # Ask wins today at 60%, so 45% proposed is "not on its own", but it lifts clicking from 18% to 45%.
    assert s["best_click"] == "s1-1" and s["click_lift"] == pytest.approx(0.27)
    assert s["decision"]["verdict"] == "no"
    assert "lifts clicking from 18% to 45%" in s["decision"]["sentence"] and "1 new screen and 0 changes" in s["decision"]["sentence"]
    assert a["build"][0]["lift"] == 0  # a screen whose only scenario loses ground is worth nothing yet
    assert "Decision: Not on its own" in journeys_digest.render_scenario(journeys.load(Path(tmp_path), "docs/journeys/flow.yaml"), "s1")



OUTCOMES = """
map: flow
surfaces:
  home: {title: Home, files: [src/home.tsx]}
  list: {title: List}
  p_find: {title: Find anything, status: proposed}
transitions:
  - {from: home, to: list, label: Open list}
  - {from: home, to: p_find, label: Find, status: proposed}
scenarios:
  - id: s1
    title: Find a row
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 0.9, why: x}, {at: list, p: 0.8, why: x, outcome: blocked, cite: "src/home.tsx::Home"}]}
      - {name: Guess, kind: click, steps: [{at: home, p: 0.9, why: x, outcome: wrong-result, cite: [src/home.tsx::Hom, src/gone.ts::X, src/old.ts::earlierIds]}]}
      - {name: Proposed, kind: proposed, steps: [{at: home, p: 0.9, why: x, adds: Exists today}, {at: p_find, p: 0.5, why: x, adds: search}]}
  - id: s2
    title: Read a row
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 0.8, why: x, outcome: blocked}, {at: list, p: 0.9, why: x, outcome: stuck}]}
"""


def test_a_blocked_or_wrong_step_ends_the_path_and_cites_code(tmp_path: Path) -> None:
    root = _flow(tmp_path, OUTCOMES)
    # A name left in a comment after a rename is not code: the cite does not resolve.
    # The backtick in the regex literal is not a quote: the comment after it is still a comment.
    (root / "src/old.ts").write_text("const cut = (s: string) => s.search(/[(`]/);\n// was earlierIds, before the rename\nexport const priorIds = 'earlier';\nexport const note = `${priorIds} ids`;\n")
    m = journeys.load(root, "docs/journeys/flow.yaml")
    a = m["analysis"]
    s1, s2 = a["scenarios"]
    click, guess, proposed = s1["paths"]
    # Blocked and wrong-result paths get nobody there, whatever the estimates; a wrong result beats not possible.
    assert (click["odds"], click["outcome"], click["outcome_step"]) == (0.0, "blocked", 2)
    assert (guess["odds"], guess["outcome"]) == (0.0, "wrong-result")
    assert (s1["best_today"], s1["today_outcome"], s1["proposed_outcome"]) == ("s1-2", "wrong-result", "possible")
    assert s1["lift"] == pytest.approx(0.45) and s1["decision"]["verdict"] == "build"
    assert "wrong result today (Guess, step 1) → 45% proposed" in s1["decision"]["sentence"]
    assert a["headline"].startswith("Today, of 2 scenarios: 1 not possible, 1 gives a wrong result, 0 work at even odds")
    # The view reads each path's facts off the path itself.
    assert m["scenarios"][0]["paths"][0]["outcome"] == "blocked" and m["scenarios"][0]["paths"][0]["survival"] == [0.9, 0.0]
    step = m["scenarios"][0]["paths"][0]["steps"][1]
    assert step["cites"] == [{"cite": "src/home.tsx::Home", "file": "src/home.tsx", "symbol": "Home", "found": True, "line": 1, "kind": "declaration"}]
    codes = _codes(m)
    assert [p["fix"] for p in codes["cite-not-found"]] == [
        "did you mean src/home.tsx::Home?",
        "src/gone.ts is not a file in this repo; give the path from the repo root",
        "did you mean src/old.ts::priorIds?",
    ]
    assert [(p["scenario"], p["step"]) for p in codes["uncited-outcome"]] == [("s2", 1)]
    assert codes["bad-outcome"][0]["severity"] == "error" and "'stuck'" in codes["bad-outcome"][0]["message"]
    assert "not possible" in journeys_digest.render_map(m) and "wrong result" in journeys_digest.render_map(m)
    walk = journeys_digest.render_scenario(m, "s1")
    assert "not possible: step 2 (List)" in walk and "cite: src/home.tsx::Home (line 1)" in walk and "cite: src/gone.ts::X (not found)" in walk


TOLD = """
map: flow
surfaces:
  home: {title: Home}
  list: {title: List}
  p_find: {title: Find anything, status: proposed}
transitions:
  - {from: home, to: list, label: Open list}
  - {from: home, to: p_find, label: Find, status: proposed}
  - {from: p_find, to: list, label: Enter, status: proposed}
scenarios:
  - id: s1
    title: Find a row
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 0.9, why: x, hidden: hover}, {at: list, p: 0.2, why: x, hidden: shortcut, told: false}]}
      - name: Proposed
        kind: proposed
        steps:
          - {at: home, p: 0.9, why: x, adds: Exists today}
          - {at: p_find, p: 0.9, why: x, adds: "A finder, with a ⌘K hint", hidden: shortcut, told: "⌘K hint in the search box", uptake: {aware: 0.5, chooses: 0.6, source: estimate}}
          - {at: list, p: 0.8, why: x, adds: Exists today, uptake: {aware: 0.9, chooses: 0.5}}
  - id: s2
    title: Read a row
    paths:
      - {name: Measured, kind: proposed, steps: [{at: home, p: 0.5, why: x, adds: x, uptake: {aware: 0.4, chooses: 0.5, source: finder_opened events}}]}
      - {name: Guessed, kind: proposed, steps: [{at: home, p: 0.5, why: x, adds: x, uptake: {aware: 0.4, chooses: 0.5, source: estimated from support tickets}}]}
      - {name: Bad, kind: proposed, steps: [{at: home, p: 0.5, why: x, adds: x, told: "", uptake: {aware: 1.4, chooses: 0.5}}, {at: list, p: 0.5, why: x, adds: x, told: 3, uptake: 0.5}]}
      - {name: Mixed, kind: proposed, steps: [{at: home, p: 0.5, why: x, adds: x, uptake: {aware: 0.4, chooses: 0.5, source: finder_opened events}}, {at: list, p: 0.5, why: x, adds: x, uptake: {aware: 0.4, chooses: 0.5, source: guess}}]}
  - id: s3
    title: Odd tags
    paths:
      - {name: Keys, kind: click, steps: [{at: home, p: 0.5, why: x, hidden: Shortcut, told: true}, {at: list, p: 0.5, why: x, hidden: swipe, told: false}]}
"""


def test_hidden_moves_say_whether_the_person_was_told_and_new_features_show_uptake(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, TOLD), "docs/journeys/flow.yaml")
    codes = _codes(m)
    assert "unknown-field" not in codes
    # The hover leaves told out: its odds turn on it. told: false is an answer ("never shown"), not a gap.
    assert [(p["path"], p["step"], p["severity"]) for p in codes["hidden-without-told"]] == [("s1-1", 1, "warning")]
    assert [(p["step"], p["severity"]) for p in codes["bad-told"]] == [(1, "error"), (2, "error")]
    assert [(p["step"], p["severity"]) for p in codes["bad-uptake"]] == [(1, "error"), (2, "error")]
    # After launch: take = 0.5 x 0.6 x 0.9 x 0.5 = 0.135; land = take x the path's odds (0.9 x 0.9 x 0.8 = 0.648).
    s1, s2, _ = m["analysis"]["scenarios"]
    launch = s1["paths"][1]["launch"]
    assert launch["take"] == pytest.approx(0.135) and launch["land"] == pytest.approx(0.135 * 0.648, abs=1e-4)
    assert (launch["steps"], launch["measured"]) == (2, False)
    assert s1["paths"][0]["launch"] is None and m["scenarios"][0]["paths"][1]["launch"] == launch
    assert s2["paths"][0]["launch"]["measured"] is True and s2["paths"][0]["launch"]["sources"] == ["finder_opened events"]
    # A source that says it is an estimate in other words is still an estimate.
    assert s2["paths"][1]["launch"]["measured"] is False
    # A bad uptake is dropped, not drawn.
    assert s2["paths"][2]["launch"] is None
    # One guessed step makes the whole path an estimate.
    assert s2["paths"][3]["launch"]["measured"] is False
    # A kind is read in any case; a kind outside the five is flagged.
    assert [(p["path"], p["step"], p["severity"]) for p in codes["bad-hidden"]] == [("s3-1", 2, "warning")]
    assert [st["hidden"] for st in m["scenarios"][2]["paths"][0]["steps"]] == ["shortcut", "swipe"]
    assert "Hidden: shortcut · Told\n" in journeys_digest.render_scenario(m, "s3") + "\n"
    walk = journeys_digest.render_scenario(m, "s1")
    assert "Hidden: hover · Told: not said" in walk and "Hidden: shortcut · Never shown" in walk
    assert "Hidden: shortcut · Told: ⌘K hint in the search box" in walk and "uptake: 50% aware × 60% choose it (estimate)" in walk
    assert "after launch 14% take it, 9% take it and land (estimates)" in walk
    # The view prints the server's words, so show and the view cannot word them differently.
    proposed = m["scenarios"][0]["paths"][1]
    assert proposed["launch"]["text"] in walk and proposed["steps"][1]["told_text"] == "Told: ⌘K hint in the search box"
    assert m["scenarios"][1]["paths"][2]["steps"][0].get("told_text") is None  # a bad told on a step that is not hidden says nothing
    assert "(measured: finder_opened events)" in journeys_digest.render_scenario(m, "s2")
    # A map without the fields loads as before: no tags, no launch figures.
    plain = journeys.load(_flow(tmp_path / "plain"), "docs/journeys/flow.yaml")
    assert all(p["launch"] is None for s in plain["analysis"]["scenarios"] for p in s["paths"])
    assert not any({"hidden", "told", "uptake"} & set(st) for s in plain["scenarios"] for p in s["paths"] for st in p["steps"])



def test_a_label_must_be_a_string_in_the_files_of_its_screen(tmp_path: Path) -> None:
    text = FLOW.replace("home: {title: Home, group: pages, files: [src/home.tsx]}", "home: {title: Home, group: pages, files: [src/home.tsx], controls: [Open list, Open List, Mark all in, Save all, Keep, Limits & Exclusions, a description, \"Users (admin only)\"]}")
    text = text.replace("  - {from: home, to: list, label: Open list}", "  - {from: home, to: list, label: Open list}\n  - {from: home, to: convo, label: Ask now}\n  - {from: home, to: list, label: Double-click a row}\n  - {from: home, to: list, label: Menu › Open list}\n  - {from: list, to: home, label: Back}")
    root = _flow(tmp_path, text)
    (root / "src/home.tsx").write_text('export const Home = () => (\n  <nav>\n    <button>\n      Open list\n    </button>\n    <a title={"Users"}>All in</a>\n    <code>docs/*.yaml</code>\n    <button>Save all</button>\n    <h2>Limits & Exclusions</h2>\n    <p>It\'s here</p> {on ? \'Keep\' : \'Drop\'}\n    {/* was "Mark all in" */}\n  </nav>\n);\n// The button read "Ask now" before the rename\nconst AskNow = 1;\n')
    m = journeys.load(root, "docs/journeys/flow.yaml")
    flagged = [p["message"] for p in _codes(m)["label-not-found"]]
    # Case counts; a comment (even an old label quoted in one) or an identifier is not on screen; a description in
    # lower case, a gesture and a surface with no files are not checked; a menu path checks its last item; the note
    # in parentheses is dropped.
    assert flagged == [
        "move home → convo: label 'Ask now' is not a string in Home's files",
        "surface home: control 'Open List' is not a string in Home's files",
        "surface home: control 'Mark all in' is not a string in Home's files",
    ]
    assert "closest string in the files: 'All in'" in _codes(m)["label-not-found"][2]["fix"]


SIZED = """
title: Sized
surfaces:
  home: {title: Home}
  done: {title: Done}
  p_big: {title: Big screen, status: proposed, effort: {size: L, reason: a new index}}
  p_small: {title: Small screen, status: proposed, effort: s}
transitions:
  - {from: home, to: done, label: Go}
  - {from: home, to: p_big, label: Big}
  - {from: p_big, to: done, label: Done}
  - {from: home, to: p_small, label: Small}
  - {from: p_small, to: done, label: Done}
scenarios:
  - id: a
    title: Hard today
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 0.5, why: x}, {at: done, p: 0.4, why: x}]}
      - {name: Proposed, kind: proposed, steps: [{at: home, p: 1, why: x}, {at: p_big, p: 0.8, why: x, adds: big}, {at: done, p: 1, why: x}]}
  - id: b
    title: Fair today
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 1, why: x}, {at: done, p: 0.5, why: x}]}
      - {name: Proposed, kind: proposed, steps: [{at: home, p: 1, why: x}, {at: p_small, p: 0.8, why: x, adds: small}, {at: done, p: 1, why: x}]}
"""


def test_build_list_ranks_by_value_for_cost_once_every_screen_is_sized(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, SIZED), "docs/journeys/flow.yaml")
    a = m["analysis"]
    # Big lifts a by 60 points for 4 units (15 a unit); small lifts b by 30 for 1 unit (30 a unit), so small leads.
    assert a["build_rank"] == "value" and a["unsized"] == []
    assert [(b["surface"], round(b["lift"] * 100), b["value"]) for b in a["build"]] == [("p_small", 30, 30.0), ("p_big", 60, 15.0)]
    assert a["build"][1]["effort"] == {"size": "L", "units": 4, "reason": "a new index"}
    assert "1 new screen (L) and 0 changes" in a["scenarios"][0]["decision"]["sentence"]
    assert "S   30.0/unit" in journeys_digest.render_map(m) and "screen-without-effort" not in _codes(m)


def test_an_unsized_screen_keeps_the_list_ranked_by_points_and_says_so(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, SIZED.replace("effort: s}", "effort: huge}")), "docs/journeys/flow.yaml")
    a = m["analysis"]
    assert a["build_rank"] == "lift" and a["unsized"] == ["p_small"]
    assert [b["surface"] for b in a["build"]] == ["p_big", "p_small"]
    codes = _codes(m)
    assert codes["bad-effort"][0]["severity"] == "warning"
    assert codes["screen-without-effort"][0]["where"] == "p_small"
    assert "without an effort size (p_small)" in journeys_digest.render_map(m)


def test_steps_on_a_changed_surface_are_marked_stale(tmp_path: Path) -> None:
    root = _flow(tmp_path)
    journeys.stamp(root, "docs/journeys/flow.yaml")
    (root / "src/home.tsx").write_text("export const Home = () => 'changed';\n")
    (s,) = journeys.load(root, "docs/journeys/flow.yaml")["analysis"]["scenarios"]
    assert s["stale_steps"] == [{"path": "s1-1", "step": 1, "at": "home"}]


def test_route_yaml_pastes_as_a_path_that_loads(tmp_path: Path) -> None:
    import yaml

    m = journeys.load(_flow(tmp_path), "docs/journeys/flow.yaml")
    snippet = journeys_digest.render_route_yaml(m, "home", "list")
    (path,) = yaml.safe_load(snippet)
    assert path["kind"] == "click" and [st["at"] for st in path["steps"]] == ["home", "list"]
    # No made-up scores: the author adds each p from the guide, so the pasted path is unscored until then.
    assert all("p" not in st for st in path["steps"]) and "docs/journeys/README.md" in snippet and "0.95 obvious" not in snippet
    proposed = yaml.safe_load(journeys_digest.render_route_yaml(m, "p_find", "list", proposed=True))[0]
    assert proposed["kind"] == "proposed" and proposed["steps"][1]["adds"].startswith("TODO")
    (_flow(tmp_path, FLOW.replace("      - {name: Ask, kind: agent", "      - " + json.dumps(path) + "\n      - {name: Ask, kind: agent")))
    pasted = journeys.load(tmp_path, "docs/journeys/flow.yaml")["scenarios"][0]["paths"][1]
    assert pasted["odds"] is None and pasted["unscored_steps"] == [1, 2]
    with pytest.raises(KeyError):
        journeys_digest.render_route_yaml(m, "home", "p_find")


def test_show_prints_a_map_a_scenario_and_a_surface(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path), "docs/journeys/flow.yaml")
    text = journeys_digest.render_map(m)
    assert "s1 Find a row" in text and "60%" in text and "! proposal no better than today" in text
    assert "p_find" in text.split("PROPOSED SURFACES")[1]
    steps = journeys_digest.render_scenario(m, "s1")
    assert "hardest step 2 (40% get past it)" in steps and "still on the path 36%" in steps
    assert "NEEDS BUILT" in steps and "A search box" in steps
    assert "Moves in:" in journeys_digest.render_surface(m, "list") and "Open list" in journeys_digest.render_surface(m, "list")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *args], cwd=root, check=True, capture_output=True)


def test_drift_names_lost_labels_new_files_and_guards_the_stamp(tmp_path: Path) -> None:
    root = _flow(tmp_path)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    m = journeys.stamp(root, "docs/journeys/flow.yaml")
    assert m["freshness"]["commit"] and m["freshness"]["status"] == "fresh"
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "stamp")

    # Rename the button the map names, and add a new file beside the linked one, imported by it.
    (root / "src/home.tsx").write_text('import { Finder } from "./finder";\nexport const Home = () => <button>Show rows</button>;\n')
    (root / "src/finder.tsx").write_text("export const Finder = () => null;\n")
    m = journeys.load(root, "docs/journeys/flow.yaml", with_hunks=True)
    d = m["drift"]
    (f,) = d["files"]
    # The same hunk added "Show rows": the likely new name, offered in the fix (an import path is not a label).
    assert f["lost_labels"] == [{"surface": "home", "label": "Open list", "now": ["Show rows"]}]
    assert "Show rows" in f["strings_added"] and "Open list" in f["strings_removed"]
    assert d["new_files"] == [{"path": "src/finder.tsx", "surfaces": ["home"], "why": "imported by src/home.tsx"}]
    codes = _codes(m)
    assert "transition home → list" in codes["lost-label"][0]["fix"] and "added 'Show rows'" in codes["lost-label"][0]["fix"]
    assert codes["unlinked-new-file"][0]["fix"].startswith("add it to surfaces.home.files")
    assert "map words now gone: 'Open list' (home)" in journeys_drift.render(m, d)

    # Stamping now would hide the change: refused until the map changes or a reason is given, which is kept.
    with pytest.raises(journeys.StampRefused):
        journeys.stamp(root, "docs/journeys/flow.yaml")
    m = journeys.stamp(root, "docs/journeys/flow.yaml", reason="label checked: the map's move is still Open list")
    assert m["freshness"]["reason"].startswith("label checked")


def test_check_exits_1_on_errors_and_with_strict_on_warnings(tmp_path: Path, capsys) -> None:
    root = _flow(tmp_path)
    assert journeys.run_check(root, ["docs/journeys/flow.yaml"], "text") == 0  # warnings only
    assert journeys.run_check(root, ["docs/journeys/flow.yaml"], "text", strict=True) == 1
    out = capsys.readouterr().out
    assert "missing-move  List → Answer: 1 step (s1/s1-1 step 3)" in out and "hints (--verbose lists them)" in out
    (root / "docs/journeys/flow.yaml").write_text(FLOW.replace("{at: list, verbs: [Scan]", "{at: nowhere, verbs: [Scan]"))
    assert journeys.run_check(root, ["docs/journeys/flow.yaml"], "text") == 1


def test_check_reports_a_map_it_cannot_read_and_explains_an_unquoted_comma(tmp_path: Path, capsys) -> None:
    root = _flow(tmp_path, FLOW + "    wrong_turns:\n      - {at: list, turn: Scans the rows, then gives up}\n")
    m = journeys.load(root, "docs/journeys/flow.yaml")
    (p,) = [x for x in m["problems"] if x["code"] == "unknown-field" and "then gives up" in x["message"]]
    assert "unquoted comma" in p["fix"]
    (root / "docs/journeys/flow.yaml").write_text("map: x\nsurfaces: {a: {title: A: B}}\n")
    assert journeys.run_check(root, ["docs/journeys/flow.yaml"], "text") == 1
    out = capsys.readouterr().out
    assert "cannot be read" in out and "bad-yaml" in out and "fail: docs/journeys/flow.yaml has 1 error" in out


def test_check_names_a_repeated_key_and_a_wrong_groups_shape(tmp_path: Path, capsys) -> None:
    root = _repo(tmp_path)
    listed = MAP.replace("groups: {start: Start}", "groups: [{id: start, label: Start}]")
    repeated = listed.replace("transitions:", "  home: {title: Home again, group: start}\ntransitions:")
    (root / "docs/journeys/demo.yaml").write_text(repeated)
    first, second = (i for i, line in enumerate(repeated.splitlines(), 1) if line.startswith("  home:"))
    codes = _codes(journeys.load(root, "docs/journeys/demo.yaml"))
    (dup,) = codes["duplicate-key"]
    assert f"line {second}: key 'home' repeats line {first}" in dup["message"]
    (shape,) = codes["bad-groups"]
    assert "mapping" in shape["message"] and "not a list" in shape["message"]
    assert "unknown-group" not in codes
    assert journeys.run_check(root, ["docs/journeys/demo.yaml"], "text") == 1
    assert "duplicate-key" in capsys.readouterr().out


def test_show_and_check_print_the_view_url(tmp_path: Path, capsys) -> None:
    root = _flow(tmp_path)
    for cmd in ("show", "check"):
        try:
            run.main(["journeys", cmd, str(root), "--map", "docs/journeys/flow.yaml", "--port", "9000"])
        except SystemExit:  # check exits 1 or 0 by its verdict
            pass
        out = capsys.readouterr().out
        assert f"View: http://127.0.0.1:9000/?repo={root}&view=journeys&jmap=docs/journeys/flow.yaml" in out
        assert f"srcly {root} --port 9000" in out
    run.main(["journeys", "show", str(root), "--map", "docs/journeys/flow.yaml", "--scenario", "s1"])
    assert "View:" not in capsys.readouterr().out


def test_route_takes_the_fewest_moves_and_may_use_a_global_surface(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, FLOW.replace("ask: {title: Ask box, group: shell}", "ask: {title: Ask box, group: shell, global: true}")), "docs/journeys/flow.yaml")
    hops = journeys_digest.route(m, "home", "convo")
    assert [(h["from"], h["to"]) for h in hops] == [("home", "ask"), ("ask", "convo")]
    assert journeys_digest.route(m, "home", "p_find") is None
    assert "1 move" in journeys_digest.render_route(m, "home", "list")
    assert journeys_digest.route(m, "p_find", "list", proposed=True)[0]["label"] == "Enter"


# ---- Proposals: one file each beside the map ----------------------------------------------------------------

BASE = """
map: base
groups: {pages: Pages}
surfaces:
  home: {title: Home, group: pages}
  list: {title: List, group: pages}
  done: {title: Done, group: pages}
transitions:
  - {from: home, to: list, label: Open list}
  - {from: list, to: done, label: Pick a row}
gaps:
  - {title: Search by name}
  - {title: Save a set}
scenarios:
  - id: s1
    title: Find a row
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 0.9, why: x}, {at: list, p: 0.4, why: x}, {at: done, p: 0.9, why: x}]}
  - id: s2
    title: Keep a set
    paths:
      - {name: Click, kind: click, steps: [{at: home, p: 0.9, why: x}, {at: list, p: 0.2, why: x}]}
"""

SEARCH = """
proposal: Search
summary: One box finds a row by name.
closes: [Search by name]
surfaces:
  p_find: {title: Find anything, group: pages, effort: M}
transitions:
  - {from: home, to: p_find, label: Cmd-K}
  - {from: p_find, to: done, label: Enter}
paths:
  s1:
    - name: Search
      steps: [{at: home, p: 1, why: x, adds: Exists today}, {at: p_find, p: 0.9, why: x, adds: the box}, {at: done, p: 0.9, why: x, adds: Exists today}]
"""

SETS = """
proposal: Sets
summary: Save the rows you found.
closes: [Save a set, Not a gap]
uses: [search]
surfaces:
  p_set: {title: Saved set, group: pages, effort: S}
transitions:
  - {from: p_find, to: p_set, label: Save}
paths:
  s2:
    name: Save from search
    steps: [{at: home, p: 1, why: x, adds: Exists today}, {at: p_find, p: 0.9, why: x, adds: Exists today}, {at: p_set, p: 0.8, why: x, adds: the set}]
  s9:
    steps: [{at: home, p: 1}]
"""


def _proposals(tmp_path: Path, base: str = BASE) -> Path:
    (tmp_path / "docs/journeys/base").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs/journeys/base.yaml").write_text(base)
    (tmp_path / "docs/journeys/base/search.yaml").write_text(SEARCH)
    (tmp_path / "docs/journeys/base/sets.yaml").write_text(SETS)
    return tmp_path


def test_proposal_files_load_beside_the_map_and_each_selection_is_analysed_on_its_own(tmp_path: Path) -> None:
    root = _proposals(tmp_path)
    # The proposal files are not maps of their own.
    assert journeys.find_maps(root) == ["docs/journeys/base.yaml"]
    today = journeys.load(root, "docs/journeys/base.yaml", proposal="today")
    assert today["proposal"] == "today" and {s["id"] for s in today["surfaces"]} == {"home", "list", "done"}
    assert all(s["lift"] is None for s in today["analysis"]["scenarios"])

    search = journeys.load(root, "docs/journeys/base.yaml", proposal="search")
    (p_find,) = [s for s in search["surfaces"] if s["status"] == "proposed"]
    assert p_find["id"] == "p_find" and p_find["proposal"] == "search" and p_find["effort"]["size"] == "M"
    s1, s2 = search["analysis"]["scenarios"]
    assert s1["best_proposed"] == "search-s1-1" and s1["lift"] == pytest.approx(0.81 - 0.324)
    assert s2["best_proposed"] is None  # search has no path for s2

    # `uses` brings the other proposal's screens and moves, not its paths.
    sets = journeys.load(root, "docs/journeys/base.yaml", proposal="sets")
    assert {s["id"] for s in sets["surfaces"] if s["status"] == "proposed"} == {"p_find", "p_set"}
    assert [p["id"] for p in sets["scenarios"][0]["paths"]] == ["s1-1"]
    assert sets["analysis"]["scenarios"][1]["best_proposed"] == "sets-s2-1"

    # All is every proposal: each scenario walks the best proposal's paths. The default selection.
    every = journeys.load(root, "docs/journeys/base.yaml")
    assert every["proposal"] == "all"
    assert [s["best_proposed"] for s in every["analysis"]["scenarios"]] == ["search-s1-1", "sets-s2-1"]


def test_proposals_page_rows_compare_lift_cost_and_value(tmp_path: Path) -> None:
    m = journeys.load(_proposals(tmp_path), "docs/journeys/base.yaml")
    rows = {r["id"]: r for r in m["proposals"]}
    assert list(rows) == ["search", "sets", "all"]  # a used proposal comes first
    search, sets, every = rows["search"], rows["sets"], rows["all"]
    assert search["closes"] == ["Search by name"] and search["lifted"] == 1 and search["units"] == 2
    assert search["value"] == pytest.approx(round((0.81 - 0.324) * 100 / 2, 1))
    # Sets stands on search's screen, so its cost counts both screens; its own screens are only its own.
    assert [s["id"] for s in sets["surfaces"]] == ["p_set"] and sets["units"] == 3 and sets["uses_titles"] == ["Search"]
    assert every["lifted"] == 2 and every["points"] == pytest.approx(search["points"] + sets["points"])


def test_a_proposal_costs_what_it_uses_and_the_build_order_puts_it_first(tmp_path: Path) -> None:
    root = _proposals(tmp_path)
    # Sets' path no longer walks through search's screen, but it still uses search: search must be built first.
    (root / "docs/journeys/base/sets.yaml").write_text(
        SETS.replace("  - {from: p_find, to: p_set, label: Save}", "  - {from: home, to: p_set, label: Save}").replace("{at: p_find, p: 0.9, why: x, adds: Exists today}, ", "")
    )
    m = journeys.load(root, "docs/journeys/base.yaml", proposal="all")
    sets = next(r for r in m["proposals"] if r["id"] == "sets")
    assert sets["units"] == 3 and [(b["surface"], b["own"], b["stood"]) for b in sets["build"]] == [("p_set", True, True), ("p_find", False, False)]
    assert sets["value"] == pytest.approx(round(sets["points"] / 3, 1))
    # The scenario's decision counts the same screens as the row: its own, and the one it uses.
    keep = next(s for s in journeys.load(root, "docs/journeys/base.yaml", proposal="sets")["analysis"]["scenarios"] if s["id"] == "s2")
    assert "for 1 new screen (S) and 0 changes, plus 1 screen from what it uses (M)" in keep["decision"]["sentence"]
    order = [(b["proposal"], b["units"], b["total_units"], b["uses"]) for b in m["build_order"]]
    assert order == [("search", 2, 2, []), ("sets", 1, 3, ["search"])]
    assert "1. search" in journeys_digest.render_map(m) and "after search" in journeys_digest.render_map(m)


def test_check_lints_each_proposal_on_its_own(tmp_path: Path) -> None:
    root = _proposals(tmp_path)
    (root / "docs/journeys/base/broken.yaml").write_text(
        "proposal: Broken\nuses: [nope]\nsurfces: {}\nsurfaces:\n  home: {title: Again}\npaths:\n  s1:\n    - steps: [{at: home, p: 1}, {at: done, p: 1}]\n"
    )
    m = journeys.load(root, "docs/journeys/base.yaml", proposal="today")
    codes = _codes(m)
    assert {p["proposal"] for p in codes["unknown-proposal"]} == {"broken"}
    assert "'surfces' is not a proposal field" in codes["unknown-field"][0]["message"]
    assert codes["duplicate-surface"][0]["severity"] == "error"
    assert [p["proposal"] for p in codes["unknown-scenario"]] == ["sets"]  # s9
    assert [p["message"] for p in codes["gap-name"] if p.get("proposal") == "sets"][0].endswith("'Not a gap', which the map's gaps do not list")
    # A gap name that matches no gap is a broken reference (an unquoted comma splits one title in two): a warning,
    # so `check` prints it without --verbose.
    assert {p["severity"] for p in codes["gap-name"]} == {"warning"}
    # A broken proposal's missing move is its own, never the base map's or another proposal's.
    (mm,) = codes["missing-move"]
    assert mm["proposal"] == "broken" and mm["path"] == "broken-s1-1"


def test_inline_proposed_items_load_as_one_proposal_with_a_hint_to_move_them(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path), "docs/journeys/flow.yaml")
    assert [r["id"] for r in m["proposals"]] == ["in-map", "all"] and m["proposals"][0]["title"] == "In the map"
    (hint,) = _codes(m)["inline-proposal"]
    assert hint["severity"] == "hint" and "docs/journeys/flow/<name>.yaml" in hint["fix"]
    today = journeys.load(tmp_path, "docs/journeys/flow.yaml", proposal="today")
    assert "p_find" not in {s["id"] for s in today["surfaces"]} and all(p["kind"] != "proposed" for p in today["scenarios"][0]["paths"])
    assert journeys.load(tmp_path, "docs/journeys/flow.yaml", proposal="in-map")["analysis"]["scenarios"][0]["best_proposed"] == "s1-3"


def test_the_map_list_does_not_measure_the_code_that_proposals_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import journeys_proposals

    root = _proposals(tmp_path)
    measured = []
    real = journeys_proposals.measure
    monkeypatch.setattr(journeys_proposals, "measure", lambda *a: measured.append(1) or real(*a))
    assert journeys.list_maps(root) and not measured
    journeys.load(root, "docs/journeys/base.yaml")
    assert measured, "the open map is measured, not served from the list's load"


def test_a_proposal_file_change_moves_the_version(tmp_path: Path) -> None:
    root = _proposals(tmp_path)
    before = journeys.version(root, "docs/journeys/base.yaml")
    import os
    import time

    p = root / "docs/journeys/base/search.yaml"
    p.write_text(SEARCH.replace("0.9, why: x, adds: the box", "0.8, why: x, adds: the box"))
    os.utime(p, (time.time() + 5, time.time() + 5))
    assert journeys.version(root, "docs/journeys/base.yaml") != before


# ---- Unscored steps, via labels and cycles of uses ----------------------------------------------------------

LIBRARY = """
map: library
surfaces:
  catalog: {title: Catalog}
  book: {title: Book}
  loans: {title: Loans}
transitions:
  - {id: open, from: catalog, to: book, label: Open book}
  - {id: quick, from: catalog, to: book, label: Quick view}
  - {id: renew, from: book, to: loans, label: Renew}
scenarios:
  - id: s1
    title: Borrow
    paths:
      - {name: Unscored, kind: click, steps: [{at: catalog, p: 0.9}, {at: book, via: Quick view}, {at: loans, p: 0.5}]}
      - {name: Scored, kind: click, steps: [{at: catalog, p: 0.5}, {at: book, p: 0.5}]}
"""


def test_a_step_without_an_estimate_leaves_its_funnel_unknown_and_its_path_unscored(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, LIBRARY), "docs/journeys/flow.yaml")
    (s,) = m["analysis"]["scenarios"]
    unscored, scored = s["paths"]
    assert unscored["odds"] is None and unscored["survival"] == [0.9, None, None] and unscored["unscored_steps"] == [2]
    # The comparison picks the best scored path and names the unscored one beside it.
    assert s["best_today"] == scored["id"] and s["best_by_kind"] == {"click": scored["id"]} and s["unscored"] == [unscored["id"]]
    text = journeys_digest.render_scenario(m, "s1")
    assert "3 steps, unscored: step 2 needs an estimate (p)" in text
    assert "? unscored: Unscored, step 2 needs an estimate (p)" in journeys_digest.render_map(m)
    # With the estimate the path is scored: 0.9 × 0.8 × 0.5.
    scored_now = journeys.load(_flow(tmp_path, LIBRARY.replace("{at: book, via: Quick view}", "{at: book, via: Quick view, p: 0.8}")), "docs/journeys/flow.yaml")
    assert scored_now["analysis"]["scenarios"][0]["paths"][0]["odds"] == pytest.approx(0.36)
    # A blocked step after a missing estimate still ends the path: not possible, and nobody gets past it.
    blocked = journeys.load(
        _flow(tmp_path, LIBRARY.replace("{at: loans, p: 0.5}", "{at: loans, p: 0.5, outcome: blocked, cite: src/home.tsx::Home}")), "docs/journeys/flow.yaml"
    )
    b = blocked["analysis"]["scenarios"][0]["paths"][0]
    assert (b["odds"], b["outcome"], b["survival"], b["unscored_steps"]) == (0.0, "blocked", [0.9, None, 0.0], [])

    # #868: an observer's checkpoint is shown but not scored. With p it does not lower the odds; without p it leaves
    # the path scored. A step the person does (no check) still counts.
    scored_path = "{name: Scored, kind: click, steps: [{at: catalog, p: 0.5}, {at: book, p: 0.5}]}"
    for step, odds in (("{at: loans, p: 0.8, check: true}", 0.25), ("{at: loans, check: true}", 0.25), ("{at: loans, p: 0.8}", 0.2)):
        m2 = journeys.load(_flow(tmp_path, LIBRARY.replace(scored_path, scored_path.replace("]}", f", {step}]}}"))), "docs/journeys/flow.yaml")
        sp = m2["analysis"]["scenarios"][0]["paths"][1]
        assert sp["odds"] == pytest.approx(odds) and sp["unscored_steps"] == [] and "check" not in _codes(m2), step
    assert sp["survival"] == [0.5, 0.25, 0.2]
    checked = journeys.load(_flow(tmp_path, LIBRARY.replace("{at: book, via: Quick view}", "{at: book, via: Quick view, check: true}")), "docs/journeys/flow.yaml")
    c = checked["analysis"]["scenarios"][0]["paths"][0]
    assert c["odds"] == pytest.approx(0.45) and c["survival"] == [0.9, 0.9, 0.45] and c["estimates"] == 2
    walk = journeys_digest.render_scenario(checked, "s1")
    assert "[check]" in walk and "check: an observer confirms the result here; not scored, still on the path 90%" in walk


def test_a_via_label_picks_its_move_or_is_named(tmp_path: Path) -> None:
    m = journeys.load(_flow(tmp_path, LIBRARY), "docs/journeys/flow.yaml")
    step = m["scenarios"][0]["paths"][0]["steps"][1]
    assert step["move"] == "quick" and "unknown-via" not in _codes(m)
    # Open book is the other move with the same ends; the scored path walks catalog → book with no label, so both count.
    assert m["analysis"]["unused_moves"] == []
    alone = journeys.load(_flow(tmp_path, LIBRARY.replace("      - {name: Scored, kind: click, steps: [{at: catalog, p: 0.5}, {at: book, p: 0.5}]}\n", "")), "docs/journeys/flow.yaml")
    assert alone["analysis"]["unused_moves"] == ["open"]

    typo = journeys.load(_flow(tmp_path, LIBRARY.replace("via: Quick view", "via: Quick viev")), "docs/journeys/flow.yaml")
    (u,) = _codes(typo)["unknown-via"]
    assert (u["scenario"], u["path"], u["step"]) == ("s1", "s1-1", 2)
    assert "'Open book', 'Quick view'" in u["message"] and typo["scenarios"][0]["paths"][0]["steps"][1]["move"] is None
    assert journeys.run_check(tmp_path, ["docs/journeys/flow.yaml"], "json", strict=True) == 1
    # A single move with those ends needs no label, and a via surface still starts the move.
    assert "move" not in typo["scenarios"][0]["paths"][1]["steps"][1]


def test_shared_work_is_sized_once_however_many_uses_reach_it(tmp_path: Path) -> None:
    # #867: a proposal with no new screen sizes its work directly; two branches of uses count it once.
    root = _proposals(tmp_path)
    folder = root / "docs/journeys/base"
    (folder / "retry.yaml").write_text("proposal: Retry\nwork:\n  - {id: retry-worker, title: Renewal retry worker, effort: M}\n")
    (folder / "email.yaml").write_text("proposal: Email\nuses: [retry]\n")
    (folder / "sms.yaml").write_text("proposal: SMS\nuses: [retry]\n")
    (folder / "notify.yaml").write_text("proposal: Notify\nuses: [email, sms]\nwork: [{id: templates, title: Message templates}]\n")
    m = journeys.load(root, "docs/journeys/base.yaml")
    rows = {r["id"]: r for r in m["proposals"]}
    assert (rows["retry"]["units"], rows["retry"]["unsized"]) == (2, [])
    assert [w["id"] for w in rows["email"]["work"]] == ["retry-worker"] and rows["email"]["units"] == 2
    # Notify reaches the worker through Email and through SMS: 2 units, not 4. Its own item has no size, so no value.
    n = rows["notify"]
    assert n["units"] == 2 and n["unsized"] == ["templates"] and n["value"] is None
    order = {b["proposal"]: b for b in m["build_order"]}
    assert order["retry"]["units"] == 2 and order["notify"]["unsized"] == ["templates"]
    text = journeys_digest.render_map(m)
    assert "work: Renewal retry worker (M)" in text and "Renewal retry worker (M, from retry)" in text
    # The same item in two proposals where neither uses the other would be paid twice: an error.
    (folder / "sms.yaml").write_text("proposal: SMS\nwork: [{id: retry-worker, effort: M}]\n")
    assert "shared-work" in _codes(journeys.load(root, "docs/journeys/base.yaml"))


def test_a_cycle_of_uses_fails_check_and_build_order_names_who_waits_on_it(tmp_path: Path) -> None:
    root = _proposals(tmp_path)
    folder = root / "docs/journeys/base"
    (folder / "renew.yaml").write_text("proposal: Renew\nuses: [extend]\n")
    (folder / "extend.yaml").write_text("proposal: Extend\nuses: [renew]\n")
    (folder / "remind.yaml").write_text("proposal: Remind\nuses: [renew]\n")
    m = journeys.load(root, "docs/journeys/base.yaml")
    (cyc,) = _codes(m)["uses-cycle"]
    assert cyc["severity"] == "error" and "extend → renew → extend" in cyc["message"]
    order = {b["proposal"]: b for b in m["build_order"]}
    assert [b["proposal"] for b in m["build_order"]] == ["search", "sets", "extend", "renew", "remind"]
    assert (order["renew"]["cycle"], order["extend"]["cycle"], order["remind"]["cycle"]) == (True, True, False)
    assert order["remind"]["blocked_by"] == ["extend", "renew"] and order["sets"]["blocked_by"] == []
    assert journeys.run_check(root, ["docs/journeys/base.yaml"], "json") == 1

    # A proposal that uses itself is a cycle of one.
    (folder / "extend.yaml").write_text("proposal: Extend\n")
    (folder / "remind.yaml").write_text("proposal: Remind\nuses: [remind]\n")
    (folder / "renew.yaml").write_text("proposal: Renew\nuses: [search]\n")
    m = journeys.load(root, "docs/journeys/base.yaml")
    (cyc,) = _codes(m)["uses-cycle"]
    assert cyc["proposal"] == "remind" and "remind → remind" in cyc["message"] and "unknown-proposal" not in _codes(m)
    # Search, used by sets and by renew, is built once, before both.
    order = [b["proposal"] for b in m["build_order"]]
    assert order.count("search") == 1 and order.index("search") < min(order.index("sets"), order.index("renew"))

    # Two cycles that share a proposal are one group: every member is in the cycle, none merely waits on it.
    (folder / "extend.yaml").write_text("proposal: Extend\nuses: [renew, remind]\n")
    (folder / "renew.yaml").write_text("proposal: Renew\nuses: [extend]\n")
    (folder / "remind.yaml").write_text("proposal: Remind\nuses: [extend]\n")
    m = journeys.load(root, "docs/journeys/base.yaml")
    (cyc,) = _codes(m)["uses-cycle"]
    assert {b["proposal"] for b in m["build_order"] if b["cycle"]} == {"extend", "renew", "remind"} and "(with " in cyc["message"]


def test_an_expectation_shows_its_recorded_test_result_and_goes_stale_on_a_new_commit(tmp_path: Path) -> None:
    # #869: the map names a test, `record` writes its result with the commit, and the result goes stale when the
    # commit or the test changes. `check` stays static and the odds never move.
    root = _repo(tmp_path)
    rel = "docs/journeys/demo.yaml"
    (root / "tests").mkdir()
    (root / "tests/theme.test.ts").write_text("test('keeps the theme', () => {});\nexport function keepsTheme() {}\n")
    (root / "tests/fixtures").mkdir()
    (root / "tests/fixtures/settings.json").write_text("{}")
    text = MAP.replace("  - id: s1\n    title: Find a row\n", "  - id: s1\n    title: Find a row\n    expect:\n      - {value: Theme kept, test: tests/theme.test.ts::keepsTheme, fixture: tests/fixtures/settings.json}\n      - {value: Broken, test: tests/theme.test.ts::nope, fixture: tests/none.json}\n")
    (root / rel).write_text(text)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "one")

    m = journeys.load(root, rel)
    first, broken = m["scenarios"][0]["expect"]
    assert first["evidence"] == {"state": "none"} and first["test_found"]
    assert {"test-not-found", "fixture-not-found"} <= set(_codes(m))
    odds = [p["odds"] for p in m["analysis"]["scenarios"][0]["paths"]]
    with pytest.raises(journeys.MapError):
        journeys.record(root, rel, "s1", 2, "pass")  # its test does not resolve

    e = journeys.record(root, rel, "s1", 1, "pass")
    assert e["evidence"]["state"] == "pass" and len(e["evidence"]["commit"]) == 40
    assert "test tests/theme.test.ts::keepsTheme · fixture tests/fixtures/settings.json · passes at" in journeys_digest.render_scenario(journeys.load(root, rel), "s1")
    assert journeys.record(root, rel, "s1", 1, "fail")["evidence"]["state"] == "fail"

    # A new commit, or an edit to the test file, makes the last result stale.
    _git(root, "commit", "-q", "--allow-empty", "-m", "two")
    ev = journeys.load(root, rel)["scenarios"][0]["expect"][0]["evidence"]
    assert ev["state"] == "stale" and ev["result"] == "fail" and ev["why"] == "recorded at another commit"
    journeys.record(root, rel, "s1", 1, "pass")
    (root / "tests/theme.test.ts").write_text("test('keeps the theme', () => { expect(1) });\nexport function keepsTheme() {}\n")
    m = journeys.load(root, rel)
    assert m["scenarios"][0]["expect"][0]["evidence"]["why"] == "the test file changed since"
    assert [p["odds"] for p in m["analysis"]["scenarios"][0]["paths"]] == odds
    _git(root, "commit", "-qam", "edit the test")
    journeys.record(root, rel, "s1", 1, "pass")
    (root / "tests/fixtures/settings.json").write_text('{"theme": "dark"}')
    assert journeys.load(root, rel)["scenarios"][0]["expect"][0]["evidence"]["why"] == "the fixture changed since"
    # A result recorded over uncommitted code is not the commit's result, even once the edit is undone.
    _git(root, "commit", "-qam", "three")
    (root / "src/home.ts").write_text("export const home = 2;\n")
    assert journeys.record(root, rel, "s1", 1, "pass")["evidence"]["why"] == "recorded with uncommitted changes (src/home.ts)"
    _git(root, "checkout", "-q", "src/home.ts")
    assert journeys.load(root, rel)["scenarios"][0]["expect"][0]["evidence"]["state"] == "stale"


PAGES = """
map: pages
groups: {app: App}
surfaces:
  start: {title: Start, group: app}
  page: {title: My page, group: app, status: proposed, effort: S}
  part_a: {title: Part A, part_of: page, status: proposed, effort: M, controls: [One, Two, Three, Four]}
  part_b: {title: Part B, part_of: page, status: proposed, effort: S}
transitions:
  - {from: start, to: page, label: Open the page}
scenarios:
  - id: s1
    title: Use both parts
    paths:
      - {name: Today, kind: click, steps: [{at: start, verbs: [Read], p: 0.2}]}
      - name: Proposed
        kind: proposed
        steps:
          - {at: start, verbs: [Read], p: 1, adds: exists today}
          - {at: part_a, via: [page], verbs: [Click], do: Open the page, p: 0.9, adds: part a}
          - {at: part_b, verbs: [Read], p: 0.9, adds: part b}
"""


def test_a_page_frames_its_parts_moves_inside_it_are_free_and_the_build_list_rolls_up(tmp_path: Path) -> None:
    (tmp_path / "docs/journeys").mkdir(parents=True)
    path = tmp_path / "docs/journeys/pages.yaml"
    path.write_text(PAGES)
    m = journeys.load(tmp_path, "docs/journeys/pages.yaml", proposal="all")
    # A part takes its page's group; a move from the page into a part, or between parts, needs no transition.
    part_a = next(s for s in m["surfaces"] if s["id"] == "part_a")
    assert (part_a["part_of"], part_a["group"]) == ("page", "app")
    assert {"missing-move", "unknown-field", "unknown-page"}.isdisjoint(_codes(m))
    # The page is needed by the scenario that stands only on its parts, and heads their roll-up with the total.
    a = m["analysis"]
    assert {b["surface"]: b["page"] for b in a["build"]} == {"page": None, "part_a": "page", "part_b": "page"}
    (page,) = a["pages"]
    assert (page["surface"], page["rows"][0], sorted(page["rows"]), page["units"]) == ("page", "page", ["page", "part_a", "part_b"], 4)
    assert "3 new screens (S + M + S)" in a["scenarios"][0]["decision"]["sentence"]
    text = journeys_digest.render_map(m)
    assert "page of 3 screens: 4 units" in text and "(the page itself)" in text
    assert [t["to"] for t in journeys_digest.route(m, "start", "part_b", proposed=True)] == ["page", "part_b"]

    # A part_of that names no surface, and a loop of part_of, are errors; the bad part_of is dropped.
    path.write_text(PAGES.replace("part_of: page, status: proposed, effort: S", "part_of: pgae, status: proposed, effort: S").replace("page: {title: My page,", "page: {title: My page, part_of: part_a,"))
    m = journeys.load(tmp_path, "docs/journeys/pages.yaml", proposal="all")
    bad = {p["code"]: p for p in m["problems"] if p["severity"] == "error"}
    assert set(bad) == {"unknown-page", "page-cycle"} and "did you mean 'page'?" in bad["unknown-page"]["fix"]
    assert all(s["part_of"] is None for s in m["surfaces"] if s["id"] in ("page", "part_a", "part_b"))


VIEWPORT = """
map: files
title: File browser
surfaces:
  tree: {title: Tree, files: [src/tree.ts]}
  grid: {title: Grid, files: [src/tree.ts]}
  chart: {title: Chart, files: [src/tree.ts]}
  details: {title: Details, files: [src/tree.ts]}
  tabs: {title: Tabs, global: true, files: [src/tree.ts]}
  menu: {title: Menu, files: [src/tree.ts]}
transitions: []
viewport:
  panes:
    side: {title: Sidebar, at: left}
    main: {title: Main view, at: main}
    info: {title: Inspector, at: right}
    over: {title: Overlay, at: over}
  states:
    grid: {title: Grid, shows: {side: tree, main: grid, info: details}, pick: null}
    picked: {title: Picked, from: grid, pick: a folder, about: {side: a folder, main: a folder, info: a folder}}
    menu: {title: Menu open, from: picked, shows: {over: menu}}
    second: {title: Second picked, from: picked, pick: another folder, about: {side: another folder, main: null, info: a folder}}
    chart: {title: Chart, from: grid, shows: {main: chart}}
    chart_picked: {title: Picked in chart, from: chart, pick: a folder}
  actions:
    - {in: tree, when: [grid, picked], object: a folder, do: click, does: Picks it, to: picked, back: Esc}
    - {in: tree, when: [chart], object: A folder, do: click, does: Goes into it, back: none}
    - {in: grid, object: a folder, do: click, does: Picks it, to: picked, back: Esc}
    - {in: grid, object: a folder, do: right-click, does: Opens its menu, to: menu, back: Esc, hint: false}
    - {in: tree, object: a folder, do: right-click, does: nothing}
    - {in: tabs, object: Chart, do: click, does: Shows the chart, to: chart, back: Back, cite: "src/tree.ts::openChart"}
    - {do: key Cmd-K, does: Opens the palette, uses_pick: false, hint: the search box, results: [a command, a file], tells: false}
    - {in: chart, object: a folder, do: drag, does: Moves it}
"""


def _viewport(tmp_path: Path, text: str = VIEWPORT) -> dict:
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src/tree.ts").write_text("export function openChart() {}\n")
    (tmp_path / "docs/journeys").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs/journeys/files.yaml").write_text(text)
    return journeys.load(tmp_path, "docs/journeys/files.yaml")


def test_viewport_findings_come_only_from_stated_facts(tmp_path: Path) -> None:
    m = _viewport(tmp_path)
    v = m["viewport"]
    assert [p for p in m["problems"] if p["severity"] != "hint"] == []

    found = {}
    for f in v["findings"]:
        found.setdefault(f["rule"], []).append(f)
    # The menu state only opens over its parent, so it repeats none of the parent's findings.
    assert [(rule, sorted(s for f in fs for s in f["states"])) for rule, fs in found.items()] == [
        ("pick-not-marked", ["second"]),
        ("panes-disagree", ["second"]),
        ("pick-lost", ["picked", "second"]),
        ("two-results", ["chart", "grid", "picked"]),
        ("unclear-result", ["chart", "chart_picked", "grid", "picked", "second"]),
        ("no-way-back", ["chart"]),
        ("one-pane-only", ["grid", "picked", "second"]),
        ("unhinted", ["grid", "picked", "second"]),
        ("pick-ignored", ["chart_picked", "picked", "second"]),
    ]
    # What the map leaves out is a question for the author, never a finding.
    assert len(v["unsaid"]) == 2
    assert "what Chart marks when a folder is picked" in v["unsaid"][0]
    assert "drag on a folder in Chart: where the screen says it exists" in v["unsaid"][1]
    # Two ways to pick a folder are a choice: listed with facts, and no finding is about there being two.
    pick = next(r for r in v["routes"] if r["does"] == "Picks it")
    assert [(w["in"], w["one_meaning"]) for w in pick["ways"]] == [("tree", False), ("grid", True)]
    # A map that never says whether something is picked in the chart gets a question, not a lost pick.
    silent = _viewport(tmp_path, VIEWPORT.replace(", pick: null}", "}"))["viewport"]
    assert "pick-lost" not in {f["rule"] for f in silent["findings"]}
    assert any(t.startswith("Chart: what is picked after click on Chart in Tabs") for t in silent["unsaid"])
    # Each pane's mark, as the drawing shows it.
    assert next(s for s in v["states"] if s["id"] == "second")["marks"] == {"side": "pick", "main": "nothing", "info": "other"}
    # Two results are told apart by view, the words a person would use.
    assert found["two-results"][0]["text"].endswith("Picks it in Grid; Goes into it in Chart")
    # A state that only opens something over another repeats none of its findings, and a gap is asked for once.
    more = VIEWPORT.replace("    chart: {title: Chart, from", "    over: {title: Menu on second, from: second, shows: {over: menu}}\n    chart: {title: Chart, from").replace(", tells: false}", "}")
    more = _viewport(tmp_path, more + "    - {in: grid, object: a file, do: right-click, does: Shows the chart, to: chart, hint: a line}\n    - {in: tree, object: a file, do: click, does: Picks it}\n")["viewport"]
    assert not any("over" in f["states"] for f in more["findings"] if f["rule"] in ("pick-not-marked", "panes-disagree"))
    asks = "\n".join(more["unsaid"])
    for ask in ("which of its 2 results", "what takes the person back from Chart", "right-click on a file in Tree: what it does there"):
        assert asks.count(ask) == 1, ask
    m = _viewport(tmp_path)
    # A cited file is stamped with the rest, and findings leave the check green.
    assert m["freshness"]["counts"] == {"unstamped": 1}
    assert journeys.run_check(tmp_path, ["docs/journeys/files.yaml"], "text", strict=True) == 0


def test_viewport_meant_closes_a_finding_and_bad_values_are_named(tmp_path: Path) -> None:
    text = VIEWPORT.replace("does: Goes into it, back: none}", 'does: Goes into it, back: none, meant: {no-way-back: "The chart is a one-way tour."}}')
    v = _viewport(tmp_path, text)["viewport"]
    assert [f["rule"] for f in v["findings"] if f["meant"]] == ["no-way-back"]

    # A reason closes only the occurrence it is written on: the grid's menu is intended, the chart's is still open.
    text = VIEWPORT.replace("to: menu, back: Esc, hint: false}", "to: menu, back: Esc, hint: false, meant: {one-pane-only: The grid is the editor}}").replace(
        "    - {in: chart, object: a folder, do: drag", "    - {in: chart, object: a folder, do: right-click, does: Opens its menu, to: menu}\n    - {in: chart, object: a folder, do: drag"
    )
    alone = [f for f in _viewport(tmp_path, text)["viewport"]["findings"] if f["rule"] == "one-pane-only"]
    assert sorted((bool(f["meant"]), "in Chart, nothing in Tree" in f["text"]) for f in alone) == [(False, True), (True, False)]
    # Two reasons for two occurrences are both kept.
    both = text.replace("does: Opens its menu, to: menu}", "does: Opens its menu, to: menu, meant: {one-pane-only: The chart is a tour}}")
    alone = [f["meant"] for f in _viewport(tmp_path, both)["viewport"]["findings"] if f["rule"] == "one-pane-only"]
    assert sorted(alone) == ["The chart is a tour", "The grid is the editor"]

    broken = (
        VIEWPORT.replace("main: chart}", "main: chrt}")
        .replace("from: picked, shows", "from: menu, shows")
        .replace("in: chart, object: a folder, do: drag", "in: grid, object: a folder, do: shake")
        .replace("object: Chart, do", "on: Chart, do")
        .replace("to: menu", "to: menus")
    )
    messages = " | ".join(p["message"] for p in _viewport(tmp_path, broken)["problems"])
    for part in ("'chrt' is not on the map", "from menu forms a loop", "do 'shake' does not start with a gesture", "YAML reads an unquoted on:", "'menus' is not on the map"):
        assert part in messages
    # Where a move lands is a share of the window, named when its shape or the window size is wrong.
    sized = VIEWPORT.replace("viewport:\n  panes:", "viewport:\n  window: 1000x500\n  panes:")
    clicked = _viewport(tmp_path, sized.replace("from: grid, pick: a folder,", "from: grid, click: [250, 100], pick: a folder,").replace("shows: {over: menu}}", "shows: {over: menu}, shot: menu.png}"))
    states = {s["id"]: s for s in clicked["viewport"]["states"]}
    assert states["picked"]["click"] == {"x": 0.25, "y": 0.2}
    assert "state picked: the map does not say" not in " | ".join(p["message"] for p in clicked["problems"])
    assert any(p["code"] == "state-without-click" and "state menu:" in p["message"] for p in clicked["problems"])
    for bad, says in (("[250]", "click is not [x, y]"), ("[2000, 100]", "outside the 1000x500 window")):
        m = _viewport(tmp_path, sized.replace("from: grid, pick: a folder,", f"from: grid, click: {bad}, pick: a folder,"))
        assert says in " | ".join(p["message"] for p in m["problems"])
    assert "click needs viewport.window" in " | ".join(p["message"] for p in _viewport(tmp_path, VIEWPORT.replace("from: grid, pick: a folder,", "from: grid, click: [1, 1], pick: a folder,"))["problems"])
    eg = _viewport(tmp_path, VIEWPORT.rstrip("\n") + "\n  examples: {a folder: src/viz, a ghost: x}\n")
    assert eg["viewport"]["examples"] == {"a folder": "src/viz"}
    assert "a ghost" in " | ".join(p["message"] for p in eg["problems"])
    # A block of any other shape is a named problem, not a crash.
    for junk in ("viewport: 3", "viewport: {panes: [a], states: x, actions: {b: 1}}", "viewport: {panes: {main: 1}, states: {1: null}, actions: [null, {do: click}]}"):
        m = _viewport(tmp_path, VIEWPORT.split("viewport:")[0] + junk)
        assert any(p["code"] == "bad-viewport" for p in m["problems"])


CHARTS = """
schema: 1
title: Charts
surfaces:
  bars: {title: Bars, files: [src/tree.ts]}
  line: {title: Line, files: [src/tree.ts]}
  table: {title: Table, files: [src/tree.ts]}
  filters: {title: Filter bar, files: [src/tree.ts]}
  side: {title: Side panel, files: [src/tree.ts]}
  menu: {title: Menu, files: [src/tree.ts]}
transitions: []
viewport:
  panes: {bar: {title: Filters, at: top}, a: {title: A, at: main}, b: {title: B, at: main}, c: {title: C, at: main}, panel: {title: Panel, at: right}, over: {title: Overlay, at: over}}
  states:
    home: {title: Sales, shows: {bar: filters, a: bars, b: line, c: table}, pick: null}
    picked: {title: Two bars picked, from: home, pick: two bars, about: {bar: {pick: 10 to 20}, a: two bars, b: null, c: null}}
    open: {title: Side open, from: picked, shows: {panel: side}}
    menu: {title: Menu open, from: picked, shows: {over: menu}, about: {over: another bar}}
  actions:
    - {in: bars, object: a value, do: click, does: Adds it, to: picked, back: Esc}
    - {in: line, object: a value, do: click, does: Replaces the pick with it}
    - {in: table, object: a value, do: click, does: nothing}
    - {in: bars, object: a value, do: shift-click, does: Adds it, hint: false}
    - {in: line, object: a value, do: shift-click, does: Adds it, hint: false}
    - {in: table, object: a value, do: shift-click, does: nothing}
    - {in: bars, when: [home, picked, open], object: a value, do: right-click, does: Opens its menu, to: menu, back: Esc, hint: false}
    - {in: table, object: a value, do: right-click, does: Opens its menu, to: menu, back: Esc, hint: false}
    - {in: line, object: a value, do: cmd-click, does: Copies it}
    - {in: table, object: a value, do: cmd-click, does: Opens it}
    - {when: [home], do: key U, does: Takes back the last change}
    - {when: [open], do: key U, does: Types u in the panel}
"""


def test_a_window_with_many_panes_says_where_a_gesture_changes_its_meaning(tmp_path: Path) -> None:
    m = _viewport(tmp_path, CHARTS)
    v = m["viewport"]
    assert [p for p in m["problems"] if p["severity"] != "hint"] == []
    text = {}
    for f in v["findings"]:
        text.setdefault(f["rule"], []).append(f["text"])
    # One finding a gesture, with every pane's answer in it; the dead pane does not get one of its own.
    assert text["panes-differ"] == [
        "Click on a value: Adds it in Bars; Replaces the pick with it in Line; nothing in Table",
        "Cmd-click on a value: Copies it in Line; Opens it in Table",
    ]
    assert text["one-pane-only"] == ["Shift-click on a value: Adds it in Bars and Line, nothing in Table beside them"]
    assert text["unhinted"] == ["Shift-click works on a value in Bars and Line, and nothing on screen says so", "Right-click works on a value in Bars and Table, and nothing on screen says so"]
    # The menu only opens on top, so the side panel and the pick are still there under it.
    assert "pick-lost" not in text and "pick-not-marked" not in text
    # A pane that shows the pick in other words agrees with it, and an overlay about something else does not.
    assert text["panes-disagree"] == ["Menu open: Filter bar shows 10 to 20, Bars shows two bars, Menu shows another bar; the pick is two bars"]
    assert next(s for s in v["states"] if s["id"] == "picked")["marks"] == {"bar": "pick", "a": "pick", "b": "nothing", "c": "nothing"}
    assert "Give key U in any screen one result in every view" in [c["text"] for c in v["changes"]]
    assert v["controls"]["views"][0]["title"] == "Sales"
    click = next(r for r in v["controls"]["rows"] if r["do"] == "click")
    assert [(a["kind"], a["places"]) for a in click["answers"]] == [("works", ["Bars"]), ("works", ["Line"]), ("dead", ["Table"])]
    # An answer opens the findings of its own actions, and says where the map is silent.
    part = _viewport(tmp_path, CHARTS.replace("{in: bars, object: a value, do: click,", "{in: bars, when: [home], object: a value, do: click,"))["viewport"]
    click = next(r for r in part["controls"]["rows"] if r["do"] == "click")
    does = {x["id"]: x["does"] for x in part["actions"]}
    assert [(a["does"], [does[i] for i in a["actions"]], a["silent"]) for a in click["answers"]] == [
        ("Adds it", ["Adds it"], [{"in": "bars", "states": ["picked", "open"]}]),
        ("Replaces the pick with it", ["Replaces the pick with it"], []),
        ("nothing", ["nothing"], []),
    ]
    # A menu drawn over the bare window, opened with a side panel and a pick beside it: it covers them and loses nothing.
    bare = _viewport(tmp_path, CHARTS.replace("from: picked, shows: {over: menu}, about: {over: another bar}", "from: home, shows: {over: menu}"))["viewport"]
    assert "pick-lost" not in {f["rule"] for f in bare["findings"]}
    wrong = _viewport(tmp_path, CHARTS.replace("{pick: 10 to 20}", "{range: 10 to 20}"))
    assert any("about bar is not words, null or the pick in other words" in p["message"] for p in wrong["problems"])
    # A reason on one pane's action closes that pane's answer only.
    tour = _viewport(tmp_path, CHARTS.replace("does: Copies it}", "does: Copies it, meant: {panes-differ: The line is a picture}}"))["viewport"]
    assert [f["meant"] for f in tour["findings"] if f["rule"] == "panes-differ"] == [None, "The line is a picture"]
    dead = "object: a value, do: click, does: nothing"
    tour = _viewport(tmp_path, CHARTS.replace(dead, dead + ", meant: {panes-differ: A table is read only}"))["viewport"]
    assert [(f["text"], f["meant"]) for f in tour["findings"] if f["rule"] == "panes-differ" and "Click on" in f["text"]] == [
        ("Click on a value: Adds it in Bars; Replaces the pick with it in Line", None),
        ("Click on a value: nothing in Table", "A table is read only"),
    ]
    # A pane whose own answers vary is listed with the others, and the evidence shows the state a result leads to.
    line = "    - {in: line, object: a value, do: click, does: Replaces the pick with it}\n"
    table = "    - {in: table, object: a value, do: click, does: nothing}\n"
    more = _viewport(tmp_path, CHARTS.replace(table, "    - {in: side, when: [open], object: a value, do: click, does: Opens it}\n" + table).replace(line, line.replace("in: line", "in: line, when: [home]") + line.replace("in: line", "in: line, when: [picked]").replace("Replaces the pick with it", "Opens it, to: menu")))["viewport"]
    f = next(f for f in more["findings"] if f["rule"] == "panes-differ" and f["text"].startswith("Click"))
    assert f["text"] == "Click on a value: Adds it in Bars; Replaces the pick with it in Line (sometimes); Opens it in Line (sometimes) and Side panel; nothing in Table"
    # Each example comes from the pane that always gives it, and a missing hint is shown where it is missing.
    assert [e["say"] for e in f["evidence"] if "Opens it" in e["say"]] == ["Click in Side panel: Opens it"]
    hint = next(f for f in more["findings"] if f["id"] == "unhinted:right-click")
    assert "menu" not in [e["state"] for e in hint["evidence"]]
    menu = next(f for f in v["findings"] if f["id"] == "panes-differ:a value:click")
    assert menu["evidence"][0]["state"] == "picked"


def test_viewport_controls_lay_out_each_gesture_and_changes_close_every_finding(tmp_path: Path) -> None:
    v = _viewport(tmp_path)["viewport"]
    grid = {(r["object"], r["do"], c["view"], c["in"]): c for r in v["controls"]["rows"] for c in r["cells"]}
    # The same row reads across the panes: works in the grid, tried and dead in the tree beside it, not tried in the chart.
    assert grid["a folder", "right-click", "grid", "grid"]["does"] == ["Opens its menu"]
    assert grid["a folder", "right-click", "grid", "tree"]["dead"]
    assert grid["a folder", "right-click", "chart", "chart"]["untried"] and not grid["a folder", "right-click", "chart", "chart"]["dead"]
    # One gesture with two results: a cell for each view.
    assert [grid["a folder", "click", x, "tree"]["does"] for x in ("grid", "chart")] == [["Picks it"], ["Goes into it"]]
    # A pane that never shows the object has no cell to try, and a lone button is not in the grid.
    assert not any(c["untried"] for (_, _, _, on), c in grid.items() if on == "details")
    assert "Chart" not in {r["object"] for r in v["controls"]["rows"]}

    # Every open finding is under exactly one change, and each has a state to look at.
    assert sorted(i for c in v["changes"] for i in c["findings"]) == sorted(f["id"] for f in v["findings"] if not f["meant"])
    assert all(f["evidence"] for f in v["findings"])
    lost = next(f for f in v["findings"] if f["rule"] == "pick-lost")
    assert [e["state"] for e in lost["evidence"]] == ["picked", "chart"]
    assert next(c["text"] for c in v["changes"] if c["rule"] == "one-pane-only") == "Make right-click work in Tree too on a folder"


def test_a_power_users_walk_is_compared_apart(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    folder = root / "docs/journeys/demo"
    folder.mkdir()
    step = "{at: list, verbs: [Click], do: Open list, p: %s, adds: Exists today}"
    (root / "docs/journeys/demo.yaml").write_text(
        MAP.split("  - {from: list, to: nowhere")[0]
        + "scenarios:\n  - id: s1\n    title: Find a row\n    paths:\n      - {name: Today, steps: [%s, %s, %s]}\n" % (step % 0.9, step % 0.9, step % 1)
    )

    def write(name: str, *paths: str) -> None:
        (folder / f"{name}.yaml").write_text(f"proposal: {name}\npaths:\n  s1:\n" + "".join(f"    - {{name: {name}, {p}}}\n" for p in paths))

    write("button", f"steps: [{step % 1}]")
    write("palette", f"user: power, steps: [{step % 0.81}]")
    load = lambda prop: journeys.load(root, "docs/journeys/demo.yaml", proposal=prop)  # noqa: E731

    # The palette has no regular path, so it lifts no regular user; it saves a power user two steps at the same odds.
    m = load("palette")
    s = m["analysis"]["scenarios"][0]
    assert (s["best_proposed"], s["lift"], s["decision"]["verdict"]) == (None, None, "power")
    assert s["power"]["better"] and s["power"]["steps_saved"] == 2
    row = next(r for r in m["proposals"] if r["id"] == "palette")
    assert (row["points"], row["covered"], [x["scenario"] for x in row["power"]]) == (0, 0, ["s1"])

    # All keeps the best proposal for each user, and the power path moves none of the regular figures.
    both = load("all")["analysis"]["scenarios"][0]
    alone = load("button")["analysis"]["scenarios"][0]
    assert (both["best_today"], both["lift"], both["best_by_kind"]) == (alone["best_today"], alone["lift"], alone["best_by_kind"])
    assert alone["power"] is None and both["power"]["better"] and both["decision"]["verdict"] == "build"

    # A new screen only the power walk needs, with no size, changes neither the regular cost nor how the list ranks.
    new = "surfaces: {%s: {title: %s%s}}\ntransitions: [{from: list, to: %s, label: x}]\n"
    screen = "{at: %s, verbs: [Click], do: x, p: %s, adds: the screen}"
    (folder / "button.yaml").write_text("proposal: button\n" + new % ("panel", "Panel", ", effort: S", "panel") + "paths:\n  s1:\n    - {name: b, steps: [%s]}\n" % (screen % ("panel", 1)))
    before = load("all")["analysis"]
    (folder / "palette.yaml").write_text("proposal: palette\n" + new % ("find_box", "Find box", "", "find_box") + "paths:\n  s1:\n    - {name: p, user: power, steps: [%s]}\n" % (screen % ("find_box", 1)))
    after = load("all")["analysis"]
    assert after["build_rank"] == before["build_rank"] == "value" and after["scenarios"][0]["decision"] == before["scenarios"][0]["decision"]
    assert [b["surface"] for b in after["build"]] == ["panel", "find_box"] and after["unsized"] == []
