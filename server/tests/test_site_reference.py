"""The site's Commands and Rules pages are made from saved JSON: it must match srcly, and each command and rule needs its section."""

import json
import re
from pathlib import Path

from app import run
from app.services import commands
from app.services.findings import rules, stakes

SITE = Path(__file__).parents[2] / "site" / "src"
STALE = "run `node scripts/reference-data.mjs` in site/"


def test_the_site_lists_every_command_with_its_flags():
    live = json.loads(commands.as_json(run._headless_parser()))["commands"]
    assert json.loads((SITE / "data/commands.json").read_text()) == live, STALE
    page = (SITE / "docs/pages/cli.md").read_text()
    shown = set(re.findall(r"^<!-- flags: (.+) -->$", page, re.M))
    # `eval` measures srcly itself.
    assert shown == {c["command"].removeprefix("srcly ") for c in live} - {"eval"}


def test_the_site_explains_every_rule():
    saved = {(r["rule"], r["stakes"], r["finds"]) for r in json.loads((SITE / "data/rules.json").read_text())}
    assert saved == {(rule, stakes.RULES[rule], what) for rule, what in rules.WHAT.items()}, STALE
    page = (SITE / "docs/pages/rules.md").read_text()
    assert set(re.findall(r"^### (.+)$", page, re.M)) == set(rules.WHAT)
