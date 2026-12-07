"""The TASK-0112 gap rules on their annotated fixtures.

Each fixture in ``rule_fixtures/gap_rules/`` is written from its rule's definition.
A line that ends in ``// flagged`` is a finding; every other case in the file
is a skip case. The test compares the rule's lines with those marks.
"""

import shutil
from pathlib import Path

import pytest

from app.services.dataflow.availability import ENGINE_DIR
from app.services.findings import builtin_ts, copied_type_casts, effects, listing
from app.services.findings.runner import run_tools
from app.services.findings.tools import run

# Outside tests/fixtures, which the ranking-parity snapshot scans whole.
FIXTURES = Path(__file__).parent / "rule_fixtures" / "gap_rules"


def _marked(source: bytes) -> list[int]:
    return [i for i, line in enumerate(source.split(b"\n"), 1) if line.rstrip().endswith(b"// flagged")]


@pytest.mark.parametrize("rule", effects.RULES)
def test_effect_rules_match_their_fixture(rule: str) -> None:
    path = FIXTURES / f"{rule}.ts"
    source = path.read_bytes()
    # The marks are comments, and a comment can change a rule's answer: blank them, keeping every position.
    unmarked = source.replace(b"// flagged", b" " * len(b"// flagged"))
    found = [f.line for f in effects.check_source(str(path), unmarked, "srcly-effects") if f.rule == rule]
    assert found == _marked(source)


# -- dead-nullish-fallback: needs the real TypeScript checker ---------------------

TS = ENGINE_DIR / "node_modules" / "typescript"
needs_ts = pytest.mark.skipif(shutil.which("node") is None or not TS.is_dir(), reason="needs Node and engine/node_modules")


def _nullish_project(tmp_path: Path, strict: bool = True) -> Path:
    root = tmp_path.resolve() / "proj"
    shutil.copytree(FIXTURES / "dead-nullish-fallback", root)
    (root / "node_modules").mkdir()
    (root / "node_modules" / "typescript").symlink_to(TS.resolve())
    if not strict:
        config = root / "tsconfig.json"
        config.write_text(config.read_text().replace('"strict": true', '"strict": false'))
    return root


def _nullish_lines(root: Path) -> dict[str, list[int]]:
    tools = copied_type_casts.plan(root, root)
    result, found = run(tools[0])
    assert result.ok, result.reason
    out: dict[str, list[int]] = {}
    for f in found:
        if f.rule == copied_type_casts.NULLISH:
            out.setdefault(Path(f.path).relative_to(root).as_posix(), []).append(f.line)
    return out


@needs_ts
def test_dead_nullish_fallback_matches_its_fixture(tmp_path: Path) -> None:
    root = _nullish_project(tmp_path)
    marked = {
        p.relative_to(root).as_posix(): _marked(p.read_bytes())
        for p in sorted((root / "src").rglob("*.ts"))
        if _marked(p.read_bytes())
    }
    assert _nullish_lines(root) == marked


@needs_ts
def test_dead_nullish_fallback_needs_strict_null_checks(tmp_path: Path) -> None:
    root = _nullish_project(tmp_path, strict=False)
    assert _nullish_lines(root) == {}
    # Not checked is N/A, never a clean 0; the cast rule beside it still counts.
    tools = copied_type_casts.plan(root, root)
    got = listing.build(root, run_tools(root, tools), tools, [copied_type_casts.NULLISH, copied_type_casts.RULE])
    counts = {r["rule"]: r for r in got["rules"]}
    assert counts[copied_type_casts.NULLISH]["count"] is None
    assert "strictNullChecks is off" in counts[copied_type_casts.NULLISH]["reason"]
    assert counts[copied_type_casts.RULE]["count"] == 0
    # The unfiltered total says the same.
    total = listing.build(root, run_tools(root, tools), tools)
    assert total["count"] is None and "strictNullChecks is off" in total["reason"]
    assert any(copied_type_casts.NULLISH in n["reason"] for n in total["not_checked"])


def test_silent_catch_says_hang_only_when_nothing_answers() -> None:
    path = FIXTURES / "silent-catch-effect.ts"
    source = path.read_bytes().replace(b"// flagged", b" " * len(b"// flagged"))
    hangs = [f.line for f in effects.check_source(str(path), source, "srcly-effects") if "request hangs" in f.message]
    assert hangs == [25, 226]


def test_comment_restates_code_matches_its_fixture() -> None:
    path = FIXTURES / "comment-restates-code.ts"
    source = path.read_bytes()
    unmarked = source.replace(b"// flagged", b" " * len(b"// flagged"))
    found = [f for f in builtin_ts.check_source(str(path), unmarked, "srcly-ts") if f.rule == builtin_ts.RESTATES]
    assert [f.line for f in found] == _marked(source)
    assert all(f.message.startswith("[low] ") for f in found)
