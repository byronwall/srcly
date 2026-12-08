"""The headless command list, read from the argparse parsers.

``srcly --help`` and ``srcly commands [--json]`` both come from here, so a
new subparser shows up in both and they cannot drift.
"""

from __future__ import annotations

import argparse
import json

INSTALL = {
    "source": "PyPI",
    "package": "srcly",
    "run": "uvx srcly <command>",
    "install": "uv tool install srcly",
}


def _subparsers(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def walk(parser: argparse.ArgumentParser, prefix: str = "") -> list[tuple[str, str, argparse.ArgumentParser]]:
    """(name, one-line help, parser) of each command; a command with its own subcommands lists those instead."""
    action = _subparsers(parser)
    if action is None:
        return []
    helps = {a.dest: a.help or "" for a in action._choices_actions}
    rows = []
    for name, sub in action.choices.items():
        full = f"{prefix}{name}"
        nested = walk(sub, f"{full} ")
        rows += nested or [(full, helps.get(name, ""), sub)]
    return rows


def names(parser: argparse.ArgumentParser) -> set[str]:
    """The first word of every headless command."""
    action = _subparsers(parser)
    return set(action.choices) if action else set()


def listing(parser: argparse.ArgumentParser) -> str:
    rows = walk(parser)
    width = max(len(name) for name, _, _ in rows)
    return "\n".join(f"  {name.ljust(width)}  {help_text}" for name, help_text, _ in rows)


def _flag(action: argparse.Action) -> dict:
    row = {
        "name": ", ".join(action.option_strings) or action.metavar or action.dest,
        "help": action.help or "",
        "positional": not action.option_strings,
    }
    if action.option_strings:
        row["required"] = bool(action.required)
        row["takes_value"] = action.nargs != 0
    else:
        row["required"] = action.nargs not in ("?", "*")
    if action.choices:
        row["choices"] = list(action.choices)
    if action.default not in (None, False, argparse.SUPPRESS):
        row["default"] = action.default
    return row


def as_json(parser: argparse.ArgumentParser) -> str:
    commands = [
        {
            "command": f"srcly {name}",
            "help": help_text,
            "flags": [_flag(a) for a in sub._actions if not isinstance(a, argparse._HelpAction)],
        }
        for name, help_text, sub in walk(parser)
    ]
    return json.dumps({"install": INSTALL, "commands": commands}, indent=2, default=str)
