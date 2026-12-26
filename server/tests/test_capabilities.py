"""`srcly capabilities check` on a small Git repo: each lint rule, and the LOC invariant."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from app.run import main
from app.routers.capabilities import _tree_key
from app.services.capabilities import model
from app.services.capabilities.check import check, render

GROUP_TS = """\
export function groupRows(rows: string[]) {
  return rows.map((r) => r.trim());
}

export function moveDate(d: number) {
  return d + 1;
}

export class Board {
  rank() {
    return 1;
  }
}
"""

GROUP_TEST = """\
import { groupRows, moveDate } from "./group";

describe("groupRows", () => {
  it("trims each row", () => expect(groupRows([" a"])).toEqual(["a"]));
});

describe("calendar", () => {
  it(`moves a date`, () => expect(moveDate(1)).toBe(2));
});
"""

AREA = """\
collections:
  title: Collections
  promise: Organize notes into collections.

board:
  parent: collections
  title: Board
  promise: Group notes on a board.
  how: Rows are grouped by the status property.
  entry: [src/Board.tsx]
  implementation:
    - path: src/group.ts
      only: [groupRows, Board.rank]
  tests:
    - path: src/group.test.ts
      only: [groupRows]

calendar:
  parent: collections
  title: Calendar
  promise: Arrange notes on a calendar.
  implementation:
    - path: src/group.ts
      only: [moveDate]
  tests:
    - path: src/group.test.ts
      only: [calendar]
"""


def _git(root: Path, *args: str) -> None:
    # An identity on every call: a submodule's clone has no config, and CI has no global one.
    ident = ["-c", "user.email=t@example.com", "-c", "user.name=T"]
    subprocess.run(["git", "-C", str(root), *ident, *args], check=True, capture_output=True)


def _write(root: Path, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "T")
    _write(
        root,
        {
            "src/group.ts": GROUP_TS,
            "src/group.test.ts": GROUP_TEST,
            "src/Board.tsx": "export function Board() {\n  return 1;\n}\n",
            "src/legacy.ts": "export const old = 1;\nexport const older = 2;\n",
            "docs/capabilities/collections.yaml": AREA,
        },
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "branch", "base")
    return root


def _rules(result, severity=None):
    return sorted(d["rule"] for d in result["diagnostics"] if severity is None or d["severity"] == severity)


def test_clean_map_passes_and_loc_adds_up(repo):
    from app.services.capabilities.lenses import CODEOWNERS_PLACES

    _write(repo, {place: "*.ts @team\n" for place in CODEOWNERS_PLACES})
    r = check(repo, "base")
    assert r["ok"], r["diagnostics"]
    loc = r["loc"]
    assert loc["invariant_holds"]
    nodes = {n["id"]: n for n in r["nodes"]}
    group = 13  # non-blank lines of group.ts in Srcly's scan
    board = 3
    # group.ts has two claimants, so each gets half; legacy.ts is existing unclaimed code.
    assert nodes["board"]["loc"]["total"] == pytest.approx(board + group / 2, abs=1)
    assert nodes["calendar"]["loc"]["total"] == pytest.approx(group / 2, abs=1)
    assert nodes["collections"]["loc"]["total"] == pytest.approx(nodes["board"]["loc"]["total"] + nodes["calendar"]["loc"]["total"])
    assert [u["path"] for u in r["unclaimed"]] == ["src/legacy.ts"]
    assert loc["claimed"] + loc["unclaimed"] == pytest.approx(loc["eligible"])
    assert r["shared"][0]["owners"] == ["board", "calendar"]
    resolved = nodes["calendar"]["refs"][1]["only"][0]["resolved"]
    assert resolved["kind"] == "test" and resolved["line"] == 7
    # Only the `calendar` suite's lines count for the calendar node, not the whole test file.
    assert nodes["calendar"]["tests"]["unit_lines"] == 3 and nodes["calendar"]["tests"]["e2e_lines"] == 0
    assert nodes["collections"]["tests"]["lines_per_100_loc"] is None
    # Other measures split the same way: group.ts has 4 functions (groupRows, its arrow, moveDate,
    # Board.rank), Board.tsx has 1, so board gets 1 + 4 / 2. legacy.ts is the one unclaimed file.
    assert nodes["board"]["measures"]["functions"]["total"] == 3 and nodes["board"]["measures"]["files"]["total"] == 1.5
    for m, t in r["measures"].items():
        roots = sum(nodes[i]["measures"][m]["total"] for i in r["roots"])
        assert roots + t["unclaimed"] == pytest.approx(t["eligible"]), m
    assert r["measures"]["files"] == {**r["measures"]["files"], "eligible": 3, "unclaimed": 1}
    # Every code row carries every measure; files with no function are a measured 0, not missing.
    rows = [x for n in r["nodes"] for x in n["refs"] if "loc" in x] + r["unclaimed"]
    assert all({"loc", "complexity", "functions", "files"} <= set(x) for x in rows)
    assert r["unclaimed"][0]["functions"] == 0 and r["measures"]["functions"]["unmeasured_files"] == 0


def test_new_unclaimed_file_fails_until_claimed(repo):
    _write(repo, {"src/agenda.ts": "export const agenda = () => 1;\n"})  # untracked, like an agent's new file
    r = check(repo, "base")
    assert not r["ok"] and _rules(r, "error") == ["unclaimed-new-code"]
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("  implementation:\n    - path: src/group.ts\n      only: [moveDate]", "  implementation:\n    - src/agenda.ts\n    - path: src/group.ts\n      only: [moveDate]"))
    assert check(repo, "base")["ok"]


def test_stale_pointers_name_the_fix(repo):
    _git(repo, "mv", "src/Board.tsx", "src/BoardView.tsx")
    area = repo / "docs/capabilities/collections.yaml"
    text = area.read_text().replace("only: [groupRows, Board.rank]", "only: [groupRows, rank, gone]")
    area.write_text(text.replace("src/group.test.ts\n      only: [calendar]", "src/Group.test.ts\n      only: [calendar]"))
    r = check(repo, "base")
    diags = [d for d in r["diagnostics"] if d["rule"] == "stale-pointer"]
    by_path = {}
    for d in diags:
        by_path.setdefault(d["path"], []).append(d)
    assert "src/BoardView.tsx" in by_path["src/Board.tsx"][0]["suggestion"]
    assert "case-sensitive" in by_path["src/Group.test.ts"][0]["suggestion"]
    group_msgs = sorted(d["message"] for d in by_path["src/group.ts"])
    # `rank` is a member, so only its qualified name matches; `gone` matches nothing.
    assert any("'gone' matches no declaration" in m for m in group_msgs)
    assert any("'rank' matches no declaration" in m for m in group_msgs)
    # The calendar node's only test link is now broken, so it also has no resolving test.
    assert "missing-test" in _rules(r, "error")


def test_a_comma_in_an_only_title_says_to_quote_it(repo):
    _write(repo, {"src/group.test.ts": GROUP_TEST.replace("trims each row", "trims, sorts, and groups rows")})
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("only: [calendar]", "only: [calendar, trims, sorts, and groups rows]"))
    r = check(repo, "base")
    split = [d for d in r["diagnostics"] if d["rule"] == "stale-pointer"]
    assert {d["message"].split("'")[1] for d in split} == {"trims", "sorts", "and groups rows"}
    assert all("quote it" in d["suggestion"] and "trims, sorts, and groups rows" in d["suggestion"] for d in split)


def test_an_unquoted_bracket_in_a_flow_list_says_to_quote_it_or_use_a_block_list():
    text = "a:\n  title: A\n  promise: P\n  entry: [src/routes/[id].tsx]\n"
    [d] = model.load({"docs/capabilities/a.yaml": text}).diagnostics
    assert "quote it" in d.message and "block list" in d.message and "entry: [src/routes/[id].tsx]" in d.message


def test_bracket_route_files_are_paths_and_globs_are_not(repo):
    _write(repo, {"src/routes/[id].tsx": "export default function Page() {\n  return 1;\n}\n"})
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("entry: [src/Board.tsx]", 'entry: [src/Board.tsx, "src/routes/[id].tsx"]'))
    assert check(repo, "base")["ok"]
    area.write_text(area.read_text().replace('"src/routes/[id].tsx"', '"src/*.tsx"'))
    r = check(repo, "base")
    [d] = [d for d in r["diagnostics"] if d["rule"] == "stale-pointer"]
    assert d["suggestion"] == "globs are not allowed; name each file"


def test_deleted_test_case_is_listed_for_review(repo):
    test = repo / "src/group.test.ts"
    test.write_text(test.read_text().replace('describe("calendar"', 'describe("dates"'))
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("only: [calendar]", "only: [dates]"))
    r = check(repo, "base")
    assert r["ok"]
    reviews = [d for d in r["diagnostics"] if d["severity"] == "review"]
    assert [(d["rule"], d["node"]) for d in reviews] == [("deleted-test", "calendar")]
    assert "'calendar'" in reviews[0]["message"]


def test_built_node_without_tests_fails_and_planned_is_allowed(repo):
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text() + "\nagenda:\n  title: Agenda\n  promise: List today's notes.\n  entry: [src/legacy.ts]\n")
    assert _rules(check(repo, "base"), "error") == ["missing-test"]
    area.write_text(area.read_text() + "  state: planned\n")
    assert check(repo, "base")["ok"]


def test_untested_with_a_reason_passes_with_a_warning_and_cannot_go_stale(repo):
    from app.services.capabilities.check import render

    area = repo / "docs/capabilities/collections.yaml"
    agenda = "\nagenda:\n  title: Agenda\n  promise: List today's notes.\n  entry: [src/legacy.ts]\n  state: untested\n"
    area.write_text(area.read_text() + agenda + "  reason: Dev seed script; it only runs by hand.\n")
    r = check(repo, "base")
    assert r["ok"] and _rules(r, "warning") == ["missing-test"], r["diagnostics"]
    node = next(n for n in r["nodes"] if n["id"] == "agenda")
    assert (node["state"], node["reason"]) == ("untested", "Dev seed script; it only runs by hand.")
    text = render(r)
    assert "agenda (untested)" in text
    assert "Untested on purpose (1, 2 LOC):\n  agenda: Dev seed script; it only runs by hand." in text

    # Linking a test makes the state a lie, so it fails until the state goes.
    area.write_text(area.read_text() + "  tests: [src/group.test.ts]\n")
    r = check(repo, "base")
    assert not r["ok"] and any("untested links tests" in d["message"] for d in r["diagnostics"])


def test_a_subtree_test_proves_the_children_and_is_counted_apart(repo, capsys):
    area = repo / "docs/capabilities/collections.yaml"
    text = area.read_text()
    # The children drop their own tests; the parent's end-to-end test covers them.
    for own in ("    - path: src/group.test.ts\n      only: [groupRows]\n", "    - path: src/group.test.ts\n      only: [calendar]\n"):
        text = text.replace("  tests:\n" + own, "")
    text = text.replace(
        "  promise: Organize notes into collections.\n",
        "  promise: Organize notes into collections.\n  tests:\n    - path: src/group.test.ts\n      scope: subtree\n",
    )
    area.write_text(text)
    r = check(repo, "base")
    assert r["ok"], r["diagnostics"]
    nodes = {n["id"]: n for n in r["nodes"]}
    whole = len(GROUP_TEST.splitlines())
    board = nodes["board"]["tests"]
    assert (board["linked"], board["unit_lines"], board["lines_per_100_loc"]) == (0, 0, 0.0)
    assert board["inherited_lines"] == whole
    assert board["inherited_from"] == [{"node": "collections", "path": "src/group.test.ts", "resolves": True}]
    assert nodes["collections"]["tests"]["unit_lines"] == whole and nodes["collections"]["tests"]["inherited_lines"] == 0
    assert nodes["collections"]["refs"][0]["scope"] == "subtree"

    # Without the scope, the children fail again: a parent's plain test proves only the parent.
    area.write_text(text.replace("    - path: src/group.test.ts\n      scope: subtree\n", "    - src/group.test.ts\n"))
    assert _rules(check(repo, "base"), "error") == ["missing-test", "missing-test"]

    # An untested child under an end-to-end test would be a stale state.
    area.write_text(text.replace("  title: Calendar\n", "  title: Calendar\n  state: untested\n  reason: Manual only.\n"))
    r = check(repo, "base")
    assert any("inherits src/group.test.ts from collections" in d["message"] for d in r["diagnostics"] if d["severity"] == "error")

    # A subtree link that proves nothing (a README) neither covers the children nor stales their state.
    (repo / "src/README.md").write_text("# notes\n")
    readme = text.replace("    - path: src/group.test.ts\n      scope: subtree\n", "    - path: src/README.md\n      scope: subtree\n")
    area.write_text(readme.replace("  title: Calendar\n", "  title: Calendar\n  state: untested\n  reason: Manual only.\n"))
    r = check(repo, None)
    assert [(d["rule"], d["severity"], d.get("node")) for d in r["diagnostics"] if d["rule"] in ("invalid-data", "missing-test")] == [
        ("missing-test", "error", "board"),
        ("missing-test", "warning", "calendar"),
    ]

    # explain names the inherited test, apart from the node's own.
    area.write_text(text)
    out = _cli(capsys, "explain", str(repo), "--capability", "board")
    assert "None of its own." in out and "- `src/group.test.ts` from `collections`" in out

    # Deleted at head: compare's "Capabilities touched" names each child that inherited it (#598).
    (repo / "src/README.md").unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "subtree")
    _git(repo, "branch", "-f", "base")
    (repo / "src/group.test.ts").unlink()
    block = json.loads(_cli(capsys, "compare", "base", "--repo", str(repo), "--json"))["capabilities"]
    lost = {r["id"]: [d["message"] for d in r["deletedTests"]] for r in block["touched"]}
    gone = "the linked test file src/group.test.ts was deleted"
    assert lost == {
        "collections": [gone],
        "board": [f"{gone}; board inherited it from collections (scope: subtree)"],
        "calendar": [f"{gone}; calendar inherited it from collections (scope: subtree)"],
    }


def test_one_test_file_can_hold_subtree_and_local_cases(repo):
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace(
        "  promise: Organize notes into collections.\n",
        "  promise: Organize notes into collections.\n  tests:\n    - path: src/group.test.ts\n      only: [groupRows]\n      scope: subtree\n"
        "    - path: src/group.test.ts\n      only: [calendar]\n",
    ))
    nodes = {n["id"]: n for n in check(repo, None)["nodes"]}
    assert nodes["collections"]["tests"]["unit_lines"] == 6  # both suites: lines 3-5 and 7-9
    assert nodes["board"]["tests"]["inherited_lines"] == 3  # only the subtree suite


def test_no_map_is_a_pass_and_removing_it_fails(repo):
    with_map = check(repo, None)
    mapped = with_map["loc"]
    (repo / "docs/capabilities/collections.yaml").unlink()
    r = check(repo, "base")
    assert r["status"] == "no-map" and _rules(r) == ["map-removed"] and not r["ok"]
    # The size of the mapping job is the same code the map would have counted.
    assert r["loc"] == {"eligible": mapped["eligible"], "eligible_files": mapped["eligible_files"]}
    assert {m: (t["claimed"], t["unclaimed"]) for m, t in r["measures"].items()} == {m: (0, t["eligible"]) for m, t in r["measures"].items()}
    assert r["measures"]["files"]["eligible"] == mapped["eligible_files"]
    assert len(r["unclaimed"]) == mapped["eligible_files"]
    # The text shows the same per-measure inventory with a map and without one.
    measure_lines = lambda res: [l.split(" Claimed")[0] for l in render(res).splitlines() if l.startswith(("Complexity", "Functions:", "Files:"))]
    assert measure_lines(r) == measure_lines(with_map) != []
    assert _rules(check(repo, "origin/main")) == ["base-missing"]  # cannot tell whether a map was removed
    assert check(repo, None)["ok"]


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("a:\n  title: A\n  promise: P\na:\n  title: B\n  promise: Q\n", "duplicate key"),
        ("a:\n  title: A\n  promise: P\n  owner: me\n", "unknown field 'owner'"),
        ("a:\n  title: A\n  promise: P\n  parent: b\nb:\n  title: B\n  promise: Q\n  parent: a\n", "loops back"),
        ("a:\n  title: A\n  promise: P\n  entry: [src/]\n", "name a file, not a folder"),
        ("a:\n  title: A\n  promise: P\n  entry: [./src/a.ts]\n", "canonical path"),
        ("a:\n  title: A\n  promise: P\n  tests: []\n", "leave the field out"),
        ("a:\n  title: A\n  promise: P\n  entry:\n    - path: src/a.ts\n", "needs only"),
        ("Board:\n  title: A\n  promise: P\n", "lower-kebab-case"),
        ("? [a, b]\n: {}\n", "a key must be plain text"),
        ("a:\n  title: 2026-02-30\n  promise: P\n", "not valid YAML"),
        ("a:\n  title: yes\n  promise: P\n", "title must be non-empty text"),
        ("a:\n  title: A\n  promise: P\n  how: ''\n", "how must be non-empty text"),
        ("a:\n  title: A\n  promise: P\n  uses: [b]\n", "uses must map capability IDs"),
        ("a:\n  title: A\n  promise: P\n  uses:\n    b: Reads its rows.\n", "'b' is not another capability ID"),
        ("a:\n  title: A\n  promise: P\n  state: untested\n", "needs a one-line reason"),
        ("a:\n  title: A\n  promise: P\n  tests:\n    - path: t.test.ts\n      scope: subtree\n", "needs children"),
        ("a:\n  title: A\n  promise: P\n  entry:\n    - path: a.ts\n      scope: subtree\n", "scope is only for tests"),
        ("a:\n  title: A\n  promise: P\n  tests:\n    - path: t.test.ts\n      scope: all\n", "scope must be subtree"),
        ("a:\n  title: A\n  promise: P\n  reason: no tests\n", "only for state: untested"),
        ("a:\n  title: A\n  promise: P\n  state: untested\n  reason: |\n    one\n    two\n", "one line"),
        ("a:\n  title: A\n  promise: P\n  state: untested\n  reason: \"one\\rtwo\"\n", "one line"),
        ("a:\n  title: A\n  promise: P\n  order: first\n", "order must be an integer"),
    ],
)
def test_invalid_data(text, fragment):
    diags = model.load({"docs/capabilities/a.yaml": text}).diagnostics
    assert any(fragment in d.message for d in diags), [d.message for d in diags]


def test_a_partial_or_repeated_order_warns():
    kids = "p:\n  title: P\n  promise: P\n" + "".join(f"{c}:\n  parent: p\n  title: {c}\n  promise: P\n{o}" for c, o in (("a", "  order: 2\n"), ("b", "  order: 1\n"), ("c", "")))
    diags = model.load({"docs/capabilities/a.yaml": kids}).diagnostics
    assert [(d.rule, d.severity) for d in diags] == [("partial-order", "warning")] and "missing: c" in diags[0].message
    full = model.load({"docs/capabilities/a.yaml": kids + "  order: 3\n"})
    assert not full.diagnostics and [full.nodes[c].order for c in "abc"] == [2, 1, 3]
    twice = model.load({"docs/capabilities/a.yaml": kids + "  order: 2\n"}).diagnostics
    assert [d.message for d in twice] == ["a and c both have order: 2, so the view sorts the children of p by size"]


def test_a_file_the_scan_did_not_count_functions_in_is_unmeasured_not_zero():
    from app.services.capabilities.check import code_sizes

    tree = {"type": "folder", "children": [
        {"type": "file", "path": "a.ts", "metrics": {"loc": 9, "function_count": 2, "complexity_avg": 3.5}},
        {"type": "file", "path": "b.ts", "metrics": {"loc": 4, "function_count": 0, "complexity_avg": None}},
        {"type": "file", "path": "c.mts", "metrics": {"loc": 5}},
    ]}
    sizes = code_sizes(tree, Path("/repo"))
    assert sizes["a.ts"] == {"loc": 9, "complexity": 7, "functions": 2, "files": 1}
    assert sizes["b.ts"]["complexity"] == 0 and sizes["b.ts"]["functions"] == 0
    assert sizes["c.mts"]["complexity"] is None and sizes["c.mts"]["functions"] is None


def test_ids_are_unique_across_area_files():
    m = model.load({"docs/capabilities/a.yaml": "x:\n  title: X\n  promise: P\n", "docs/capabilities/b.yaml": "x:\n  title: Y\n  promise: Q\n"})
    assert [d.message for d in m.diagnostics] == ["duplicate ID 'x'; it is also in docs/capabilities/a.yaml"]


def test_missing_base_fails_unless_skipped(repo):
    _write(repo, {"src/agenda.ts": "export const agenda = 1;\n"})
    r = check(repo, "origin/main")  # no such ref in the fixture
    assert not r["ok"] and _rules(r, "error") == ["base-missing"]
    assert check(repo, None)["ok"]  # --no-base skips the new-code rule on purpose


def test_a_readme_is_not_a_test(repo):
    _write(repo, {"README.md": "# Hi\n"})
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("    - path: src/group.test.ts\n      only: [calendar]", "    - README.md"))
    r = check(repo, "base")
    assert "missing-test" in _rules(r, "error")
    cal = next(n for n in r["nodes"] if n["id"] == "calendar")
    assert (cal["tests"]["linked"], cal["tests"]["resolved"], cal["tests"]["unit_lines"]) == (1, 0, 0)


def test_test_titles_are_parsed_not_matched():
    from app.services.capabilities.anchors import test_titles

    text = """
// test("commented out", () => {});
const s = 'it("inside a string")';
test.each([[1]])("each title", (n) => {});
describe.skip(`static template`, () => {});
it(`dynamic ${x}`, () => {});
test("prefix" + suffix, () => {});
test.describe("playwright group", () => {});
test.describe.serial("serial group", () => {});
test.step("a step, not a test", async () => {});
test.describe.configure({ mode: "serial" });
it.skipIf(ci)("skipped on ci", () => {});
test.fail("expected to fail", async () => {});
test(/* feature 42 */ "after a comment", () => {});
"""
    assert sorted(test_titles(text)) == [
        "after a comment", "each title", "expected to fail", "playwright group", "serial group", "skipped on ci", "static template"
    ]
    jsx = 'test("renders the page", () => { render(<Page />); });\ntest("second", () => {});\n'
    assert sorted(test_titles(jsx, "page.test.js")) == ["renders the page", "second"]


def test_case_only_rename_on_disk_makes_the_old_spelling_stale(repo):
    (repo / "src/Board.tsx").rename(repo / "src/board.tsx")  # not staged: the index keeps Board.tsx
    r = check(repo, "base")
    stale = [d for d in r["diagnostics"] if d["rule"] == "stale-pointer"]
    assert [d["path"] for d in stale] == ["src/Board.tsx"]

    # Applying a pack made before the rename must reject the same stale path, even if it opens.
    from app.services.capabilities import summaries

    digest = summaries.content_hash((repo / "src/board.tsx").read_bytes())
    stored, _, problems = summaries.apply(repo, [{"path": "src/Board.tsx", "hash": digest, "summary": "The board."}])
    assert stored == 0 and "src/Board.tsx" in problems[0]
    assert not summaries.load(repo)


def test_layer_rules_split_each_total_and_class_globs_reach_the_map(repo):
    assert check(repo, "base")["layers"] is None
    _write(repo, {"srcly.toml": '[layers]\nui = ["src/*.tsx"]\ncore = ["src/group.ts"]\n\n[classes]\nconfig = ["src/legacy.ts"]\n'})
    r = check(repo, "base")
    assert [x["name"] for x in r["layers"]] == ["ui", "core"]
    nodes = {n["id"]: n["loc"] for n in r["nodes"]}
    assert nodes["board"]["layers"] == {"core": 5.5, "ui": 3.0}
    assert nodes["calendar"]["layers"] == {"core": 5.5}
    for loc in nodes.values():  # the rolled-up mix adds up to the total
        assert sum(loc["layers"].values()) + loc["unlayered"] == pytest.approx(loc["total"])
    # A [classes] glob takes legacy.ts out of the eligible code.
    assert r["unclaimed"] == [] and r["loc"]["eligible_files"] == 2
    # Every ref names its file's layer; the tests file matches no glob.
    assert {(x["path"], x["layer"]) for n in r["nodes"] for x in n["refs"]} == {("src/Board.tsx", "ui"), ("src/group.ts", "core"), ("src/group.test.ts", None)}
    # A `layer:` on a code ref places the whole file ahead of the globs, for every claimant, and moves its lines.
    area = repo / "docs/capabilities/collections.yaml"
    plain = area.read_text()
    claim = "    - path: src/group.ts\n      only: [moveDate]\n"
    area.write_text(plain.replace(claim, claim + "      layer: ui\n"))
    r = check(repo, "base")
    assert r["ok"], r["diagnostics"]
    nodes = {n["id"]: n for n in r["nodes"]}
    assert nodes["board"]["loc"]["layers"] == {"ui": 8.5} and nodes["calendar"]["loc"]["layers"] == {"ui": 5.5}
    assert {x["layer"] for n in r["nodes"] for x in n["refs"] if x["path"] == "src/group.ts"} == {"ui"}
    # An unknown name, two layers for one file, and a layer on a tests ref are errors.
    area.write_text(plain.replace(claim, claim + "      layer: nope\n"))
    bad = [d for d in check(repo, "base")["diagnostics"] if d["rule"] == "invalid-data"]
    assert [(d["node"], d["suggestion"]) for d in bad] == [("calendar", "use one of: ui, core")]
    board = "    - path: src/group.ts\n      only: [groupRows, Board.rank]\n"
    area.write_text(plain.replace(claim, claim + "      layer: ui\n").replace(board, board + "      layer: core\n"))
    bad = [d for d in check(repo, "base")["diagnostics"] if d["rule"] == "invalid-data"]
    assert [d["node"] for d in bad] == ["calendar"] and "a file has one layer" in bad[0]["message"]
    tests = "    - path: src/group.test.ts\n      only: [calendar]\n"
    assert "layer is only for entry and implementation" in model.load({"a.yaml": plain.replace(tests, tests + "      layer: ui\n")}).diagnostics[0].message
    area.write_text(plain)
    # Exact shares add up exactly, through JSON, when a file splits three ways.
    import json
    from fractions import Fraction

    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text() + "".join(f"\nx{i}:\n  title: X{i}\n  promise: P.\n  implementation: [src/legacy.ts, src/Board.tsx]\n  tests: [src/group.test.ts]\n" for i in range(2)))
    _write(repo, {"srcly.toml": '[layers]\nui = ["src/*.tsx"]\n'})
    for n in json.loads(json.dumps(check(repo, "base")))["nodes"]:
        loc = n["loc"]
        parts = [Fraction(*v) for v in loc["layers_exact"].values()] + [Fraction(*loc["unlayered_exact"])]
        assert sum(parts, Fraction(0)) == Fraction(*loc["total_exact"])


def test_shape_labels_each_commit_from_its_area_by_layer_cells(tmp_path, capsys):
    from fractions import Fraction

    from app.services.capabilities.lenses import _shape_label, change_shape, changed_files, render_shape

    root = tmp_path / "shape"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    files = {f"src/{layer}/{area}.ts": "export const v = 0;\n" for layer in ("data", "logic", "ui") for area in "abc"}
    area_yaml = "".join(
        f"{a}:\n  title: {a.upper()}\n  promise: P.\n  implementation: [src/data/{a}.ts, src/logic/{a}.ts, src/ui/{a}.ts]\n  tests: [src/{a}.test.ts]\n"
        for a in "abc"
    )
    tests = {f"src/{a}.test.ts": f'test("{a}", () => {{}});\n' for a in "abc"}
    files["src/ui/shared.ts"] = "export const s = 0;\n"
    area_yaml += "b-shared:\n  parent: b\n  title: S\n  promise: P.\n  implementation: [src/ui/shared.ts]\n  tests: [src/b.test.ts]\n"
    area_yaml += "c-shared:\n  parent: c\n  title: S\n  promise: P.\n  implementation: [src/ui/shared.ts]\n  tests: [src/c.test.ts]\n"
    _write(root, {**files, **tests, "docs/capabilities/app.yaml": area_yaml, "README.md": "x\n", "srcly.toml": '[layers]\ndata = ["src/data/**"]\nlogic = ["src/logic/**"]\nui = ["src/ui/**"]\n'})
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "base")

    def commit(edits: dict, lines: int = 10) -> dict:
        _write(root, {p: "".join(f"export const v{i} = {i};\n" for i in range(n or lines)) for p, n in edits.items()})
        _git(root, "commit", "-qam", "change")
        return change_shape(root, changed_files(root, "HEAD~1", "HEAD"), check(root, None, graph_rules=False))

    # One area through every layer, with a little of another area and a test: vertical.
    v = commit({"src/data/a.ts": 30, "src/logic/a.ts": 30, "src/ui/a.ts": 30, "src/ui/b.ts": 5, "src/a.test.ts": 50})
    assert v["label"] == "vertical", v
    # Each rewrite also deletes the file's one old line: a has 3 × 31 lines, b has 6.
    assert v["shares"]["area"] == {"name": "a", "share": pytest.approx(93 / 99), "layers": 3}
    assert v["outside"]["tests"]["files"] == ["src/a.test.ts"]
    # One layer across every area: horizontal.
    h = commit({"src/ui/a.ts": 20, "src/ui/b.ts": 20, "src/ui/c.ts": 20, "README.md": 40})
    assert h["label"] == "horizontal" and h["shares"]["layer"]["name"] == "ui" and h["shares"]["layer"]["areas"] == 3
    assert h["outside"]["docs"]["files"] == ["README.md"]
    # Two areas in two layers, neither with 80%: no rule holds.
    m = commit({"src/data/b.ts": 20, "src/logic/c.ts": 20})
    assert (m["label"], m["areas"], m["layers_touched"]) == ("mixed", 2, 2)
    # The text never rounds a share under the 80% cutoff up to it.
    near = {**m, "shares": {"area": {"name": "a", "share": 130 / 163, "layers": 1}, "layer": None}}
    assert "area  a: 79% of" in render_shape(near)

    def label(cells: dict):
        return _shape_label({k: Fraction(v) for k, v in cells.items()}, {"status": "checked"}, ["data", "logic", "ui"])["label"]

    # A layer's span counts its own cells: one area with most of its lines in one layer stays local.
    assert label({("a", "ui"): 90, ("a", "logic"): 5, ("b", "data"): 5}) == "local"
    # One layer across 3 areas stays horizontal, even when one area's share is the larger.
    assert label({("a", "ui"): 80, ("a", "logic"): 15, ("b", "ui"): 3, ("c", "ui"): 2}) == "horizontal"
    assert label({}) is None  # a docs-only change has no line in the map
    # One area at 80% or more in one or two layers is local, not vertical: the span is part of that rule.
    two = commit({"src/data/c.ts": 40, "src/logic/c.ts": 60, "src/ui/a.ts": 31})
    assert two["label"] == "local" and two["shares"]["area"]["layers"] == 2 and two["shares"]["area"]["share"] >= 0.8, two
    one = commit({"src/logic/a.ts": 15})
    assert (one["label"], one["areas"], one["layers_touched"]) == ("local", 1, 1)
    # One layer across the areas stays horizontal, even when one of them holds 80%.
    flat = commit({"src/logic/a.ts": 300, "src/logic/b.ts": 5, "src/logic/c.ts": 41})
    assert flat["label"] == "horizontal" and flat["shares"]["area"]["share"] >= 0.8, flat
    # Cells add up to the changed lines in the map; a file two areas claim splits between them.
    assert sum(c["added"] + c["deleted"] for c in v["cells"]) == v["lines"]
    shared = commit({"src/ui/shared.ts": 20})
    assert {(c["area"], c["added"], c["deleted"]) for c in shared["cells"]} == {("b", 10, 0.5), ("c", 10, 0.5)}
    # Against the working tree, a new file not added yet is part of the change, as the check reads it.
    _write(root, {"src/ui/new.ts": "export const n = 1;\nexport const m = 2;\n"})
    area_file = root / "docs/capabilities/app.yaml"
    area_file.write_text(area_file.read_text().replace("src/ui/a.ts]", "src/ui/a.ts, src/ui/new.ts]"))
    wip = change_shape(root, changed_files(root, "HEAD"), check(root, None, graph_rules=False))
    assert [(c["area"], c["layer"], c["added"]) for c in wip["cells"]] == [("a", "ui", 2)]
    # Against a ref that tracks the same file, Git reads the untracked copy as deleted: only real edits count.
    _git(root, "add", "src/ui/new.ts")
    _git(root, "commit", "-q", "-m", "side")
    side = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    _git(root, "reset", "-q", "HEAD~1")
    assert "src/ui/new.ts" not in changed_files(root, side)["files"]
    _write(root, {"src/ui/new.ts": "export const n = 1;\nexport const m = 3;\n"})
    assert changed_files(root, side)["files"]["src/ui/new.ts"] == [1, 1]
    _git(root, "add", "src/ui/new.ts")  # staged, Git's own diff gives the same count
    assert changed_files(root, side)["files"]["src/ui/new.ts"] == [1, 1]
    _git(root, "reset", "-q", "--", "src/ui/new.ts")
    # A layer: the check rejects is named as a map error; its file reads as the globs' layer.
    area_file.write_text(area_file.read_text().replace("src/ui/new.ts]", "{path: src/ui/new.ts, layer: dta}]"))
    typo = change_shape(root, changed_files(root, "HEAD"), check(root, None, graph_rules=False))
    assert typo["map_errors"] == 1 and typo["cells"][0]["layer"] == "ui"
    (root / "src/ui/new.ts").unlink()
    _git(root, "checkout", "-q", "--", "docs/capabilities/app.yaml")
    # The CLI prints the same label, and its JSON is the same answer.
    with pytest.raises(SystemExit):
        main(["capabilities", "shape", str(root), "--base", "HEAD~6", "--head", "HEAD~5", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["label"] == "horizontal"
    with pytest.raises(SystemExit) as done:
        main(["capabilities", "shape", str(root), "--base", "HEAD~7", "--head", "HEAD~6"])
    assert done.value.code == 0 and ": vertical" in capsys.readouterr().out
    # With no [layers], the cells stay and the label says why it is missing.
    (root / "srcly.toml").write_text("")
    bare = change_shape(root, changed_files(root, "HEAD~7", "HEAD~6"), check(root, None, graph_rules=False))
    assert bare["label"] is None and bare["reason"].startswith("no layers yet") and bare["cells"]
    # Code a change deletes, with its claim, counts in the area and layer the base map gave it.
    _git(root, "checkout", "-q", "--", "srcly.toml")
    area_file.write_text(area_file.read_text().replace("src/logic/c.ts, src/ui/c.ts]", "src/logic/c.ts]"))
    _git(root, "rm", "-q", "src/ui/c.ts")
    _git(root, "commit", "-qam", "drop c's ui")
    with pytest.raises(SystemExit):
        main(["capabilities", "shape", str(root), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"])
    gone = json.loads(capsys.readouterr().out)
    assert [(c["area"], c["layer"], c["deleted"]) for c in gone["cells"]] == [("c", "ui", 20)]
    assert "src/ui/c.ts" not in gone["outside"]["unmapped"]["files"]


def test_serialized_shares_add_up(repo):
    _write(repo, {"src/three.ts": "".join(f"export const v{i} = {i};\n" for i in range(10))})
    area = repo / "docs/capabilities/collections.yaml"
    extra = "".join(
        f"\nthree-{i}:\n  title: T{i}\n  promise: P{i}.\n  implementation: [src/three.ts]\n  tests: [src/group.test.ts]\n" for i in range(3)
    )
    area.write_text(area.read_text() + extra)
    import json

    r = json.loads(json.dumps(check(repo, "base")))
    from fractions import Fraction

    roots = sum((Fraction(*n["loc"]["total_exact"]) for n in r["nodes"] if n["id"] in r["roots"]), Fraction(0))
    assert roots + r["loc"]["unclaimed"] == r["loc"]["eligible"]


def test_a_same_named_helper_does_not_stand_in_for_a_deleted_test(repo):
    test = repo / "src/group.test.ts"
    test.write_text(test.read_text().replace('describe("calendar"', 'test.step("calendar"'))
    r = check(repo, "base")
    assert "stale-pointer" in _rules(r, "error")
    assert [(d["rule"], d["node"]) for d in r["diagnostics"] if d["severity"] == "review"] == [("deleted-test", "calendar")]


def test_api_serves_the_snapshot_and_no_map(repo, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    body = client.get("/api/capabilities", params={"path": str(repo)}).json()
    assert body["status"] == "checked" and body["base"] is None and body["ok"]
    assert {n["id"] for n in body["nodes"]} == {"collections", "board", "calendar"}
    assert {n["id"]: n["how"] for n in body["nodes"]} == {"collections": None, "board": "Rows are grouped by the status property.", "calendar": None}
    plain = tmp_path / "plain"
    plain.mkdir()
    _git(plain, "init", "-q")
    assert client.get("/api/capabilities", params={"path": str(plain)}).json()["status"] == "no-map"
    # The quick answer the view reads first agrees with the full one.
    assert [client.get("/api/capabilities/present", params={"path": str(p)}).json()["map"] for p in (repo, plain)] == [True, False]


def test_test_lines_are_a_union_and_e2e_is_by_folder(repo):
    from app.services.capabilities.check import Tree, _test_evidence

    files = {"src/a.spec.ts": "x\ny", "e2e/b.spec.ts": "1\n2\n3\n"}
    head = Tree(set(files), files.get)
    suite = {"name": "s", "resolved": {"line": 1, "end_line": 3}}
    case = {"name": "c", "resolved": {"line": 2, "end_line": 2}}
    refs = [
        {"role": "tests", "path": "e2e/b.spec.ts", "resolves": True, "only": [suite, case]},
        {"role": "tests", "path": "src/a.spec.ts", "resolves": True},  # a unit test named .spec, no final newline
    ]
    assert _test_evidence(refs, head) == {"unit_lines": 2, "e2e_lines": 3}


def test_test_outline_keeps_nesting_and_never_guesses_a_dynamic_title():
    from app.services.capabilities.anchors import test_outline

    text = 'describe("tree", () => {\n  it("builds", () => {});\n  test.each([1])(`row ${1}`, () => {});\n  describe.skip("empty", () => { it("is empty", () => {}); });\n});\n// it("commented", () => {});\ntest("top", () => {});\n'
    rows = [(r["title"], r["suite"], r["depth"]) for r in test_outline(text)]
    assert rows == [("tree", True, 0), ("builds", False, 1), (None, False, 1), ("empty", True, 1), ("is empty", False, 2), ("top", False, 0)]


def test_changed_files_reads_the_working_tree_and_names_a_bad_base(repo):
    from app.services.capabilities.lenses import changed_files

    (repo / "src/Board.tsx").write_text("export function Board() {\n  return 2;\n}\nexport const x = 1;\n")
    out = changed_files(repo, "pr")
    assert out["status"] == "ok" and out["base"]["label"] == "main"
    assert out["files"] == {"src/Board.tsx": [2, 1]}
    bad = changed_files(repo, "no-such-ref")
    assert bad == {"status": "unavailable", "lens": "changed", "reason": "no-such-ref is not a commit in this repository"}


def test_history_follows_renames_applies_the_mailmap_and_drops_deleted_files(repo):
    from app.services.capabilities.lenses import history

    def commit(who: str, msg: str) -> None:
        _git(repo, "add", "-A")
        subprocess.run(["git", "-C", str(repo), "-c", f"user.name={who}", "-c", f"user.email={who.lower()}@old.example", "commit", "-q", "-m", msg], check=True)

    _write(repo, {"src/a.ts": "".join(f"export const a{i} = {i};\n" for i in range(20)), "src/gone.ts": "x\n"})
    commit("Ann", "add a")
    _git(repo, "mv", "src/a.ts", "src/b.ts")
    _write(repo, {"src/b.ts": (repo / "src/b.ts").read_text() + "export const b = 1;\n"})
    (repo / "src/gone.ts").unlink()
    commit("Bob", "move a to b")
    # An uncommitted move is followed too: the history lands on today's name.
    (repo / "src/b.ts").rename(repo / "src/c.ts")
    _write(repo, {".mailmap": "Ann Lee <ann@new.example> <ann@old.example>\n", "CODEOWNERS": "*.ts @team\nsrc/c.ts @ann\n"})
    r = history(repo, 30)
    assert r["status"] == "ok" and r["mailmap"]
    assert "src/a.ts" not in r["files"] and "src/gone.ts" not in r["files"] and "src/b.ts" not in r["files"]
    assert r["files"]["src/c.ts"] == [21, 0]  # 20 added by Ann, then 1 by Bob through the rename
    assert r["authors"]["src/c.ts"] == {"Ann Lee <ann@new.example>": 20, "Bob <bob@old.example>": 1}
    # CODEOWNERS: the last matching line wins.
    assert r["codeowners"]["owners"]["src/c.ts"] == ["@ann"] and r["codeowners"]["owners"]["src/group.ts"] == ["@team"]


def test_history_uses_disk_spelling_after_unstaged_case_only_renames(repo):
    from app.services.capabilities.lenses import history

    (repo / "src/Board.tsx").rename(repo / "src/board.tsx")
    (repo / "src").rename(repo / "Src")
    _write(repo, {"CODEOWNERS": "Src/board.tsx @board\n"})
    r = history(repo)
    assert "src/Board.tsx" not in r["files"]
    assert r["files"]["Src/board.tsx"] == [3, 0]
    assert r["authors"]["Src/board.tsx"] == {"T <t@example.com>": 3}
    assert r["codeowners"]["owners"]["Src/board.tsx"] == ["@board"]


def test_history_credits_a_merged_branch_and_follows_its_rename(repo, tmp_path):
    from app.services.capabilities.lenses import history

    def commit(who: str, msg: str, *extra: str) -> None:
        _git(repo, "add", "-A")
        subprocess.run(["git", "-C", str(repo), "-c", f"user.name={who}", "-c", f"user.email={who.split()[0].lower()}@x", "commit", "-q", "-m", msg, *extra], check=True)

    body = "".join(f"export const a{i} = {i};\n" for i in range(20))
    _write(repo, {"src/a.ts": body, "src/t\tab.ts": "export const t = 1;\n"})
    commit("Ann", "add a")
    _git(repo, "switch", "-q", "-c", "feat")
    _git(repo, "mv", "src/a.ts", "src/b.ts")
    _write(repo, {"src/b.ts": body + "export const b = 1;\n"})
    commit("Bob", "move a to b")
    _git(repo, "switch", "-q", "main")
    _write(repo, {"src/a.ts": "export const first = 0;\n" + body})  # main edits the file under its old name
    commit("Cara\tTab", "edit a")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Dan", "-c", "user.email=dan@x", "merge", "-q", "--no-ff", "-m", "merge feat", "feat"], check=True)
    r = history(repo, 30)
    assert set(r["files"]) >= {"src/b.ts", "src/t\tab.ts"} and "src/a.ts" not in r["files"]
    assert r["files"]["src/b.ts"] == [22, 0]  # Ann's 20, Cara's 1 under the old name, the branch's 1 through the merge
    # The merge's line goes to the branch author, not to Dan who merged; a tab in a name survives.
    assert r["authors"]["src/b.ts"] == {"Ann <ann@x>": 20, "Cara\tTab <cara@x>": 1, "Bob <bob@x>": 1}
    # Merged a second time, the branch's first commit still counts once.
    _git(repo, "switch", "-q", "feat")
    _write(repo, {"src/b.ts": (repo / "src/b.ts").read_text() + "export const c = 2;\n"})
    commit("Bob", "more b")
    _git(repo, "switch", "-q", "main")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Dan", "-c", "user.email=dan@x", "merge", "-q", "--no-ff", "-m", "merge feat again", "feat"], check=True)
    assert history(repo, 30)["authors"]["src/b.ts"]["Bob <bob@x>"] == 2
    # A new untracked file at a deleted path is another file: the deletion is not its history.
    (repo / "src/t\tab.ts").unlink()
    commit("Ann", "drop tab")
    _write(repo, {"src/t\tab.ts": "export const fresh = 1;\n"})
    assert "src/t\tab.ts" not in history(repo, 30)["files"]
    # Main renames a file while a branch edits it under the old name: the branch's edit lands on today's name.
    _write(repo, {"src/old.ts": body})
    commit("Ann", "add old")
    _git(repo, "switch", "-q", "-c", "side")
    _write(repo, {"src/old.ts": body + "export const side = 1;\n"})
    commit("Eve", "edit old")
    _git(repo, "switch", "-q", "main")
    _git(repo, "mv", "src/old.ts", "src/new.ts")
    commit("Ann", "rename old")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Dan", "-c", "user.email=dan@x", "merge", "-q", "--no-ff", "-m", "merge side", "side"], check=True)
    r = history(repo, 30)
    assert r["files"]["src/new.ts"] == [21, 0] and r["authors"]["src/new.ts"] == {"Ann <ann@x>": 20, "Eve <eve@x>": 1}
    # A branch of several commits counts each one, newest first, so the edits after its rename land on the new name.
    _write(repo, {"src/m.ts": body})
    commit("Ann", "add m")
    _git(repo, "switch", "-q", "-c", "two")
    _git(repo, "mv", "src/m.ts", "src/n.ts")
    _write(repo, {"src/n.ts": body + "export const n0 = 0;\n"})
    commit("Fay", "move m to n")
    for i in range(1, 9):
        _write(repo, {"src/n.ts": (repo / "src/n.ts").read_text() + f"export const n{i} = {i};\n"})
        commit("Fay", f"edit n {i}")
    _git(repo, "switch", "-q", "main")
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Dan", "-c", "user.email=dan@x", "merge", "-q", "--no-ff", "-m", "merge two", "two"], check=True)
    r = history(repo, 30)
    assert r["files"]["src/n.ts"] == [29, 0] and r["authors"]["src/n.ts"] == {"Ann <ann@x>": 20, "Fay <fay@x>": 9}
    # A shallow clone cannot say what its oldest commit changed, and a folder outside Git has no history.
    clone = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", str(clone)], check=True)
    assert history(clone, 30)["status"] == "unavailable"
    (tmp_path / "plain").mkdir()
    assert history(tmp_path / "plain", 30)["status"] == "unavailable"


def test_map_and_history_after_an_unstaged_case_only_rename(repo):
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    params = {"path": str(repo)}

    def snapshot():
        return client.get("/api/capabilities", params=params).json()

    assert snapshot()["ok"]
    (repo / "src/Board.tsx").rename(repo / "src/board.tsx")
    current = snapshot()
    fresh = check(repo, None)
    assert current["diagnostics"] == fresh["diagnostics"]
    assert [d["path"] for d in current["diagnostics"] if d["rule"] == "stale-pointer"] == ["src/Board.tsx"]
    history = client.get("/api/capabilities/history", params={**params, "days": 90}).json()
    assert "src/Board.tsx" not in history["authors"]
    assert history["authors"]["src/board.tsx"] == {"T <t@example.com>": 3}
    (repo / "src/board.tsx").rename(repo / "src/Board.tsx")
    assert snapshot()["ok"]
    # A file at the root cannot inherit history from a missing folder.
    (repo / "src").rename(repo.parent / "removed")
    (repo / "Board.tsx").write_text("export const other = 0;\n")
    assert "Board.tsx" not in client.get("/api/capabilities/history", params=params).json()["files"]


def test_the_map_endpoint_reuses_a_result_until_the_tree_changes(repo):
    from app.routers.capabilities import get_capabilities

    first = get_capabilities(str(repo))
    assert get_capabilities(str(repo)) == first
    # An edit to a tracked file, then a new untracked file: each one is a new tree.
    (repo / "src/Board.tsx").write_text("export function Board() {\n  return 1;\n}\nexport const more = 2;\n")
    second = get_capabilities(str(repo))
    assert second is not first and second["loc"]["eligible"] == first["loc"]["eligible"] + 1
    (repo / "src/new.ts").write_text("export const n = 1;\n")
    assert get_capabilities(str(repo))["loc"]["unclaimed"] == second["loc"]["unclaimed"] + 1
    # An ignored srcly.toml still changes the classes, so it is part of the key.
    _write(repo, {".gitignore": "srcly.toml\n"})
    third = get_capabilities(str(repo))
    _write(repo, {"srcly.toml": '[classes]\nconfig = ["src/new.ts"]\n'})
    assert get_capabilities(str(repo))["loc"]["unclaimed"] == third["loc"]["unclaimed"] - 1


def _cli(capsys, *argv: str) -> str:
    capsys.readouterr()
    main(list(argv))
    return capsys.readouterr().out


def _nodes(root: Path, base=None) -> dict:
    return {n["id"]: n for n in check(root, base)["nodes"]}


def test_report_has_a_capabilities_section_only_with_a_map(repo, tmp_path, capsys):
    _cli(capsys, "report", str(repo), "--out", str(tmp_path / "out"))
    report = (tmp_path / "out" / "report.md").read_text()
    result = check(repo, None)
    section = report.split("## Capabilities\n")[1].split("## Folders")[0]
    assert f"{result['loc']['claimed_pct']}% of the eligible code" in section
    sized = [n for n in result["nodes"] if n["tests"]["lines_per_100_loc"] is not None]
    weakest, tops = section.split("### Top finding per capability")
    rows = [line.split("`")[1] for line in weakest.splitlines() if line.startswith("| `")]
    assert rows == [n["id"] for n in sorted(sized, key=lambda n: n["tests"]["lines_per_100_loc"])]
    for n in sized:
        [row] = [line for line in tops.splitlines() if line.startswith(f"| `{n['id']}` |")]
        assert any(f"`{r['path']}`" in row for r in n["refs"] if r["role"] != "tests")

    (repo / "docs/capabilities/collections.yaml").unlink()
    _cli(capsys, "report", str(repo), "--out", str(tmp_path / "plain"))
    assert "## Capabilities" not in (tmp_path / "plain" / "report.md").read_text()


def test_explain_capability_matches_the_check(repo, capsys):
    node = _nodes(repo)["board"]
    out = json.loads(_cli(capsys, "explain", str(repo), "--capability", "board", "--format", "json"))
    assert (out["promise"], out["loc"], out["tests"]) == (node["promise"], node["loc"], node["tests"])
    assert out["files"] + out["test_files"] == node["refs"]
    claimed = {r["path"] for r in out["files"]}
    assert out["refactor_targets"] and {t["path"] for t in out["refactor_targets"]} <= claimed

    text = _cli(capsys, "explain", str(repo), "--capability", "board")
    assert f"{node['tests']['lines_per_100_loc']:g} test lines per 100 LOC" in text and node["promise"] in text
    with pytest.raises(SystemExit, match="Closest: board"):
        main(["explain", str(repo), "--capability", "bord"])


@pytest.mark.parametrize("command", ["compare", "changes"])
@pytest.mark.parametrize("committed", [False, True])
def test_compare_and_changes_list_the_touched_capabilities(repo, capsys, command, committed):
    _write(repo, {"src/Board.tsx": "export function Board() {\n  return 2;\n}\n"})
    test = repo / "src/group.test.ts"
    test.write_text(test.read_text().split('describe("calendar"')[0])
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("  tests:\n    - path: src/group.test.ts\n      only: [calendar]\n", ""))
    if committed:
        _git(repo, "commit", "-qam", "change")
        # An edit after the head commit: the block must read the head's map, not this one.
        area.write_text(area.read_text().replace("title: Board", "title: Not yet committed"))
    if command == "compare":
        argv = ["compare", "base", *(["HEAD"] if committed else []), "--repo", str(repo)]
    else:
        argv = ["changes", str(repo), "--window", "custom", "--base", "base", *(["--no-worktree"] if committed else [])]
    block = json.loads(_cli(capsys, *argv, "--json"))["capabilities"]
    text = _cli(capsys, *argv)

    if committed:
        _git(repo, "checkout", "-q", "--", ".")
    result = check(repo, "base")
    nodes = {n["id"]: n for n in result["nodes"]}
    rows = {r["id"]: r for r in block["touched"]}
    # Board's file changed; calendar changed no code but lost a linked test.
    assert set(rows) == {"board", "calendar"}
    for cid, row in rows.items():
        assert (row["title"], row["promise"]) == (nodes[cid]["title"], nodes[cid]["promise"])
        assert row["testLinesPer100Loc"] == nodes[cid]["tests"]["lines_per_100_loc"]
        assert [d["message"] for d in row["deletedTests"]] == [
            d["message"] for d in result["diagnostics"] if d["rule"] == "deleted-test" and d["node"] == cid
        ]
        assert nodes[cid]["promise"] in text
    assert rows["calendar"]["deletedTests"] and rows["calendar"]["changedShare"] == 0
    # One changed line (one added, one deleted) of Board.tsx, weighted by its part of board's allocation.
    board = {r["path"]: r["loc"] for r in nodes["board"]["refs"] if r["role"] != "tests"}
    expected = min(1, 2 / board["src/Board.tsx"]) * board["src/Board.tsx"] / nodes["board"]["loc"]["direct"]
    assert rows["board"]["changedShare"] == pytest.approx(expected, abs=1e-4)
    assert "## Capabilities touched" in text and "Review (`deleted-test`)" in text


def test_changes_and_compare_agree_on_a_reverse_range(repo, capsys):
    _write(repo, {"src/Board.tsx": "export function Board() {\n  return 2;\n}\n"})
    _git(repo, "commit", "-qam", "change")
    _git(repo, "branch", "-f", "base")
    _git(repo, "checkout", "-q", "HEAD~1")
    compared = json.loads(_cli(capsys, "compare", "base", "HEAD", "--repo", str(repo), "--json"))["capabilities"]
    assert [r["id"] for r in compared["touched"]] == ["board"]
    for mode in ("touched", "net"):
        argv = ["changes", str(repo), "--window", "custom", "--base", "base", "--mode", mode, "--no-worktree", "--json"]
        assert json.loads(_cli(capsys, *argv))["capabilities"] == compared

    # Diverged: the head gains its own commit, so neither side holds the other.
    _write(repo, {"src/legacy.ts": "export const old = 2;\n"})
    _git(repo, "commit", "-qam", "side")
    compared = json.loads(_cli(capsys, "compare", "base", "HEAD", "--repo", str(repo), "--json"))["capabilities"]
    assert [r["id"] for r in compared["touched"]] == ["board"]
    for mode in ("touched", "net"):
        argv = ["changes", str(repo), "--window", "custom", "--base", "base", "--mode", mode, "--no-worktree", "--json"]
        assert json.loads(_cli(capsys, *argv))["capabilities"] == compared


def test_a_committed_head_reads_no_untracked_file(repo, capsys):
    _write(repo, {"src/Board.tsx": "export function Board() {\n  return 2;\n}\n"})
    _git(repo, "commit", "-qam", "change")
    _git(repo, "config", "status.showUntrackedFiles", "no")
    argv = ["changes", str(repo), "--window", "custom", "--base", "base", "--no-worktree", "--json"]
    before = json.loads(_cli(capsys, *argv))["capabilities"]
    _write(repo, {"docs/capabilities/draft.yaml": "draft:\n  title: Draft\n  promise: P\n  entry: [src/Board.tsx]\n"})
    assert json.loads(_cli(capsys, *argv))["capabilities"] == before


def test_an_ignored_map_is_no_map_and_a_failing_check_keeps_the_output(repo, tmp_path, capsys, monkeypatch):
    from app.services.capabilities import facts

    def boom(*args, **kwargs):
        raise AssertionError("totals do not add up")

    monkeypatch.setattr(facts, "check", boom)
    block = json.loads(_cli(capsys, "compare", "base", "--repo", str(repo), "--json"))["capabilities"]
    assert block == {"status": "unavailable", "reason": "totals do not add up", "touched": []}
    _cli(capsys, "report", str(repo), "--out", str(tmp_path / "out"))
    assert "Not checked: totals do not add up" in (tmp_path / "out" / "report.md").read_text()

    monkeypatch.undo()
    _git(repo, "rm", "-q", "--cached", "docs/capabilities/collections.yaml")
    _write(repo, {".gitignore": "docs/capabilities/\n"})
    _cli(capsys, "report", str(repo), "--out", str(tmp_path / "ignored"))
    assert "## Capabilities" not in (tmp_path / "ignored" / "report.md").read_text()
    payload = json.loads(_cli(capsys, "compare", "base", "--repo", str(repo), "--json"))
    assert "capabilities" not in payload and "capabilities" not in payload["timings"]["phases"]
    monkeypatch.setattr(facts, "check", boom)  # no map: the check is never reached
    changes = json.loads(_cli(capsys, "changes", str(repo), "--window", "custom", "--base", "base", "--json"))
    assert "capabilities" not in changes


def test_a_scoped_changes_run_credits_no_file_moved_out_of_the_folder(repo, capsys):
    (repo / "lib").mkdir()
    _git(repo, "mv", "src/Board.tsx", "lib/Board.tsx")
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("src/Board.tsx", "lib/Board.tsx"))
    _git(repo, "commit", "-qam", "move")
    argv = ["--window", "custom", "--base", "base", "--no-worktree", "--json"]
    whole = json.loads(_cli(capsys, "changes", str(repo), *argv))["capabilities"]
    scoped = json.loads(_cli(capsys, "changes", str(repo / "src"), *argv))["capabilities"]
    assert [r["id"] for r in whole["touched"]] == ["board"] and scoped["touched"] == []


def test_code_in_a_checked_out_submodule_is_eligible_and_new_only_since_base(repo, tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    _git(lib, "init", "-q", "-b", "main")
    _git(lib, "config", "user.email", "t@example.com")
    _git(lib, "config", "user.name", "T")
    _write(lib, {"old.ts": "export const old = 1;\nexport const older = 2;\n"})
    _git(lib, "add", ".")
    _git(lib, "commit", "-q", "-m", "lib")
    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "nested")
    _git(repo, "commit", "-q", "-m", "submodule")
    _git(repo, "branch", "-f", "base")
    # A new file in the submodule's working tree; the parent lists only the gitlink.
    _write(repo, {"nested/new.ts": "export const a = 1;\nexport const b = 2;\nexport const c = 3;\nexport const d = 4;\nexport const e = 5;\n"})
    # A rename inside the submodule is not new code.
    _git(repo / "nested", "mv", "old.ts", "renamed.ts")
    r = check(repo, "base")
    assert [d["path"] for d in r["diagnostics"] if d["rule"] == "unclaimed-new-code"] == ["nested/new.ts"]
    assert {u["path"] for u in r["unclaimed"]} == {"src/legacy.ts", "nested/renamed.ts", "nested/new.ts"}
    # The map endpoint's cache key sees an edit inside a submodule that is already dirty,
    # also when the parent's status is told to ignore it.
    _git(repo, "config", "submodule.nested.ignore", "all")
    key = _tree_key(repo)
    (repo / "nested/new.ts").write_text("export const a = 2;\nexport const b = 2;\nexport const c = 3;\nexport const d = 4;\nexport const e = 5;\n")
    os.utime(repo / "nested/new.ts", ns=(1, 1))
    assert _tree_key(repo) != key
    _git(repo, "config", "--unset", "submodule.nested.ignore")
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("  entry: [src/Board.tsx]", "  entry: [src/Board.tsx, nested/new.ts]"))
    r = check(repo, "base")
    assert r["ok"], r["diagnostics"]
    # Moved to a newer commit, beside a second checkout of the same repo: only files added
    # in that commit or in the new checkout are new.
    _git(repo, "mv", "nested", "moved")
    area.write_text(area.read_text().replace("nested/new.ts", "moved/new.ts"))
    _write(repo, {"moved/added.ts": "export const added = 1;\n"})
    _git(repo / "moved", "add", "added.ts")
    _git(repo / "moved", "commit", "-q", "-m", "added")
    _git(repo, "add", "moved")
    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "other")
    r = check(repo, "base")
    assert sorted(d["path"] for d in r["diagnostics"] if d["rule"] == "unclaimed-new-code") == ["moved/added.ts", "other/old.ts"]
    # The parent's log holds none of their history: churn under them is unmeasured, not zero.
    from app.services.capabilities.lenses import history

    assert history(repo)["unmeasured"] == ["moved", "other"]


def test_edges_come_from_imports_and_a_label_needs_one(repo, monkeypatch):
    from app.services.capabilities.lenses import capability_edges

    _write(repo, {"src/Board.tsx": 'import { groupRows } from "./group";\nexport function Board() {\n  return groupRows([]);\n}\n'})
    area = AREA.replace("  entry: [src/Board.tsx]\n", "  entry: [src/Board.tsx]\n  uses:\n    calendar: Board rows share the date helpers.\n")
    area = area.replace("  promise: Arrange notes on a calendar.\n", "  promise: Arrange notes on a calendar.\n  uses:\n    board: Nothing flows this way.\n")
    _write(repo, {"docs/capabilities/collections.yaml": area})
    result = check(repo, None)
    edges = capability_edges(repo, result["nodes"])
    # Board.tsx imports group.ts, which board and calendar both claim: one edge to the other claimant, none to itself.
    assert edges["status"] == "ok" and edges["na"] == {}
    assert [(e["from"], e["to"], e["imports"]) for e in edges["edges"]] == [("board", "calendar", 1)]
    # File level, for a selected file: who imports it, and an empty list (read, none) for a file nobody imports.
    assert edges["importers"]["src/group.ts"] == ["src/Board.tsx", "src/group.test.ts"] and edges["importers"]["src/Board.tsx"] == []
    # An import through a barrel reaches the barrel too, though the capability edge goes to the defining file.
    _write(repo, {"src/index.ts": 'export { groupRows } from "./group";\n', "src/Board.tsx": 'import { groupRows } from "./index";\nexport function Board() {\n  return groupRows([]);\n}\n'})
    _write(repo, {"docs/capabilities/collections.yaml": area.replace("    - path: src/group.ts\n      only: [groupRows, Board.rank]", "    - src/index.ts\n    - path: src/group.ts\n      only: [groupRows, Board.rank]")})
    barrel = capability_edges(repo, check(repo, None)["nodes"])
    assert barrel["importers"]["src/index.ts"] == ["src/Board.tsx"] and "src/Board.tsx" in barrel["importers"]["src/group.ts"]
    # A test file listed as implementation is still a test: its imports add no use.
    _write(repo, {"docs/capabilities/collections.yaml": area.replace("      only: [groupRows, Board.rank]", "      only: [groupRows, Board.rank]\n    - src/group.test.ts", 1)})
    tested = capability_edges(repo, check(repo, None)["nodes"])
    assert [(e["from"], e["to"], e["imports"]) for e in tested["edges"]] == [("board", "calendar", 1)]
    # So does a Python package: for a name it re-exports, and for one of its submodules.
    _write(repo, {"pkg/__init__.py": "from pkg.impl import answer\n", "pkg/impl.py": "answer = 1\n", "uses_name.py": "from pkg import answer\n", "uses_sub.py": "from pkg import impl\n", "pkg/deep/__init__.py": "", "pkg/deep/nested.py": "value = 1\n", "uses_deep.py": "from pkg import deep\nvalue = deep.nested.value\n"})
    _write(repo, {"docs/capabilities/collections.yaml": area.replace("    - path: src/group.ts\n      only: [groupRows, Board.rank]", "    - pkg/__init__.py\n    - path: src/group.ts\n      only: [groupRows, Board.rank]")})
    assert capability_edges(repo, check(repo, None)["nodes"])["importers"]["pkg/__init__.py"] == ["uses_deep.py", "uses_name.py", "uses_sub.py"]
    unbacked = [d for d in result["diagnostics"] if d["rule"] == "unbacked-use"]
    assert [(d["node"], d["severity"]) for d in unbacked] == [("calendar", "warning")]
    assert next(n for n in result["nodes"] if n["id"] == "board")["uses"] == {"calendar": "Board rows share the date helpers."}
    # A file the parser cannot read is not read: no importer list (n/a), never an empty one.
    from app.services.deps import typescript_deps

    parse = typescript_deps.parse_ts_file
    monkeypatch.setattr(typescript_deps, "parse_ts_file", lambda f: (_ for _ in ()).throw(ValueError("bad bytes")) if f.name == "Board.tsx" else parse(f))
    _write(repo, {"src/Board.tsx": "export function Board() {}\n"})
    unread = capability_edges(repo, check(repo, None)["nodes"])
    assert "src/Board.tsx" not in unread["importers"] and "src/group.ts" in unread["importers"]



def test_links_cache_sees_an_ignored_tsconfig_edit(repo, monkeypatch, tmp_path):
    from app.services.capabilities import links

    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    alias = '{"compilerOptions": {"baseUrl": ".", "paths": {"@x": ["src/%s.ts"]}}}'
    _write(repo, {".gitignore": "tsconfig.json\n", "tsconfig.json": alias % "a", "src/a.ts": "export const v = 1;\n", "src/b.ts": "export const v = 2;\n", "src/main.ts": 'import { v } from "@x";\nexport const m = v;\n'})
    assert links.imports(repo)["src/main.ts"] == {"src/a.ts"}
    # Git ignores the config, so the scan fingerprint does not change; the saved links must not be reused.
    _write(repo, {"tsconfig.json": alias % "b"})
    assert links.imports(repo)["src/main.ts"] == {"src/b.ts"}


def test_links_cache_sees_a_resolver_input_created_or_edited_outside_the_scan(repo, monkeypatch, tmp_path):
    """#619: an ``extends`` target that did not exist yet, and an ignored ``package.json`` entry field."""
    from app.services.capabilities import links

    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    _write(repo, {
        ".gitignore": "base.json\npackages/lib/package.json\n",
        "tsconfig.json": '{"extends": "./base.json"}',
        "src/a.ts": "export const v = 1;\n",
        "src/main.ts": 'import { v } from "@x";\nimport { w } from "lib";\nexport const m = v + w;\n',
        "pnpm-workspace.yaml": "packages:\n  - packages/*\n",
        "packages/lib/package.json": '{"name": "lib", "module": "a.ts"}',
        "packages/lib/a.ts": "export const w = 1;\n",
        "packages/lib/b.ts": "export const w = 2;\n",
    })
    assert links.imports(repo)["src/main.ts"] == {"packages/lib/a.ts"}
    _write(repo, {"base.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@x": ["src/a.ts"]}}}'})
    assert links.imports(repo)["src/main.ts"] == {"src/a.ts", "packages/lib/a.ts"}
    _write(repo, {"packages/lib/package.json": '{"name": "lib", "module": "b.ts"}'})
    assert links.imports(repo)["src/main.ts"] == {"src/a.ts", "packages/lib/b.ts"}

def test_co_changes_lists_capabilities_per_commit(repo):
    from app.services.capabilities.lenses import co_changes

    result = check(repo, None)
    (repo / "src/Board.tsx").write_text("export function Board() {\n  return 2;\n}\n")
    _git(repo, "commit", "-qam", "board only")
    (repo / "src/group.ts").write_text(GROUP_TS + "export const z = 1;\n")
    (repo / "src/loose.ts").write_text("export const loose = 1;\n")
    _git(repo, "add", "src/loose.ts")
    _git(repo, "commit", "-qam", "shared helpers")
    # An unclaimed file in the same commit is listed with it, so it can show as a partner.
    out = co_changes(repo, result["nodes"], ["src/loose.ts"])
    assert out["status"] == "ok" and out["scanned"] == 3
    assert [c["unclaimed"] for c in out["commits"][:2]] == [["src/loose.ts"], []]
    # Newest first; group.ts is claimed by board and calendar, so both changed together.
    assert [(c["subject"], c["caps"]) for c in out["commits"][:2]] == [("shared helpers", ["board", "calendar"]), ("board only", ["board"])]


def test_co_changes_follows_a_rename_back(repo):
    from app.services.capabilities.lenses import co_changes

    # Board.tsx starts life as Old.tsx: commits to the old name still count for the board.
    _git(repo, "mv", "src/Board.tsx", "src/Old.tsx")
    _git(repo, "commit", "-qm", "old name")
    (repo / "src/Old.tsx").write_text("export function Board() {\n  return 3;\n}\n")
    _git(repo, "commit", "-qam", "edit under the old name")
    _git(repo, "mv", "src/Old.tsx", "src/Board.tsx")
    _git(repo, "commit", "-qm", "back to Board")
    out = co_changes(repo, check(repo, None)["nodes"])
    assert [c["subject"] for c in out["commits"] if "board" in c["caps"]][:3] == ["back to Board", "edit under the old name", "old name"]


def test_co_changes_does_not_hand_a_reused_path_the_old_files_history(repo):
    from app.services.capabilities.lenses import co_changes

    # The old Board.tsx gets a commit, is deleted, and an unrelated file is renamed into its path.
    (repo / "src/Board.tsx").write_text("export function Board() {\n  return 9;\n}\n")
    _git(repo, "commit", "-qam", "old board edit")
    _git(repo, "rm", "-q", "src/Board.tsx")
    _git(repo, "commit", "-qm", "delete old board")
    (repo / "src/Other.tsx").write_text("export function Board() {\n  return 'new';\n}\nexport const other = 1;\n")
    _git(repo, "add", "src/Other.tsx")
    _git(repo, "commit", "-qm", "add other")
    _git(repo, "mv", "src/Other.tsx", "src/Board.tsx")
    _git(repo, "commit", "-qm", "other becomes board")
    subjects = [c["subject"] for c in co_changes(repo, check(repo, None)["nodes"])["commits"] if "board" in c["caps"]]
    assert "old board edit" not in subjects and subjects[:2] == ["other becomes board", "add other"]


def test_co_changes_follows_an_uncommitted_rename(repo):
    from app.services.capabilities.lenses import co_changes

    (repo / "src/Board.tsx").write_text("export function Board() {\n  return 2;\n}\n")
    _git(repo, "commit", "-qam", "board edit")
    _git(repo, "mv", "src/Board.tsx", "src/Board2.tsx")
    _write(repo, {"docs/capabilities/collections.yaml": AREA.replace("src/Board.tsx", "src/Board2.tsx")})
    subjects = [c["subject"] for c in co_changes(repo, check(repo, None)["nodes"])["commits"] if "board" in c["caps"]]
    assert subjects[:1] == ["board edit"]

    # The same move done outside Git (no `git mv`): the history still follows, and the real index is untouched.
    _git(repo, "reset", "-q", "--hard")
    (repo / "src/Board.tsx").rename(repo / "src/Board3.tsx")
    _write(repo, {"docs/capabilities/collections.yaml": AREA.replace("src/Board.tsx", "src/Board3.tsx")})
    subjects = [c["subject"] for c in co_changes(repo, check(repo, None)["nodes"])["commits"] if "board" in c["caps"]]
    assert subjects[:1] == ["board edit"]
    assert "Board3" not in subprocess.run(["git", "-C", str(repo), "diff", "--cached", "--name-only"], capture_output=True, text=True).stdout




def test_claim_appends_unclaimed_files_and_keeps_the_rest_of_the_file(repo, capsys):
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text("# Collections area: keep this comment.\n" + area.read_text())
    _write(
        repo,
        {
            "src/lib/rank.ts": "export const rank = 1;\nexport const more = 2;\n",
            "src/lib/rank.test.ts": "import { rank } from './rank';\ntest('rank', () => expect(rank).toBe(1));\n",
            "src/lib/[id].tsx": "export const page = 1;\n",
        },
    )
    before = area.read_text()
    out = _cli(capsys, "capabilities", "claim", "board", "src/lib", "--tests", "src/lib", "--path", str(repo))
    assert "claimed 2 code files" in out and "linked 1 test files" in out
    after = area.read_text()
    # Only new lines: every old line is still there, in order.
    assert [l for l in after.splitlines() if l in before.splitlines()] == before.splitlines()
    assert "      only: [groupRows, Board.rank]\n    - src/lib/[id].tsx\n    - src/lib/rank.ts\n  tests:\n" in after
    board = _nodes(repo)["board"]
    assert [r["path"] for r in board["refs"] if r["role"] == "tests"] == ["src/group.test.ts", "src/lib/rank.test.ts"]
    assert check(repo, "base")["ok"]

    # Claimed files are skipped: a second claim, or one from another capability, adds nothing.
    out = _cli(capsys, "capabilities", "claim", "calendar", "src/lib", "--path", str(repo))
    assert "claimed 0 code files" in out and "skipped 2 files claimed elsewhere" in out and "nothing to add" in out
    assert area.read_text() == after


def test_suggest_places_a_file_by_its_imports_and_writes_on_request(repo, capsys):
    _write(repo, {"src/helper.ts": "export const h = 1;\n", "src/Board.tsx": "import { h } from './helper';\nexport function Board() {\n  return h;\n}\n"})
    out = _cli(capsys, "capabilities", "suggest", str(repo))
    assert "placed 1 of 2 unclaimed code files" in out
    assert "board:  # +1 files" in out and "- src/helper.ts  # 1 LOC; imported by 1 of its files (src/Board.tsx)" in out
    assert "src/legacy.ts" in out.split("No owner found")[1]
    data = json.loads(_cli(capsys, "capabilities", "suggest", str(repo), "--format", "json"))
    assert [(s["path"], s["owner"]) for s in data["suggestions"]] == [("src/helper.ts", "board")]

    _cli(capsys, "capabilities", "suggest", str(repo), "--write")
    assert "src/helper.ts" in [r["path"] for r in _nodes(repo)["board"]["refs"]]
    assert check(repo, "base")["ok"]



def test_suggest_reads_co_change_inside_a_checked_out_submodule(repo, tmp_path, capsys):
    # Two files of a submodule changed together twice, with no import between them (#600).
    lib = tmp_path / "lib"
    lib.mkdir()
    _git(lib, "init", "-q", "-b", "main")
    _git(lib, "config", "user.email", "t@example.com")
    _git(lib, "config", "user.name", "T")
    for i in range(2):
        _write(lib, {"a.ts": f"export const a = {i};\n", "new.ts": f"export const n = {i};\n"})
        _git(lib, "add", ".")
        _git(lib, "commit", "-q", "-m", f"lib {i}")
    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "nested")
    _git(repo, "commit", "-q", "-m", "submodule")
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("  entry: [src/Board.tsx]", "  entry: [src/Board.tsx, nested/a.ts]"))
    data = json.loads(_cli(capsys, "capabilities", "suggest", str(repo), "--format", "json"))
    picks = {s["path"]: s for s in data["suggestions"]}
    assert picks["nested/new.ts"]["owner"] == "board" and "changed with its files in 2 commits" in picks["nested/new.ts"]["reason"]


AUTHORING_AREA = """\
a:
  title: A
  promise: P
  entry: [src/a.ts]  # the route
  how: |-
    Steps:
    # a Markdown heading, not a comment
b:
  title: B
  promise: Q
  implementation:
    - src/b.ts
    # trailing comment of b
c:
  title: C
  promise: R
  how: |+
    Kept, with its blank line

"""


@pytest.mark.parametrize(
    "cid, role, crlf, expect",
    [
        ("a", "implementation", False, "    # a Markdown heading, not a comment\n  implementation:\n    - src/n.ts\nb:"),
        ("a", "entry", False, "  entry:  # the route\n    - src/a.ts\n    - src/n.ts\n  how:"),
        ("b", "implementation", False, "    - src/b.ts\n    - src/n.ts\n    # trailing comment of b\n"),
        ("b", "tests", True, "    - src/b.ts\r\n  tests:\r\n    - src/n.ts\r\n    # trailing comment of b\r\n"),
        # A keep (|+) scalar's trailing blank line stays inside it (#599).
        ("c", "implementation", False, "    Kept, with its blank line\n\n  implementation:\n    - src/n.ts\n"),
    ],
)
def test_add_paths_changes_only_the_list(tmp_path, cid, role, crlf, expect):
    from app.services.capabilities.authoring import _write

    text = AUTHORING_AREA.replace("\n", "\r\n") if crlf else AUTHORING_AREA
    (tmp_path / "docs/capabilities").mkdir(parents=True)
    area = tmp_path / "docs/capabilities/x.yaml"
    area.write_bytes(text.encode())
    _write(tmp_path, {"docs/capabilities/x.yaml": [(cid, role, ["src/n.ts"])]})
    after = area.read_bytes().decode()
    assert expect in after, after
    if crlf:
        assert "\n" not in after.replace("\r\n", "")
    doc = model.load({"docs/capabilities/x.yaml": after})
    assert not doc.diagnostics and doc.nodes["a"].how == "Steps:\n# a Markdown heading, not a comment"


def test_add_paths_refuses_what_it_cannot_edit_exactly(tmp_path):
    from app.services.capabilities.authoring import add_paths

    shared = "base: &paths\n  - src/a.ts\na:\n  title: A\n  promise: P\n  implementation: *paths\n"
    with pytest.raises(SystemExit, match="anchors"):
        add_paths(shared, "a", "implementation", ["src/n.ts"])
    commented = "a:\n  title: A\n  promise: P\n  entry: [src/a.ts,  # first\n    src/b.ts]\n"
    with pytest.raises(SystemExit, match="comments inside"):
        add_paths(commented, "a", "entry", ["src/n.ts"])
    before_bracket = "a:\n  title: A\n  promise: P\n  entry:  # why\n    [src/a.ts]\n"
    with pytest.raises(SystemExit, match="comments inside"):
        add_paths(before_bracket, "a", "entry", ["src/n.ts"])


def test_claim_reads_a_folder_from_the_root_or_from_here(repo, capsys, monkeypatch):
    from app.services.capabilities.authoring import _Map

    _write(repo, {"src/lib/rank.ts": "export const rank = 1;\n", "tools/src/x.ts": "export const x = 1;\n"})
    m = _Map(repo)
    monkeypatch.chdir(repo / "src")
    assert m.folder("lib") == "src/lib" and m.folder("./lib/") == "src/lib" and m.folder("src/lib") == "src/lib"
    monkeypatch.chdir(repo / "tools")
    with pytest.raises(SystemExit, match="could be src"):
        m.folder("src")  # src/ from the root, tools/src/ from here
    with pytest.raises(SystemExit, match="names no file"):
        m.folder("nowhere")


def test_suggest_settles_a_file_that_a_later_pick_also_imports(repo, capsys):
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text().replace("  promise: Arrange notes on a calendar.\n", "  promise: Arrange notes on a calendar.\n  entry: [src/Cal.tsx]\n"))
    _write(
        repo,
        {
            "src/x.ts": "export const x = 1;\n",
            "src/y.ts": "import { x } from './x';\nexport const y = x;\n",
            "src/Board.tsx": "import { x } from './x';\nexport function Board() {\n  return x;\n}\n",
            "src/Cal.tsx": "import { y } from './y';\nexport const Cal = y;\n",
        },
    )
    data = json.loads(_cli(capsys, "capabilities", "suggest", str(repo), "--format", "json"))
    owners = {s["path"]: s["owner"] for s in data["suggestions"]}
    # Round 1 gives x to board and y to calendar; then y (calendar) imports x too, so x moves up.
    assert owners == {"src/x.ts": "collections", "src/y.ts": "calendar"}
    # collections has no code and no test: proposed, but --write leaves it out rather than fail the check.
    # A README in its tests proves nothing, so it still blocks.
    (repo / "src/README.md").write_text("# notes\n")
    area.write_text(area.read_text().replace("  promise: Organize notes into collections.\n", "  promise: Organize notes into collections.\n  tests: [src/README.md]\n"))
    data = json.loads(_cli(capsys, "capabilities", "suggest", str(repo), "--format", "json"))
    assert data["blocked"] and data["blocked"][0]["owner"] == "collections"
    out = _cli(capsys, "capabilities", "suggest", str(repo), "--write")
    assert "Left out, because each needs a test first: collections." in out
    nodes = _nodes(repo)
    assert "src/y.ts" in [r["path"] for r in nodes["calendar"]["refs"]]
    # Planned again without collections, x goes to one of the capabilities that import it.
    assert "src/x.ts" in [r["path"] for c in ("board", "calendar") for r in nodes[c]["refs"]]
    assert check(repo, None)["ok"]


def test_claim_will_not_leave_a_node_without_a_test(repo, capsys):
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text() + "\nagenda:\n  title: Agenda\n  promise: P.\n")
    before = area.read_text()
    with pytest.raises(SystemExit, match="would fail missing-test"):
        _cli(capsys, "capabilities", "claim", "agenda", "src/legacy.ts", "--path", str(repo))
    assert area.read_text() == before
    (repo / "src/legacy.test.ts").write_text("import { old } from './legacy';\ntest('old', () => expect(old).toBe(1));\n")
    _cli(capsys, "capabilities", "claim", "agenda", "src/legacy.ts", "--tests", "src/legacy.test.ts", "--path", str(repo))
    assert check(repo, None)["ok"]


def test_a_refused_area_edit_leaves_every_area_unchanged(tmp_path):
    from app.services.capabilities.authoring import _write

    (tmp_path / "docs/capabilities").mkdir(parents=True)
    good = "a:\n  title: A\n  promise: P\n  entry: [src/a.ts]\n"
    bad = "base: &p\n  - src/b.ts\nb:\n  title: B\n  promise: Q\n  entry: *p\n"
    (tmp_path / "docs/capabilities/a.yaml").write_text(good)
    (tmp_path / "docs/capabilities/b.yaml").write_text(bad)
    with pytest.raises(SystemExit):
        _write(tmp_path, {"docs/capabilities/a.yaml": [("a", "entry", ["src/n.ts"])], "docs/capabilities/b.yaml": [("b", "entry", ["src/n.ts"])]})
    assert (tmp_path / "docs/capabilities/a.yaml").read_text() == good


def test_claim_will_not_link_tests_to_an_untested_node(repo, capsys):
    area = repo / "docs/capabilities/collections.yaml"
    area.write_text(area.read_text() + "\nagenda:\n  title: Agenda\n  promise: P.\n  entry: [src/legacy.ts]\n  state: untested\n  reason: Manual.\n")
    before = area.read_text()
    with pytest.raises(SystemExit, match="remove the state"):
        _cli(capsys, "capabilities", "claim", "agenda", "src", "--tests", "src", "--path", str(repo))
    assert area.read_text() == before


def test_suggest_drops_a_pick_whose_only_evidence_became_plumbing(repo, capsys):
    (repo / "docs/capabilities/other.yaml").write_text(
        "r1:\n  title: R1\n  promise: P.\n  entry: [src/a1.ts]\n  tests: [src/group.test.ts]\n"
        "r2:\n  title: R2\n  promise: Q.\n  entry: [src/a2.ts]\n  tests: [src/group.test.ts]\n"
    )
    _write(
        repo,
        {
            "src/a1.ts": "export const a1 = 1;\n",
            "src/a2.ts": "export const a2 = 1;\n",
            "src/h.ts": "import { o } from './o';\nexport const h = o;\n",
            "src/o.ts": "export const o = 1;\n",
            "src/u1.ts": "import { a1 } from './a1';\nimport { h } from './h';\nexport const u1 = a1 + h;\n",
            "src/u2.ts": "import { a2 } from './a2';\nimport { h } from './h';\nexport const u2 = a2 + h;\n",
            "src/Board.tsx": "import { h } from './h';\nexport function Board() {\n  return h;\n}\n",
        },
    )
    data = json.loads(_cli(capsys, "capabilities", "suggest", str(repo), "--format", "json"))
    # Round 1 gives h to board, so round 2 gives o (which only h imports) to board too. Then u1 (r1)
    # and u2 (r2) import h as well: h is plumbing, and o has nothing left to stand on.
    assert {s["path"]: s["owner"] for s in data["suggestions"]} == {"src/u1.ts": "r1", "src/u2.ts": "r2"}
    assert [x["path"] for x in data["shared"]] == ["src/h.ts"]
    assert "src/o.ts" in data["unplaced"]["paths"]
def test_map_quality_warns_and_lists_the_next_fixes(repo, monkeypatch):
    from app.services.capabilities import quality
    from app.services.capabilities.check import render

    monkeypatch.setattr(quality, "LEAF_LOC", 9)  # board allocates 10.5 LOC, calendar 7.5
    _write(
        repo,
        {
            "src/misc.ts": "export const misc = 1;\n",
            "src/misc.test.ts": "import { misc } from './misc';\ntest('misc', () => expect(misc).toBe(1));\n",
            "e2e/board.spec.ts": "test('board', () => {});\n",
            # A test that imports the claimed entry, which re-exports from a file nobody claims.
            "src/api.ts": "export { run } from './impl';\n",
            "src/impl.ts": "export function run() {\n  return 1;\n}\n",
            "src/api.test.ts": "import { run } from './api';\ntest('run', () => expect(run()).toBe(1));\n",
            "src/bare.test.ts": "test('nothing imported', () => {});\n",
            # Another importer of the barrel's implementation: api.test.ts never imports it (#601).
            "src/worker.ts": "import { run } from './impl';\nexport const w = run();\n",
        },
    )
    area = repo / "docs/capabilities/collections.yaml"
    text = area.read_text()
    text = text.replace("      only: [groupRows]\n", "      only: [groupRows]\n    - src/misc.test.ts\n    - e2e/board.spec.ts\n")
    text = text.replace("  entry: [src/Board.tsx]\n", "  entry: [src/Board.tsx, src/legacy.ts]\n")
    text = text.replace("  promise: Arrange notes on a calendar.\n", "  promise: Arrange notes on a calendar, e.g. by week. Drag to move. Undo puts it back.\n  entry: [src/legacy.ts]\n")
    text += "\napi:\n  title: API\n  promise: Run it.\n  entry: [src/api.ts]\n  tests: [src/api.test.ts, src/bare.test.ts]\n"
    text += "\nworker:\n  title: Worker\n  promise: Work.\n  entry: [src/worker.ts]\n  tests: [src/api.test.ts]\n"
    area.write_text(text)
    r = check(repo, None)  # src/misc.ts stays unclaimed: the test borrows it
    assert r["ok"], r["diagnostics"]
    found = sorted((d["rule"], d.get("node"), d.get("path")) for d in r["diagnostics"] if d["rule"] in quality.RULES)
    assert found == [
        ("long-promise", "calendar", None),
        ("oversized-leaf", "board", None),
        ("shared-file", "board", "src/legacy.ts"),  # group.ts is shared too, but each claim names its parts
        ("unrelated-test", "board", "src/misc.test.ts"),  # group.test.ts imports its code; e2e is left out
        ("unrelated-test", "worker", "src/api.test.ts"),  # it imports api.ts, not worker.ts
    ]
    assert "3 sentences" in next(d["message"] for d in r["diagnostics"] if d["rule"] == "long-promise")
    nodes = {n["id"]: n for n in r["nodes"]}
    assert nodes["board"]["quality"] == {"issues": 3, "rules": ["oversized-leaf", "shared-file", "unrelated-test"]}
    assert nodes["collections"]["quality"] == {"issues": 0, "rules": []}
    assert [f["rule"] for f in r["next_fixes"]] == [*quality.RULES, "unrelated-test"]
    assert "Next fixes for the map (5 of 5 warnings):\n  1. [unrelated-test] board: tests: src/misc.test.ts" in render(r)


@pytest.mark.parametrize(
    "promise, count",
    [
        ("Open it. iOS shows the count. Close it.", 3),
        ("Show \u201cDone.\u201d Drag a note. Save it.", 3),
        ("Arrange notes, e.g. by week. Drag to move.", 2),
        ("Version 1.2 is here.", 1),
        ("Open it. Share it with Dr. Jones.", 2),
        ("Export to PDF, CSV, etc. Open it. Save it.", 3),
        ("Export to PDF, CSV, etc. and share it.", 1),
    ],
)
def test_promise_sentences(promise, count):
    from app.services.capabilities.quality import sentences

    assert sentences(promise) == count




@pytest.mark.parametrize(
    "rel, text, want",
    [
        ("a.py", '#!/usr/bin/env python\n# coding: utf-8\n"""\nStatus endpoints for the provider. More.\n\nDetails."""\n', "Status endpoints for the provider."),
        ("b.py", 'from __future__ import annotations\n"""Not a docstring."""\n', None),
        ("bytes.py", 'b"""Bytes are no docstring."""\n', None),
        ("paren.py", '("""Parenthesized is one."""\n)\n', "Parenthesized is one."),
        ("adjacent.py", '"Two " "parts."\n', "Two parts."),
        ("bom.py", '\ufeff"""After a BOM."""\n'.encode("utf-8"), "After a BOM."),
        ("latin.py", '# -*- coding: latin-1 -*-\n"""Un café."""\n'.encode("latin-1"), "Un café."),
        ("pragma.ts", "// @ts-nocheck\n// Builds the board.\nexport {};\n", "Builds the board."),
        ("copyright.ts", "// Copyright 2024 X\n// Builds the board.\nexport {};\n", "Builds the board."),
        ("refresh.tsx", "// @refresh reload\nimport x from 'y';\n", None),
        ("c.ts", "/**\n * Groups rows by status, e.g. open vs done. Second.\n * @param x rows\n */\nexport const a = 1;\n", "Groups rows by status, e.g. open vs done."),
        ("d.ts", '// @ts-nocheck\n/* eslint-disable */\n// Board view for the collection\n// page.\nimport x from "y";\n', "Board view for the collection page."),
        ("e.tsx", "/** @jsxImportSource solid-js */\nexport const a = 1;\n", None),
        ("f.ts", 'import x from "y";\n// A comment after code is not the description.\n', None),
        ("g.ts", "/*!\n * Copyright 2024 X\n */\n/** @file Reads the cache. */\n", "Reads the cache."),
    ],
)
def test_description_is_the_files_own_first_sentence(rel, text, want):
    from app.services.capabilities.describe import description

    assert description(text, rel) == want


def test_check_carries_descriptions_and_their_share(repo, capsys):
    (repo / "src/group.ts").write_text("/** Groups rows for the board. */\n" + GROUP_TS)
    r = check(repo, None)
    board = next(n for n in r["nodes"] if n["id"] == "board")
    by_path = {ref["path"]: ref for ref in board["refs"]}
    assert by_path["src/group.ts"]["description"] == "Groups rows for the board."
    assert "description" not in by_path["src/Board.tsx"]  # none stated: nothing, never a placeholder
    assert board["descriptions"] == {"files": 2, "described": 1, "summarized": 0, "stale": 0}
    assert r["descriptions"]["described"] == 1
    with pytest.raises(SystemExit):
        main(["capabilities", "check", str(repo), "--no-base"])
    assert "described 1/2" in capsys.readouterr().out


def test_describe_packs_files_without_a_description_and_marks_edited_summaries_stale(repo, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    (repo / "src/group.ts").write_text("/** Groups rows for the board. */\n" + GROUP_TS)
    with pytest.raises(SystemExit) as done:
        main(["describe", str(repo), "--capability", "board"])
    pack = capsys.readouterr().out
    assert done.value.code == 0
    assert "## src/Board.tsx" in pack and "## src/group.ts" not in pack  # a file's own description needs no summary
    assert f"`srcly describe {repo.resolve()} --apply <answers.json>`" in pack  # this repo, not the current folder
    board_hash = pack.split("## src/Board.tsx", 1)[1].split("`")[1]

    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps([{"path": "src/Board.tsx", "hash": board_hash, "summary": "  The board\nview. "}]))
    with pytest.raises(SystemExit) as done:
        main(["describe", str(repo), "--apply", str(answers)])
    assert done.value.code == 0
    assert not (repo / ".srcly").exists() and not any("summar" in p for p in os.listdir(repo))  # nothing in the repo

    def board_ref():
        node = next(n for n in check(repo, None)["nodes"] if n["id"] == "board")
        return next(r for r in node["refs"] if r["path"] == "src/Board.tsx"), node["descriptions"]

    ref, share = board_ref()
    assert ref["summary"] == {"text": "The board view.", "generated": True, "stale": False}
    assert share == {"files": 2, "described": 1, "summarized": 1, "stale": 0}
    with pytest.raises(SystemExit):
        main(["describe", str(repo), "--capability", "board"])
    assert "## src/Board.tsx" not in capsys.readouterr().out  # a current summary is not asked for again

    (repo / "src/Board.tsx").write_text("export function Board() {\n  return 2;\n}\n")
    ref, share = board_ref()
    assert ref["summary"]["stale"] is True and share["stale"] == 1
    with pytest.raises(SystemExit):
        main(["describe", str(repo), "--capability", "board"])
    assert "## src/Board.tsx" in capsys.readouterr().out  # a stale one is asked for again

    # A file that states its own description wins over a stored summary.
    (repo / "src/Board.tsx").write_text("// The board.\nexport function Board() {}\n")
    ref, _ = board_ref()
    assert ref["description"] == "The board." and "summary" not in ref


def test_describe_apply_names_bad_answers(repo, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    answers = tmp_path / "answers.json"
    (tmp_path / "secret.ts").write_text("// private\n")
    (repo / "src/link.ts").symlink_to(tmp_path / "secret.ts")
    answers.write_text(
        json.dumps(
            [
                {"path": "../outside.ts", "summary": "x", "hash": "0" * 64},
                {"path": "src/link.ts", "summary": "x", "hash": "0" * 64},  # resolves outside the repo
                {"path": "src/Board.tsx", "summary": "", "hash": "0" * 64},
                {"path": "src/group.ts", "summary": "No hash: it could vouch for text the agent never read."},
                {"path": str(repo / "src/legacy.ts"), "summary": "Absolute.", "hash": "0" * 64},
                {"path": "src/./legacy.ts", "summary": "Redundant.", "hash": "0" * 64},
                {"path": "src/LEGACY.ts", "summary": "Wrong case.", "hash": "0" * 64},
                {"path": "src/legacy.ts", "summary": "Old values.", "hash": "0" * 64},
            ]
        )
    )
    with pytest.raises(SystemExit) as done:
        main(["describe", str(repo), "--apply", str(answers)])
    out = capsys.readouterr().out
    assert done.value.code == 1
    assert "Stored 1 summaries" in out and "1 already stale" in out
    assert "../outside.ts: not a file" in out and "src/link.ts: not a file" in out
    assert "src/Board.tsx: the summary is empty" in out and "src/group.ts: copy the file's hash" in out


def test_a_pack_never_carries_text_from_outside_the_repo(repo, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    (tmp_path / "secret.ts").write_text("export const token = 'PRIVATE';\n")
    (repo / "src/Board.tsx").unlink()
    (repo / "src/Board.tsx").symlink_to(tmp_path / "secret.ts")
    with pytest.raises(SystemExit):
        main(["describe", str(repo)])
    assert "PRIVATE" not in capsys.readouterr().out


def test_the_hash_is_of_the_bytes(repo, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    board = repo / "src/Board.tsx"
    board.write_bytes(b"export const s = 'caf\xe9';\n")  # Latin-1: not UTF-8
    with pytest.raises(SystemExit):
        main(["describe", str(repo), "--capability", "board"])
    digest = capsys.readouterr().out.split("## src/Board.tsx", 1)[1].split("`")[1]
    answers = tmp_path / "a.json"
    answers.write_text(json.dumps([{"path": "src/Board.tsx", "hash": digest, "summary": "A string."}]))
    with pytest.raises(SystemExit):
        main(["describe", str(repo), "--apply", str(answers)])
    stale = lambda: next(r for n in check(repo, None)["nodes"] if n["id"] == "board" for r in n["refs"] if r["path"] == "src/Board.tsx")["summary"]["stale"]
    assert stale() is False
    board.write_bytes(b"export const s = 'caf\xe8';\n")  # decodes to the same replacement text
    assert stale() is True


def test_the_map_endpoint_reads_summary_freshness_on_every_request(repo, tmp_path, monkeypatch):
    from app.routers.capabilities import get_capabilities
    from app.services.capabilities import summaries

    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    board = lambda r: next(x for n in r["nodes"] if n["id"] == "board" for x in n["refs"] if x["path"] == "src/Board.tsx")
    assert "summary" not in board(get_capabilities(str(repo)))
    digest = summaries.content_hash((repo / "src/Board.tsx").read_bytes())
    summaries.apply(repo, [{"path": "src/Board.tsx", "hash": digest, "summary": "The board."}])
    assert board(get_capabilities(str(repo)))["summary"]["stale"] is False  # an apply shows without a tree change
    # An edit Git does not report (here: assume-unchanged; in use, a line-ending change) still makes it stale.
    _git(repo, "update-index", "--assume-unchanged", "src/Board.tsx")
    (repo / "src/Board.tsx").write_bytes((repo / "src/Board.tsx").read_bytes().replace(b"\n", b"\r\n"))
    r = get_capabilities(str(repo))
    assert board(r)["summary"]["stale"] is True
    assert next(n for n in r["nodes"] if n["id"] == "board")["descriptions"]["stale"] == 1


@pytest.mark.parametrize("windows", [False, True], ids=["flock", "no-fcntl-windows-path"])
def test_two_applies_at_once_keep_both_answers(repo, tmp_path, monkeypatch, windows):
    import threading

    from app.services.capabilities import summaries

    if windows:  # #612: no fcntl, as on Windows. A lock file stands in.
        monkeypatch.setattr(summaries, "fcntl", None)
    monkeypatch.setenv("SRCLY_CACHE_DIR", str(tmp_path / "cache"))
    real_load = summaries.load
    both_loaded = threading.Barrier(2, timeout=2)

    def slow_load(root):
        out = real_load(root)
        try:
            both_loaded.wait()  # without the lock, both writers read the empty store before either saves
        except threading.BrokenBarrierError:
            pass
        return out

    monkeypatch.setattr(summaries, "load", slow_load)
    runs = [
        threading.Thread(target=summaries.apply, args=(repo, [{"path": p, "hash": "0" * 64, "summary": p}]))
        for p in ("src/Board.tsx", "src/legacy.ts")
    ]
    for t in runs:
        t.start()
    for t in runs:
        t.join()
    monkeypatch.setattr(summaries, "load", real_load)
    assert set(summaries.load(repo)) == {"src/Board.tsx", "src/legacy.ts"}


GUIDE = """\
title: How grouping works
intro: Rows become groups, then the board ranks them.
sections:
  - title: Grouping rows
    text: groupRows trims each row.
    capabilities: [board]
  - title: Moving dates
    text: The calendar moves a date by a day.
    code:
      - path: src/group.ts
        only: [moveDate]
      - src/group.test.ts
"""


def test_a_guide_resolves_into_the_map_in_its_own_order(repo, capsys):
    before = check(repo, None)
    _write(repo, {"docs/capabilities/guides/grouping.yaml": GUIDE})
    r = check(repo, None)
    assert r["ok"], r["diagnostics"]
    (g,) = r["guides"]
    assert [s["title"] for s in g["sections"]] == ["Grouping rows", "Moving dates"]
    assert g["sections"][0]["nodes"] == ["board"]
    # `only: [moveDate]` lights the capability that claims moveDate, not every claimant of the file.
    assert g["sections"][1]["nodes"] == ["calendar"]
    # A guide owns no coverage: the sizes are the same with it as without it.
    assert r["loc"] == before["loc"] and [n["loc"] for n in r["nodes"]] == [n["loc"] for n in before["nodes"]]


def test_check_reports_a_guide_reference_that_no_longer_resolves(repo):
    _write(repo, {"docs/capabilities/guides/grouping.yaml": GUIDE.replace("[board]", "[bord]").replace("[moveDate]", "[shiftDate]")})
    (repo / "src/group.test.ts").unlink()
    r = check(repo, None)
    stale = [d for d in r["diagnostics"] if d["rule"] == "stale-guide-ref"]
    assert not r["ok"] and all(d["severity"] == "error" and d["file"] == "docs/capabilities/guides/grouping.yaml" for d in stale)
    msgs = " | ".join(d["message"] for d in stale)
    assert "capability 'bord' is not in the map" in msgs and "'shiftDate' matches nothing" in msgs and "src/group.test.ts is not a file" in msgs
    assert any(d.get("suggestion") == "did you mean 'board'?" for d in stale)


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("title: T\nsections: []\n", "sections must be a non-empty list"),
        ("title: T\nsections:\n  - title: S\n    text: x\n", "name capabilities, code, or both"),
        ("title: T\nsections:\n  - title: S\n    text: x\n    code: [{path: a.ts}]\n", "a map needs only:"),
        ("title: T\nextra: 1\nsections:\n  - title: S\n    text: x\n    capabilities: [a]\n", "unknown field 'extra'"),
    ],
)
def test_invalid_guides(text, fragment):
    _, diags = model.load_guides({"docs/capabilities/guides/g.yaml": text})
    assert any(fragment in d.message for d in diags), [d.message for d in diags]


def test_guides_are_checked_without_a_map(repo):
    (repo / "docs/capabilities/collections.yaml").unlink()
    _write(repo, {"docs/capabilities/guides/grouping.yaml": GUIDE})
    r = check(repo, None)
    assert r["status"] == "no-map" and not r["ok"]
    assert [s["title"] for s in r["guides"][0]["sections"]] == ["Grouping rows", "Moving dates"]
    assert [d["message"].split(": ", 1)[1] for d in r["diagnostics"] if d["rule"] == "stale-guide-ref"] == ["capability 'board' is not in the map"]


def test_guide_files_and_title_anchors_stay_in_bounds(repo, tmp_path):
    (tmp_path / "secret.yaml").write_text("title: PRIVATE\nsections: [PRIVATE]\n")
    (repo / "docs/capabilities/guides").mkdir(parents=True)
    (repo / "docs/capabilities/guides/leak.yaml").symlink_to(tmp_path / "secret.yaml")
    # A text fixture holding a test call is not a test file: its "title" is no anchor.
    _write(repo, {"src/example.test.txt": 'it("trims", () => 1);\n', "docs/capabilities/guides/g.yaml": "title: T\nsections:\n  - title: S\n    text: x\n    code:\n      - path: src/example.test.txt\n        only: [trims]\n"})
    r = check(repo, None)
    assert "PRIVATE" not in json.dumps(r)
    assert any(d["file"].endswith("leak.yaml") and "outside the repository" in d["message"] for d in r["diagnostics"])
    assert any(d["rule"] == "stale-guide-ref" and "'trims' matches nothing" in d["message"] for d in r["diagnostics"])


def test_area_files_and_their_anchors_stay_in_the_repo(repo, tmp_path):
    (tmp_path / "secret.yaml").write_text("leak:\n  title: PRIVATE\n  promise: PRIVATE\n")
    (repo / "docs/capabilities/leak.yaml").symlink_to(tmp_path / "secret.yaml")
    (tmp_path / "ext.ts").write_text("export function secretName() {}\n")
    (repo / "src/ext.ts").symlink_to(tmp_path / "ext.ts")
    _write(repo, {"docs/capabilities/ext.yaml": "ext:\n  title: Ext\n  promise: p\n  implementation:\n    - path: src/ext.ts\n      only: [secretName]\n"})
    r = check(repo, None)
    assert "PRIVATE" not in json.dumps(r)
    assert any(d.get("file", "").endswith("leak.yaml") and "outside the repository" in d["message"] for d in r["diagnostics"])
    (ref,) = next(n for n in r["nodes"] if n["id"] == "ext")["refs"]
    assert ref["only"] == [{"name": "secretName", "resolved": None, "candidates": []}]
    # The web map adds test outlines after the check, through the same reader.
    from app.routers.capabilities import get_capabilities

    (tmp_path / "ext.test.ts").write_text('it("PRIVATE title", () => 1);\n')
    (repo / "src/ext.test.ts").symlink_to(tmp_path / "ext.test.ts")
    _write(repo, {"docs/capabilities/ext.yaml": "ext:\n  title: Ext\n  promise: p\n  tests: [src/ext.test.ts]\n"})
    assert "PRIVATE" not in json.dumps(get_capabilities(str(repo)))


def test_a_guide_anchor_outside_the_repo_is_never_parsed(repo, tmp_path, monkeypatch):
    from app.services.capabilities import anchors as anchor_mod

    (tmp_path / "ext.ts").write_text('export function secretName() {}\nit("secret title", () => 1);\n')
    (repo / "src/ext.test.ts").symlink_to(tmp_path / "ext.ts")
    guide = "title: T\nsections:\n  - title: S\n    text: x\n    code:\n      - path: src/ext.test.ts\n        only: [secretName, secret title]\n"
    _write(repo, {"docs/capabilities/guides/g.yaml": guide})
    parsed = []
    real_decls, real_titles = anchor_mod.declarations, anchor_mod.test_titles
    monkeypatch.setattr(anchor_mod, "declarations", lambda root, rels: parsed.extend(rels) or real_decls(root, rels))
    monkeypatch.setattr(anchor_mod, "test_titles", lambda text, rel="x.ts": parsed.append(rel) or real_titles(text, rel))
    for _ in ("map", "no map"):
        r = check(repo, None)
        (ref,) = r["guides"][0]["sections"][0]["code"]
        assert ref["outside"] and not ref["resolves"] and "only" not in ref
        assert any("src/ext.test.ts resolves outside the repository" in d["message"] for d in r["diagnostics"])
        assert "src/ext.test.ts" not in parsed
        (repo / "docs/capabilities/collections.yaml").unlink(missing_ok=True)
def test_claim_a_declaration_writes_only_and_keeps_every_other_line(repo, capsys):
    from app.services.capabilities.authoring import add_names, file_declarations

    area = repo / "docs/capabilities/collections.yaml"
    before = area.read_text()
    out = _cli(capsys, "capabilities", "claim", "calendar", "src/group.ts::Board.rank", "--path", str(repo))
    assert "+ Board.rank" in out and "also claimed by: board" in out
    after = area.read_text()
    # One line changed: the flow list grew by the name.
    assert [l for l in after.splitlines() if l not in before.splitlines()] == ["      only: [moveDate, Board.rank]"]
    assert check(repo, None)["ok"]
    decls = {d["name"]: d["claimed_by"] for d in file_declarations(repo, "src/group.ts")["declarations"]}
    assert decls["Board.rank"] == ["board", "calendar"] and decls["moveDate"] == ["calendar"]
    # A file the node does not claim yet gets a new {path, only} item.
    _write(repo, {"src/extra.ts": "export function a() {\n  return 1;\n}\n\nexport function b() {\n  return 2;\n}\n"})
    _cli(capsys, "capabilities", "claim", "calendar", "src/extra.ts::b", "--path", str(repo))
    node = {n["id"]: n for n in check(repo, None)["nodes"]}["calendar"]
    assert [(r["path"], [a["name"] for a in r.get("only", [])]) for r in node["refs"] if r["role"] == "implementation"] == [("src/group.ts", ["moveDate", "Board.rank"]), ("src/extra.ts", ["b"])]
    # A name that is no declaration, or one the node claims whole, writes nothing.
    snapshot = area.read_text()
    with pytest.raises(SystemExit, match="matches 0 declarations"):
        main(["capabilities", "claim", "calendar", "src/extra.ts::c", "--path", str(repo)])
    assert area.read_text() == snapshot
    # A block only: list grows by a line at its own indent.
    text = "x:\n  title: X\n  promise: P\n  implementation:\n    - path: a.ts\n      only:\n        - a  # first\n"
    assert add_names(text, "x", "implementation", "a.ts", ["b"]) == text + "        - b\n"


def test_affected_joins_files_to_capabilities_and_tests(tmp_path):
    """``affected.join``: what ``refs``, ``impact`` and ``explain`` say a set of files touches."""
    from app.services import affected

    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _write(
        root,
        {
            "tsconfig.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["src/*"]}}}',
            "src/save.ts": "export function save() {\n  return 1;\n}\n",
            "src/caller.ts": "import { save } from './save';\nexport const go = () => save();\n",
            "src/orphan.ts": "import { save } from './save';\nexport const x = save();\n",
            "src/save.test.ts": "import { save } from './save';\nsave();\n",
            # A test that mocks the module through an alias: no import of it at all.
            "src/other.test.ts": 'import { vi } from "vitest";\nvi.mock(\n  "@/save",\n  () => ({ save: () => 2 }),\n);\n',
            "src/unrelated.test.ts": "// vi.mock('./save')\nexport const y = 1;\n",
            "src/index.ts": "export * from './save';\n",
            "src/barrel.test.ts": "import { save } from './index';\nsave();\n",
            "src/typed.test.ts": "vi.mock(import(/* typed */ './caller'), () => ({}));\n",
            # A comment before a dynamic import's path is not its path (#629).
            "src/dynamic.test.ts": "await import(/* lazy */ './orphan');\n",
            "pkg/__init__.py": "from .base import Plugin\n",
            "pkg/base.py": "class Plugin:\n    pass\n",
            "tests/test_plug.py": "from pkg import Plugin\n",
            "e2e/flow.spec.ts": "export const z = 1;\n",
            "docs/capabilities/notes.yaml": (
                "notes:\n  title: Notes\n  promise: Notes.\n  implementation: [src/save.ts]\n"
                "  tests:\n    - path: e2e/flow.spec.ts\n      scope: subtree\n"
                "editor:\n  parent: notes\n  title: Editor\n  promise: Edit.\n  implementation: [src/caller.ts]\n  tests: [src/save.test.ts]\n"
            ),
        },
    )
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "base")

    out = affected.join(root, ["src/save.ts", "src/caller.ts", "src/orphan.ts"])
    caps = out["capabilities"]
    assert [(r["id"], r["files"]) for r in caps["touched"]] == [("editor", ["src/caller.ts"]), ("notes", ["src/save.ts"])]
    assert caps["unclaimed"] == ["src/orphan.ts"]
    assert {t["path"]: t["reasons"] for t in out["tests"]} == {
        "e2e/flow.spec.ts": [
            {"by": "linked", "capability": "editor", "from": "notes"},
            {"by": "linked", "capability": "notes"},
        ],
        "src/save.test.ts": [{"by": "linked", "capability": "editor"}, {"by": "imports", "file": "src/save.ts"}],
        "src/other.test.ts": [{"by": "mocks", "file": "src/save.ts"}],
        # The graph follows the barrel to the defining file.
        "src/barrel.test.ts": [{"by": "imports", "file": "src/save.ts"}],
        # A typed mock imports the module too, with or without a comment before its path (#629).
        "src/typed.test.ts": [{"by": "imports", "file": "src/caller.ts"}, {"by": "mocks", "file": "src/caller.ts"}],
        "src/dynamic.test.ts": [{"by": "imports", "file": "src/orphan.ts"}],
    }
    # A test that imports a barrel or package itself is found for it too.
    assert [t["path"] for t in affected.join(root, ["src/index.ts"])["tests"]] == ["src/barrel.test.ts"]
    assert [t["path"] for t in affected.join(root, ["pkg/__init__.py"])["tests"]] == ["tests/test_plug.py"]
    assert [t["path"] for t in affected.join(root, ["pkg/base.py"])["tests"]] == ["tests/test_plug.py"]
    # A caller rooted inside the repo (`impact` roots at the tsconfig's folder) gets the same answer.
    assert affected.join(root / "src", ["save.ts", "caller.ts", "orphan.ts"]) == out
    text = affected.render(out)
    assert "- unclaimed: `src/orphan.ts`" in text
    assert "- `src/other.test.ts`: mocks `src/save.ts`" in text

    # A map with an unreadable area file may have lost a claim: nothing is called unclaimed.
    (root / "docs/capabilities/other.yaml").write_text("other: [\n")
    partial = affected.join(root, ["src/orphan.ts"])
    assert partial["capabilities"]["incomplete"] and partial["capabilities"]["unclaimed"] == []
    assert "No claims found in the readable area files" in affected.render(partial)

    # A test link whose only: names a test that is gone does not count, and the result says so (#630).
    (root / "docs/capabilities/other.yaml").unlink()
    area = root / "docs/capabilities/notes.yaml"
    area.write_text(area.read_text().replace("tests: [src/save.test.ts]", "tests:\n    - path: src/save.test.ts\n      only: [gone]"))
    stale = affected.join(root, ["src/caller.ts"])
    assert stale["capabilities"]["incomplete"] and stale["capabilities"]["stale_links"] == [{"capability": "editor", "path": "src/save.test.ts"}]
    assert "src/save.test.ts" not in {t["path"] for t in stale["tests"]}
    assert "- stale test link: `src/save.test.ts` of `editor` does not resolve" in affected.render(stale)

    # A map that cannot be read names why, and calls nothing unclaimed.
    (root / "docs/capabilities/notes.yaml").write_text("notes: [\n")
    broken = affected.join(root, ["src/orphan.ts"])["capabilities"]
    assert broken["status"] == "unavailable" and "not valid YAML" in broken["reason"]

    # No map: the test list only, found by imports and mocks.
    (root / "docs/capabilities/notes.yaml").unlink()
    out = affected.join(root, ["src/save.ts"])
    assert out["capabilities"] is None
    assert [t["path"] for t in out["tests"]] == ["src/barrel.test.ts", "src/other.test.ts", "src/save.test.ts"]
    assert "Capabilities touched" not in affected.render(out)


def test_an_untracked_file_that_vanishes_mid_run_is_skipped(repo, monkeypatch):
    from pathlib import Path

    from app.services.capabilities.lenses import changed_files

    _write(repo, {"src/gone.ts": "export const gone = 1;\n", "src/kept.ts": "export const kept = 1;\n"})
    real = Path.read_bytes

    def vanish(self):
        if self.name == "gone.ts":
            raise FileNotFoundError(self)
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", vanish)
    files = changed_files(repo, "HEAD")["files"]
    assert "src/gone.ts" not in files and files["src/kept.ts"] == [1, 0]


def _commit_as(repo, who: str, msg: str) -> None:
    _git(repo, "add", "-A")
    subprocess.run(["git", "-C", str(repo), "-c", f"user.name={who}", "-c", f"user.email={who.lower()}@x.example", "commit", "-q", "-m", msg], check=True)


def test_history_gives_a_moved_file_its_history_and_the_shim_left_behind_none(repo):
    from app.services.capabilities.lenses import history

    body = "".join(f"export const h{i} = {i};\n" for i in range(30))
    _write(repo, {"src/helpers.ts": body})
    _commit_as(repo, "Ann", "add helpers")
    _git(repo, "mv", "src/helpers.ts", "src/helpers-impl.ts")
    _write(repo, {"src/helpers.ts": 'export * from "./helpers-impl";\n'})
    _commit_as(repo, "Bob", "move helpers, leave a re-export")
    r = history(repo, 30)
    assert r["files"]["src/helpers-impl.ts"] == [30, 0]  # Ann's lines, moved: Bob rewrote none
    assert r["files"]["src/helpers.ts"] == [1, 0]  # the shim is a new file
    assert r["authors"]["src/helpers.ts"] == {"Bob <bob@x.example>": 1}

    # Before the commit: the same move, still uncommitted.
    _git(repo, "reset", "-q", "--hard", "HEAD~1")
    _git(repo, "mv", "src/helpers.ts", "src/helpers-impl.ts")
    _write(repo, {"src/helpers.ts": 'export * from "./helpers-impl";\n'})
    r = history(repo, 30)
    assert r["files"]["src/helpers-impl.ts"] == [30, 0]
    assert "src/helpers.ts" not in r["files"]



def test_history_counts_a_rewrite_by_its_real_edit(repo):
    from app.services.capabilities.lenses import history

    _write(repo, {"src/big.ts": "".join(f"export const bigValue{i} = {i};\n" for i in range(40))})
    _commit_as(repo, "Ann", "add big")
    # 32 of 40 lines replaced, no move: Git's numstat is 32 added, 32 deleted, not the whole file twice
    # (break detection shows a file rewritten past 60% as every line deleted and added).
    _write(repo, {"src/big.ts": "".join(f"export const bigValue{i} = {i if i < 8 else -i};\n" for i in range(40))})
    _commit_as(repo, "Bob", "rewrite big")
    r = history(repo, 30)
    assert r["files"]["src/big.ts"] == [72, 32]
    assert r["authors"]["src/big.ts"] == {"Ann <ann@x.example>": 40, "Bob <bob@x.example>": 64}
def test_history_keeps_an_in_window_edit_when_the_rename_after_it_is_dated_before_the_window(repo, tmp_path):
    import os
    from datetime import datetime, timedelta, timezone

    from app.services.capabilities.lenses import history

    def commit_dated(days_ago: int, msg: str) -> None:
        when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
        _git(repo, "add", "-A")
        env = {**os.environ, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when}
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", msg], check=True, env=env)

    _write(repo, {"src/a.ts": "".join(f"export const a{i} = {i};\n" for i in range(20))})
    commit_dated(200, "add a")
    _write(repo, {"src/a.ts": (repo / "src/a.ts").read_text() + "export const more = 1;\n"})
    commit_dated(5, "edit a, in the window")
    _git(repo, "mv", "src/a.ts", "src/b.ts")
    commit_dated(300, "rename a to b, dated before the window")
    r = history(repo, 30)
    assert r["files"]["src/b.ts"] == [1, 0]
    # A repository with no commit in the window has an empty history, not an error.
    _git(repo, "update-ref", "-d", "HEAD")
    commit_dated(400, "everything, dated before the window")
    r = history(repo, 30)
    assert r["status"] == "ok" and r["window"]["commits"] == 0 and r["files"] == {}


def test_a_moved_and_edited_file_counts_its_edit_not_all_its_lines(repo):
    from app.services.capabilities.lenses import changed_files

    body = "".join(f"export const r{i} = {i};\n" for i in range(40))
    _write(repo, {"src/old-route.ts": body})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "route")
    _git(repo, "mv", "src/old-route.ts", "src/new-route.ts")
    _write(repo, {"src/new-route.ts": body + "export const extra = 1;\n"})
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "move and edit")
    files = changed_files(repo, "HEAD~1", "HEAD")["files"]
    assert files == {"src/new-route.ts": [1, 0]}


def test_the_week_preset_counts_back_from_an_old_head(repo):
    import os
    from datetime import datetime, timedelta, timezone

    from app.services.capabilities.lenses import changed_files

    def commit_dated(days_ago: int, name: str) -> None:
        when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
        _write(repo, {f"src/{name}.ts": "export const x = 1;\n"})
        _git(repo, "add", "-A")
        env = {**os.environ, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when}
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", name], check=True, env=env)

    commit_dated(60, "early")
    commit_dated(40, "mid")
    commit_dated(30, "head")
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    commit_dated(1, "recent")
    files = changed_files(repo, "week", head)["files"]
    assert files == {"src/head.ts": [1, 0]}  # the base is "mid", 40 days old: the last commit a week before the head


def test_a_claimed_file_emptied_to_zero_loc_is_still_touched(repo):
    from app.services.capabilities.facts import changed_shares

    node = {"id": "a", "refs": [{"role": "entry", "path": "src/a.ts", "loc": 0}, {"role": "implementation", "path": "src/ignored.md"}]}
    out = changed_shares([node], {"src/a.ts": (0, 5)})
    assert out == {"a": (0.0, ["src/a.ts"])}


def test_co_changes_refuses_a_shallow_clone_like_history(repo, tmp_path):
    from app.services.capabilities.lenses import co_changes, history

    clone = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", str(clone)], check=True)
    out = co_changes(clone, [])
    assert out["status"] == "unavailable" and out["reason"] == history(clone, 30)["reason"]


def test_a_finding_is_the_top_finding_of_every_capability_its_copies_belong_to(repo):
    from app.services.capabilities.facts import report_section

    nodes = [n for n in check(repo, None)["nodes"] if any(r["role"] != "tests" and r.get("loc") for r in n["refs"])]
    first, second = nodes[0], nodes[1]
    path = next(r["path"] for r in first["refs"] if r["role"] != "tests" and r.get("loc"))
    copy = next(r["path"] for r in second["refs"] if r["role"] != "tests" and r.get("loc"))
    finding = {"path": path, "copies": [copy], "score": 9.0, "priority": "P1", "reason": "twice"}
    text = report_section(repo, [finding], lambda f: f["path"])
    assert f"| `{first['id']}` | P1 |" in text and f"| `{second['id']}` | P1 |" in text
