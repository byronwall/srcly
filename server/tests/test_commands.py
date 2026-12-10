import argparse
import json
import re

import pytest

from app import run


def _leaf_commands(parser, prefix=""):
    """Every command argparse accepts, walked straight from the subparser choices."""
    action = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
    if action is None:
        return []
    out = []
    for name, sub in action.choices.items():
        out += _leaf_commands(sub, f"{prefix}{name} ") or [f"{prefix}{name}"]
    return out


def test_help_and_commands_json_list_every_subcommand(capsys):
    expected = _leaf_commands(run._headless_parser())
    assert {"refs", "state", "eval", "commands", "capabilities claim"} <= set(expected)

    with pytest.raises(SystemExit):
        run.main(["--help"])
    help_text = capsys.readouterr().out
    for command in expected:
        assert re.search(rf"^  {re.escape(command)}  ", help_text, re.M), command

    run.main(["commands", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert [c["command"] for c in payload["commands"]] == [f"srcly {c}" for c in expected]
    assert payload["install"]["source"] == "PyPI"
    mutate = next(c for c in payload["commands"] if c["command"] == "srcly mutate")
    # --at, or the mutants a caller writes (--patch, --replace), or one recorded mutant (--replay).
    flags = {f["name"]: f for f in mutate["flags"]}
    assert {"--at", "--patch", "--replace", "--replay", "--receipt"} <= set(flags)
    assert not flags["--at"]["required"]
