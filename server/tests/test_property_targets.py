"""``untested-property-target``: N/A without the engine, and the annotated fixture's findings through the real one."""

import re
import shutil
from pathlib import Path

import pytest

from app.services import scopes
from app.services.dataflow.availability import ENGINE_DIR, Availability
from app.services.dataflow.engine import EngineRegistry
from app.services.findings import listing, property_targets, rules
from app.services.findings.model import FindingsResult
from app.services.findings.tools import Tool, run

FIXTURE = ENGINE_DIR / "examples" / "property-targets"
needs_engine = pytest.mark.skipif(
    shutil.which("node") is None or not (ENGINE_DIR / "node_modules" / "tsx").is_dir(),
    reason="needs node and `cd engine && pnpm install`",
)


def _count(tool: property_targets.PropertyTargetTool) -> dict:
    tool_run, found = run(tool)
    result = FindingsResult(root=str(tool.root), status="ok", tools=[tool_run], findings=found)
    return listing.build(tool.root, result, [tool], [property_targets.RULE])


NO_NODE = Availability(False, "node-not-found", "Node.js was not found on PATH (set SRCLY_NODE to choose one).")


@pytest.mark.parametrize(
    "files, availability, reason, status, total",
    [
        ({"tsconfig.json": "{}", "view.ts": "export const x = 1;\n"}, NO_NODE, "Node.js was not found", "failed", None),
        # The rule does not apply to a Python root, with or without Node: N/A for the rule, and the total keeps its number.
        ({}, Availability(True, language="python"), "no srcly property targets checked a file", "not-applicable", 0),
        ({}, NO_NODE, "no srcly property targets checked a file", "not-applicable", 0),
        # #773: a Python backend with one stray JS file and no Node. The provider is chosen from the files, not from Node.
        ({"build.js": "module.exports = {};\n"}, NO_NODE, "no srcly property targets checked a file", "not-applicable", 0),
    ],
)
def test_without_a_typescript_engine_the_count_is_na_with_the_reason(tmp_path, files, availability, reason, status, total):
    registry = EngineRegistry(probe=lambda root: availability)
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    tool = property_targets.PropertyTargetTool(tmp_path, registry=registry)
    payload = _count(tool)
    assert payload["count"] is None and payload["rules"][0]["count"] is None
    assert reason in payload["reason"]
    if payload["rules"][0]["status"] == "not-applicable":
        assert payload["reason"] == "no srcly property targets checked a file (it reads JavaScript and TypeScript)"
    assert payload["rules"][0]["status"] == status
    other = Tool(id="other", tool="other", label="other", source="test", root=tmp_path, extensions=(".py",), timeout=10)
    other.rules = ("other-rule",)
    other.check = lambda: ([], [str(tmp_path / "a.py")])
    runs = [run(other)[0], run(tool)[0]]
    everything = listing.build(tmp_path, FindingsResult(root=str(tmp_path), status="ok", tools=runs, findings=[]), [other, tool])
    assert everything["count"] == total
    assert registry.live_count() == 0


def test_srcly_rules_names_the_languages_the_rule_reads(tmp_path):
    listed = rules.run(tmp_path, names=["untested-property-target"])
    assert "JavaScript or TypeScript" in listed


class _Engine:
    """An engine that read ``files`` and found nothing."""

    def __init__(self, files: list[str]) -> None:
        self.files = files

    def probe(self, root: Path) -> Availability:
        return Availability(True)

    def run_once(self, root: Path, op: str) -> dict:
        return {
            "outcome": "ok", "generation": 1, "programHash": "h", "tsconfig": "tsconfig.json", "typescript": "5", "nullProof": True,
            "reason": None, "targets": [], "excluded": [], "files": self.files,
            "counts": {"files": len(self.files), "functions": 0, "targets": 0, "excluded": 0},
        }


def test_files_the_engine_did_not_read_are_counted_by_reason(tmp_path):
    (tmp_path / "tsconfig.json").write_text("{}")
    for name in ("shelf.ts", "popup.js", "panel.js", "worker.js", "badge.js"):
        (tmp_path / name).write_text("export const x = 1;\n")
    payload = _count(property_targets.PropertyTargetTool(tmp_path, registry=_Engine(["shelf.ts"])))
    assert payload["count"] is None and payload["partial"]
    assert payload["reason"] == "srcly property targets: could not check 4 files: 4 outside every tsconfig (badge.js, panel.js, popup.js, …)"


@pytest.fixture
def project(tmp_path) -> Path:
    """The fixture outside srcly's repository, where its files are code, not fixtures."""
    return Path(shutil.copytree(FIXTURE, tmp_path / "property-targets")).resolve()


def _claims() -> dict[tuple[str, str], str]:
    """(file, function) → ``finding`` or the ``@no-finding`` reason, from the fixture's comments."""
    out = {}
    for path in sorted(FIXTURE.rglob("*.ts")):
        lines = path.read_text().splitlines()
        for index, line in enumerate(lines):
            claim = re.match(r"\s*// @property \S+(?: partner=\S+)? @(finding|no-finding (\w+))", line)
            if claim:
                name = re.search(r"(?:function|const)\s+(\w+)", lines[index + 1]).group(1)
                out[(path.relative_to(FIXTURE).as_posix(), name)] = claim.group(2) or claim.group(1)
    return out


@needs_engine
def test_findings_on_the_annotated_fixture(monkeypatch, project):
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    registry = EngineRegistry()
    try:
        tool = property_targets.PropertyTargetTool(project, registry=registry)
        payload = _count(tool)
        assert registry.live_count() == 0, "the tool runs its own engine and closes it"
    finally:
        registry.close_all()
    claims = _claims()
    assert {"finding", "tested", "points", "script", "unused", "sorted"} <= set(claims.values())
    expected = sorted(f"{file} {name}" for (file, name), what in claims.items() if what == "finding")
    lines = {(file, name): i + 1 for (file, name) in claims for i, line in enumerate((FIXTURE / file).read_text().splitlines()) if re.search(rf"(?:function|const)\s+{name}\b", line)}
    found = sorted(f"{f['path']} {next(n for (file, n), at in lines.items() if file == f['path'] and at == f['line'])}" for f in payload["findings"])
    assert found == expected
    assert payload["count"] == len(expected)
    reached = next(f for f in payload["findings"] if "collapseBlankLines" in f["message"])
    assert reached["message"].endswith("Tests reach it through `renderNote` (use.test.ts): check whether they cover it.")
    keys = next(f for f in payload["findings"] if "compareKeys" in f["message"])
    assert keys["severity"] == "warning"
    assert keys["message"] == (
        "compareKeys: comparator with 5 decision points; no test names it. "
        "Property: antisymmetric, transitive, compareKeys(a, a) is 0, nulls sort to one end. Read the function before writing the test."
    )
    pair = next(f for f in payload["findings"] if "parseTitle" in f["message"])
    assert pair["message"].startswith("parseTitle / formatTitle: round trip with ")
    assert "no test names both. Property: for p = parseTitle(s), parseTitle(formatTitle(p.description, p.tags)) equals p." in pair["message"]


@needs_engine
def test_a_root_with_src_is_read_whole(monkeypatch, project):
    """The shared engine reads only `src/` when there is one; this rule reads every file."""
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    shutil.move(project / "app", project / "src")
    config = project / "tsconfig.json"
    config.write_text(config.read_text().replace('"app"', '"src"'))
    tool_run, found = run(property_targets.PropertyTargetTool(project, registry=EngineRegistry()))
    assert tool_run.ok, tool_run.reason
    assert str(project / "scripts" / "cli.ts") in tool_run.files
    assert any(f.path == str(project / "src" / "sorting.ts") for f in found), [f.path for f in found]


@needs_engine
def test_code_outside_every_tsconfig_makes_the_count_partial(monkeypatch, project):
    """#754: a file no tsconfig names is not checked, and the count says so."""
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    (project / "extension").mkdir()
    (project / "extension" / "background.js").write_text("export function parseUrl(text) { return text.split('/'); }\n")
    tool = property_targets.PropertyTargetTool(project, registry=EngineRegistry())
    payload = _count(tool)
    assert tool.unread == {str((project / "extension" / "background.js").resolve()): "outside every tsconfig"}
    assert payload["rules"][0]["status"] == "partial"


@needs_engine
def test_a_file_added_after_a_run_is_found(monkeypatch, project):
    """A rerun reads the new file: the engine's result cache knows only the last build's inputs."""
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    first, _ = run(property_targets.PropertyTargetTool(project, registry=EngineRegistry()))
    (project / "app" / "late.ts").write_text((project / "app" / "title.ts").read_text().replace("Title", "Late"))
    second, _ = run(property_targets.PropertyTargetTool(project, registry=EngineRegistry()))
    assert first.ok and second.ok
    assert str(project / "app" / "late.ts") in second.files


@needs_engine
def test_explain_reads_the_saved_result_for_a_property_line(monkeypatch, project):
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    registry = EngineRegistry()
    try:
        run(property_targets.PropertyTargetTool(project, registry=registry))
    finally:
        registry.close_all()
    tests = property_targets.scan_tests(project)
    # The same words as the finding, from the same assessment.
    line = scopes._property(project, "app/sorting.ts", "compareKeys", tests)
    assert line.startswith("Property: compareKeys is a comparator with 5 decision points (passed to `.sort` at app/sorting.ts:")
    assert line.endswith("No test names it: `untested-property-target`. Read the function before writing the test.")
    # The encoder of a pair finds the pair; a tested target says so; a function with no shape has no line.
    assert scopes._property(project, "app/title.ts", "formatTitle", tests).startswith("Property: parseTitle / formatTitle is a round trip")
    assert "Named by 1 test file" in scopes._property(project, "app/sorting.ts", "compareSize", tests)
    assert scopes._property(project, "app/sorting.ts", "scoreMatch", tests) is None
    assert scopes._property(project, "app/sorting.ts", "byLength", tests).endswith("No finding: a test of `byNameLength`, which uses it, sees the order.")
    # Code that only unused code calls (srcly's unused-export finding) is no finding.
    _, _, result = property_targets._newest_saved(project / "app" / "cleanup.ts")
    blank = next(a for a in property_targets.assess(project, project, result, tests, {("app/use.ts", "renderNote")}) if a.target.name == "collapseBlankLines")
    assert blank.skip == "only unused code calls it" and not blank.finding
    # One hop up: `minutes` is used only by `seconds`, which is unused.
    _, _, result = property_targets._newest_saved(project / "app" / "parsing.ts")
    duration = lambda unused: next(a for a in property_targets.assess(project, project, result, tests, unused) if a.target.name == "parseDuration")  # noqa: E731
    assert duration({("app/use.ts", "seconds")}).skip == "only unused code calls it"
    assert duration({("app/other.ts", "seconds")}).finding
    # An edit of srcly's own code, with the same version, makes the saved targets old.
    monkeypatch.setattr(property_targets.cache, "code_stamp", lambda: "edited")
    assert scopes._property(project, "app/sorting.ts", "compareKeys", tests) is None
