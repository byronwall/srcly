"""The TASK-0112 gap rules on their annotated fixtures.

Each fixture in ``rule_fixtures/gap_rules/`` is written from its rule's definition.
A line that ends in ``// flagged`` is a finding; every other case in the file
is a skip case. The test compares the rule's lines with those marks.
"""

from pathlib import Path

import pytest

from app.services.findings import effects

# Outside tests/fixtures, which the ranking-parity snapshot scans whole.
FIXTURES = Path(__file__).parent / "rule_fixtures" / "gap_rules"


def _marked(source: bytes) -> list[int]:
    return [i for i, line in enumerate(source.split(b"\n"), 1) if line.rstrip().endswith(b"// flagged")]


@pytest.mark.parametrize("rule", effects.RULES)
def test_effect_rules_match_their_fixture(rule: str) -> None:
    path = FIXTURES / f"{rule}.ts"
    source = path.read_bytes()
    found = [f.line for f in effects.check_source(str(path), source, "srcly-effects") if f.rule == rule]
    assert found == _marked(source)
