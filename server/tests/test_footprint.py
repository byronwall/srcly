"""A concept's footprint: what `srcly capabilities footprint` prints and what a journeys proposal's touches and concepts measure."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from app.services import footprint, journeys, journeys_digest
from app.services.capabilities.check import eligible_sizes
from app.services.journeys_proposals import compact

CAPS = """
grid:
  title: Grid
  promise: Shows the slots.
  entry: [src/grid.ts]
  tests: [src/grid.test.ts]
clock:
  title: Clock
  promise: Times the slots.
  implementation: [src/format.ts, src/clock.ts]
  tests: [src/clock.test.ts]
admin:
  title: Admin
  promise: Runs the app.
  implementation: [src/admin.ts]
  tests: [src/admin.test.ts]
admin-users:
  parent: admin
  title: Users
  promise: Manages users.
  implementation: [src/users.ts]
  tests: [src/admin.test.ts]
"""

FILES = {
    "src/format.ts": "export const SLOTS = ['a', 'b'];\nexport const OTHER = 1;\n",
    "src/grid.ts": "import { SLOTS } from './format';\nexport const grid = () => SLOTS.map((s) => s.toUpperCase());\n",
    "src/clock.ts": "import { SLOTS } from './format';\nexport const clock = () => SLOTS.length * 7;\nexport const tick = () => SLOTS[0];\n",
    "src/admin.ts": "import { OTHER } from './format';\nexport const admin = () => OTHER;\n",
    "src/users.ts": "export const users = () => [];\n",
    "src/grid.test.ts": "import { SLOTS } from './format';\nimport { grid } from './grid';\nexport const t = () => grid().length === SLOTS.length;\n",
    "src/clock.test.ts": "import { clock } from './clock';\nexport const t = () => clock() > 0;\n",
    "src/admin.test.ts": "import { admin } from './admin';\nexport const t = () => admin();\n",
}


def _repo(root: Path) -> Path:
    for rel, text in {**FILES, "docs/capabilities/app.yaml": CAPS}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=root, check=True, env=env)
    return root


def test_a_symbol_and_a_capability_reach_their_files_tests_and_owners(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    fp = footprint.measure(root, ["src/format.ts::SLOTS", "Missing"], ["admin", "nope"])
    slots, missing = fp["symbols"]
    # SLOTS: its declaring file and the two that read it; the test that reads it is a test file, not code.
    assert slots["files"] == ["src/clock.ts", "src/format.ts", "src/grid.ts"]
    assert slots["test_files"] == ["src/grid.test.ts"]
    assert slots["lines"] == 3  # grid.ts:2, clock.ts:2 and clock.ts:3, outside tests
    assert slots["capabilities"] == ["clock", "grid"]
    assert not missing["found"]
    # A capability brings its children's files too.
    admin, nope = fp["capabilities"]
    assert admin["files"] == ["src/admin.ts", "src/users.ts"] and admin["subtree"] == ["admin-users"]
    assert not nope["found"] and nope["suggestions"] == []

    t = fp["total"]
    assert t["files"] == ["src/admin.ts", "src/clock.ts", "src/format.ts", "src/grid.ts", "src/users.ts"]
    sizes = eligible_sizes(root)
    assert t["loc"] == sum(sizes[f]["loc"] for f in t["files"]) and t["unmeasured"] == []
    assert [c["id"] for c in t["capabilities"]] == ["admin", "admin-users", "clock", "grid"] and t["capability_count"] == 4
    # Every test: linked to an owner, importing one of the files, or reading the symbol.
    assert [x["path"] for x in t["tests"]] == ["src/admin.test.ts", "src/clock.test.ts", "src/grid.test.ts"]
    text = footprint.render(fp)
    assert text.startswith("Footprint · 5 code files,") and "4 of 4 capabilities" in text
    assert "## Missing: no declaration" in text and "## capability nope: not in docs/capabilities" in text


def test_a_proposal_measures_its_touches_and_concepts_as_the_footprint_does(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs/journeys/base").mkdir(parents=True)
    (root / "docs/journeys/base.yaml").write_text(
        "map: base\nsurfaces:\n  home: {title: Home}\ntransitions: []\nscenarios:\n"
        "  - {id: s1, title: Go, paths: [{name: Today, kind: click, steps: [{at: home, p: 0.5, why: x}]}]}\n"
    )
    (root / "docs/journeys/base/slots.yaml").write_text(
        "proposal: Slots per season\nconcepts: [src/format.ts::SLOTS, src/format.ts::GONE]\n"
        "surfaces:\n  p_slots: {title: Slots, effort: L}\n"
    )
    (root / "docs/journeys/base/team.yaml").write_text("proposal: Team admin\nuses: [slots]\ntouches: [admin, admn]\n")
    (root / "docs/journeys/base/bare.yaml").write_text("proposal: Nothing named\nsurfaces:\n  p_bare: {title: Bare, effort: S}\n")
    m = journeys.load(root, "docs/journeys/base.yaml")
    rows = {r["id"]: r for r in m["proposals"]}
    sizes = eligible_sizes(root)

    # One code path: a proposal's numbers are the footprint's for what it names.
    own = rows["slots"]["measured"]["own"]
    assert own == compact(footprint.measure(root, ["src/format.ts::SLOTS", "src/format.ts::GONE"]), sizes)
    assert own["files"] == 3 and own["capabilities"] == ["clock", "grid"]
    # A proposal that uses another adds what that one reaches; the union counts a file once.
    team = rows["team"]["measured"]
    assert team["own"]["files"] == 2
    assert team["with_uses"] == compact(footprint.measure(root, ["src/format.ts::SLOTS", "src/format.ts::GONE"], ["admin", "admn"]), sizes)
    assert rows["bare"]["measured"] is None and rows["all"]["measured"]["own"]["files"] == 5

    codes = {(p["code"], p.get("proposal")): p for p in m["problems"]}
    assert "'src/format.ts::GONE' is not a declaration" in codes[("unknown-concept", "slots")]["message"]
    assert codes[("unknown-capability", "team")]["fix"] == "did you mean 'admin'?"

    # The build order adds each step's files to what the steps before it reach.
    order = {b["proposal"]: b for b in m["build_order"]}
    assert (order["slots"]["reached_files"], order["team"]["reached_files"]) == (3, 5)
    text = journeys_digest.render_map(m)
    assert "measured: 3 code files," in text and "measured with slots: 5 code files," in text
    shown = json.loads(journeys_digest.render_json(m, None, None))
    assert {r["id"]: r["measured"] for r in shown["proposals"]} == {r["id"]: r["measured"] for r in m["proposals"]}
    assert [b["proposal"] for b in shown["build_order"]] == [b["proposal"] for b in m["build_order"]]

    # A new caller of a named concept, or a tsconfig that retargets an import, moves the token an open view polls.
    before = journeys.version(root, "docs/journeys/base.yaml")
    (root / "src/tick.ts").write_text("import { SLOTS } from './format';\nexport const tick = () => SLOTS[1];\n")
    after = journeys.version(root, "docs/journeys/base.yaml")
    assert after != before
    (root / "tsconfig.json").write_text('{"compilerOptions": {"baseUrl": ".", "paths": {"@f": ["src/format.ts"]}}}')
    assert journeys.version(root, "docs/journeys/base.yaml") != after

    # The same repo through a symlink measures the same; a folder below the Git root is not measured, and says so.
    link = tmp_path.parent / f"{tmp_path.name}-link"
    link.symlink_to(root)
    via = {r["id"]: r for r in journeys.load(link, "docs/journeys/base.yaml")["proposals"]}
    assert via["slots"]["measured"]["own"]["files"] == 4
    (root / "pkg/docs/journeys/base").mkdir(parents=True)
    (root / "pkg/docs/journeys/base.yaml").write_text((root / "docs/journeys/base.yaml").read_text())
    (root / "pkg/docs/journeys/base/slots.yaml").write_text((root / "docs/journeys/base/slots.yaml").read_text())
    sub = journeys.load(root / "pkg", "docs/journeys/base.yaml")
    assert sub["proposals"][0]["measured"] is None
    # Nothing measured is not zero: the build order says so instead of 0 files and 0 LOC.
    assert {(b["reached_files"], b["reached_loc"]) for b in json.loads(journeys_digest.render_json(sub, None, None))["build_order"]} == {(None, None)}
    assert [p["code"] for p in sub["problems"] if p.get("proposal") == "slots" and p["code"].startswith(("footprint", "unknown-concept"))] == ["footprint-root"]


def test_a_build_step_that_reaches_only_unmeasured_files_says_so(tmp_path: Path) -> None:
    from app.services.journeys_proposals import build_order

    props = [{"id": "a", "uses": []}, {"id": "b", "uses": ["a"]}]
    own = {"file_loc": {"src/gone.ts": None}}
    rows = [{"id": "a", "title": "A", "surfaces": [], "points": 0, "measured": None}, {"id": "b", "title": "B", "surfaces": [], "points": 0, "measured": {"own": own}}]
    a, b = build_order(props, rows)
    assert (a["reached_files"], a["reached_loc"]) == (None, None)
    assert (b["reached_files"], b["reached_loc"], b["reached_unmeasured"]) == (1, None, 1)
