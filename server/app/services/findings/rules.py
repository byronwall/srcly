"""``srcly rules``: every srcly rule, what it finds, and whether it is on; ``off`` and ``on`` switch one.

Every rule is on until ``srcly.toml`` lists it::

    [rules]
    off = ["await-in-loop"]

``tools.run`` drops an off rule's findings, so every reader (the CLI, the report, the app, ``srcly fix``)
agrees. The rules of tsc, eslint, ruff and ast-grep are not listed here: their own configs turn them off.
"""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from pathlib import Path
from typing import Sequence

from app.services import srcly_config
from app.services.findings import stakes

WHAT = {
    "boundary": "an import that breaks a promise in srcly.toml [boundaries]",
    "untested-property-target": "a pure function such as a parser that no test runs",
    "settled-result-ignored": "`Promise.allSettled` over writes whose failures nobody reads",
    "parent-then-children": "a row and its child rows created with no transaction",
    "solid-returned-cleanup": "a cleanup function returned from `onMount` or `createEffect`, which Solid ignores",
    "silent-catch-effect": "an empty `catch` around a database write or outside call",
    "unreachable-file": "a file no entry point imports",
    "unused-export": "an export nothing uses",
    "test-only-export": "an export only tests use",
    "dead-nullish-fallback": "a `??` or `?.` on a value that is never null",
    "duplicate-type": "a local type that copies one another file exports",
    "duplicate-helper": "one helper declared in 3 or more files",
    "import-cycle": "files that import each other in a loop",
    "comment-restates-code": "a comment that only repeats the next line",
    "copied-type-cast": "a cast onto another declaration of the same type name",
    "await-in-loop": "an `await` that makes a loop run one step at a time",
    "ts-nocheck": "`@ts-nocheck`",
    "ts-ignore-without-reason": "`@ts-ignore` or `@ts-expect-error` with no reason",
    "non-null-chain": "a chain of `!` assertions",
    "explicit-any": "a written `any`",
    "export-used-in-file-only": "an `export` only its own file uses",
    "weight-on-select": "text that gets bolder only when it is selected",
    "left-accent": "a colored left border used as an accent",
    "all-caps-label": "text drawn in capitals",
    "dropped-promise": "a promise nothing awaits, returns, stores or catches",
    "impossible-defense": "a guard the types say can never fire",
    "repeated-fork": "one condition that forks the markup again and again",
    "context-relay": "a component that only passes context on as props",
    "broad-prop-bundle": "a wide set of props passed on to a child",
}
assert WHAT.keys() == stakes.RULES.keys()


def command(action: str, rule: str, root: Path | str) -> str:
    """The command that turns ``rule`` ``on`` or ``off`` for ``root``, from any folder."""
    return f"srcly rules {action} {rule} --path {shlex.quote(str(root))}"


def switched_off(root: Path) -> dict[str, str]:
    """Each rule that checks nothing here → why, and how to turn it on."""
    config = srcly_config.load(root)
    off = {} if config.boundaries else {"boundary": "no [boundaries] table in srcly.toml: the boundary rule checks nothing until one exists"}
    return off | {r: f"srcly.toml [rules] turns it off; `{command('on', r, root)}` turns it on" for r in config.off}


def edit(text: str, off: Sequence[str]) -> str:
    """``srcly.toml`` text with ``[rules] off`` set to ``off``; every other byte stays. ValueError when it cannot be sure."""
    want = tomllib.loads(text)
    table = want.setdefault("rules", {})
    if not isinstance(table, dict):
        raise ValueError("rules is not a table")
    before = table.get("off")
    table["off"] = list(off)
    value = f"off = [{', '.join(json.dumps(r) for r in off)}]"
    header = re.search(r"^\[rules\][^\n]*(\n|\Z)", text, re.M)
    if before is not None:
        out = re.sub(r"^off[ \t]*=[ \t]*(\[[^\]]*\]|\"[^\"\n]*\")", lambda _: value, text[header.end():] if header else "", count=1, flags=re.M)
        out = text[: header.end()] + out if header else text
    elif header:
        head = text[: header.end()]
        out = f"{head}{'' if head.endswith(chr(10)) else chr(10)}{value}\n{text[header.end():]}"
    else:
        gap = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        out = f"{text}{gap}[rules]\n{value}\n"
    # The new text must say exactly what was meant: a table written some other way is left for a person.
    try:
        same = tomllib.loads(out) == want
    except tomllib.TOMLDecodeError:
        same = False
    if not same or (before and "#" in _array(text)):
        raise ValueError(f"set it by hand, under [rules]: {value}")
    return out


def _array(text: str) -> str:
    """The ``off`` list as written: a comment inside it would be lost."""
    m = re.search(r"^off[ \t]*=[ \t]*\[[^\]]*\]", text, re.M)
    return m.group(0) if m else ""


def switch(root: Path, action: str, names: Sequence[str]) -> str:
    """Turn ``names`` ``off`` or ``on`` in ``srcly.toml`` at the Git root; SystemExit when a name or the file is wrong."""
    if not names:
        raise SystemExit(f"Name a rule: srcly rules {action} <rule>. `srcly rules` lists them.")
    if unknown := [n for n in names if n not in stakes.RULES]:
        raise SystemExit(
            f"Not a srcly rule: {', '.join(unknown)}. `srcly rules` lists them. "
            "Turn a tsc, eslint, ruff or ast-grep rule off in that tool's own config."
        )
    config = srcly_config.load(root)
    path = config.repo / srcly_config.FILE_NAME
    off = [r for r in config.off if r not in names] + (list(dict.fromkeys(names)) if action == "off" else [])
    lines = [] if set(off) == set(config.off) else [f"Wrote {path}"]
    if lines:
        try:
            text = path.read_bytes().decode("utf-8") if path.exists() else ""
            path.write_bytes(edit(text, off).encode("utf-8"))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"{path} was not changed: {exc}") from exc
    lines += [f"{n} is {action}." + (f" Undo: `{command('on', n, root)}`" if action == "off" else "") for n in dict.fromkeys(names)]
    if action == "on" and "boundary" in names and not config.boundaries:
        lines.append("boundary checks nothing until srcly.toml has a [boundaries] table.")
    return "\n".join(lines)


def run(root: Path, action: str = "list", names: Sequence[str] = (), fmt: str = "md") -> str:
    root = root.resolve()
    if action != "list":
        return switch(root, action, names)
    config = srcly_config.load(root)
    idle = switched_off(root)
    rows = [
        {"rule": r, "state": "off" if r in config.off else "needs setup" if r in idle else "on", "stakes": level, "finds": WHAT[r]}
        for level in stakes.LEVELS for r, own in stakes.RULES.items() if own == level
    ]
    if fmt == "json":
        return json.dumps({"root": str(root), "rules": rows, "errors": list(config.errors)}, indent=2)
    wide = max(len(r["rule"]) for r in rows)
    states = max(len(r["state"]) for r in rows)
    lines = [f"{r['state']:<{states}}  {r['stakes']:<5}  {r['rule']:<{wide}}  {r['finds']}" for r in rows]
    return "\n".join([
        *lines, "",
        f"Turn one off: `{command('off', '<rule>', root)}`. Back on: `rules on`. The choice is saved in srcly.toml.",
        "tsc, eslint, ruff and ast-grep rules are not listed: their own configs turn them off.",
        *config.errors,
    ])
