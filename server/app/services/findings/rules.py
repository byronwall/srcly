"""``srcly rules``: every srcly rule, what it finds, and whether it is on; ``off`` and ``on`` switch one.

Every rule is on until ``srcly.toml`` lists it::

    [rules]
    off = ["await-in-loop"]

``tools.run`` drops an off rule's findings, so every reader (the CLI, the report, the app, ``srcly fix``)
agrees. The rules of tsc, eslint, ruff and ast-grep are not listed here: their own configs turn them off.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import tomllib
from difflib import get_close_matches
from pathlib import Path
from typing import Callable, Optional, Sequence

from app.services import srcly_config
from app.services.findings import stakes

WHAT = {
    "boundary": "an import that breaks a promise in srcly.toml [boundaries]",
    "untested-property-target": "a pure JavaScript, TypeScript or Python function, such as a parser, that no test names",
    "settled-result-ignored": "`Promise.allSettled` over writes whose failures nobody reads",
    "parent-then-children": "a row and its child rows created with no transaction",
    "solid-returned-cleanup": "a cleanup function returned from `onMount` or `createEffect`, which Solid ignores",
    "silent-catch-effect": "an empty `catch` around a database write or outside call",
    "unreachable-file": "a file no entry point imports",
    "unused-export": "an export nothing uses",
    "test-only-export": "an export only tests use",
    "dead-nullish-fallback": "a `??` or `?.` on a value that is never null",
    "duplicate-type": "a local type that copies one another file exports",
    "duplicate-helper": "one helper declared in several files of a package",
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


def edit(text: str, action: str, names: Sequence[str]) -> str:
    """``srcly.toml`` text with ``names`` put on or taken off its ``[rules] off`` list. Every other byte stays, and so
    does a listed name this srcly does not know (a newer one may). ValueError when it cannot be sure."""
    want = tomllib.loads(text)
    table = want.setdefault("rules", {})
    if not isinstance(table, dict):
        raise ValueError("rules is not a table")
    had = table.get("off")
    was = [had] if isinstance(had, str) else had or []
    if not isinstance(was, list) or not all(isinstance(n, str) for n in was):
        raise ValueError("[rules] off is not a list of names")
    off = [n for n in was if n not in names] if action == "on" else list(dict.fromkeys([*was, *names]))
    if off == was:
        return text
    table["off"] = off
    value = f"off = [{', '.join(json.dumps(n) for n in off)}]"
    header = re.search(r"^\[rules\][^\n]*(\n|\Z)", text, re.M)
    listed = re.compile(r"^off[ \t]*=[ \t]*(\[[^\]]*\]|\"[^\"\n]*\"|'[^'\n]*')", re.M).search(text, header.end()) if header and had is not None else None
    if listed:
        out = text[: listed.start()] + value + text[listed.end():]
    elif header:
        head = text[: header.end()]
        out = f"{head}{'' if head.endswith(chr(10)) else chr(10)}{value}\n{text[header.end():]}"
    else:
        gap = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        out = f"{text}{gap}[rules]\n{value}\n"
    # The new text must say exactly what was meant: a table written some other way, or a list with a comment in it
    # (which the new list would drop), is left for a person.
    try:
        same = tomllib.loads(out) == want
    except tomllib.TOMLDecodeError:
        same = False
    if not same or (listed and "#" in listed[0]):
        raise ValueError(f"set it by hand, under [rules]: {value}")
    return out


def _unknown(names: Sequence[str]) -> str:
    near = [m for n in names for m in get_close_matches(n.lower(), stakes.RULES, 1)]
    return (
        f"Not a srcly rule: {', '.join(names)}. " + (f"Did you mean {', '.join(near)}? " if near else "") + "`srcly rules` lists them. "
        "Turn a tsc, eslint, ruff or ast-grep rule off in that tool's own config."
    )


def switch(root: Path, action: str, names: Sequence[str]) -> str:
    """Turn ``names`` ``off`` or ``on`` in ``srcly.toml`` at the Git root; SystemExit when a name or the file is wrong."""
    from app.services.cache import cache_dir
    from app.services.capabilities.summaries import locked

    if not names:
        raise SystemExit(f"Name a rule: srcly rules {action} <rule>. `srcly rules` lists them.")
    path = srcly_config.load(root).repo / srcly_config.FILE_NAME
    lock = cache_dir().parent / "locks" / f"{hashlib.sha256(str(path).encode()).hexdigest()[:16]}.lock"
    # Agents run these side by side: each reads and writes the list alone, or one drops the other's choice.
    with locked(lock):
        try:
            text = path.read_bytes().decode("utf-8") if path.exists() else ""
            new = edit(text, action, names)
            # A name in the file that is no rule (a typo, a removed rule) can still be taken off the list.
            if unknown := [n for n in names if n not in stakes.RULES and not (action == "on" and new != text and json.dumps(n) not in new)]:
                raise SystemExit(_unknown(unknown))
            if new != text:
                path.write_bytes(new.encode("utf-8"))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"{path} was not changed: {exc}") from exc
    lines = [f"Wrote {path}"] if new != text else []
    lines += [f"{n} is {action}." if n in stakes.RULES else f"{n} is off the list; it is not a srcly rule." for n in dict.fromkeys(names)] if action == "on" else [
        f"{n} is off. Undo: `{command('on', n, root)}`" for n in dict.fromkeys(names)
    ]
    if action == "on" and "boundary" in names and not srcly_config.load(root).boundaries:
        lines.append("boundary checks nothing until srcly.toml has a [boundaries] table.")
    return "\n".join(lines)


def main(words: Sequence[str], path: Optional[str], fmt: str, resolve: Callable[[Optional[str]], Path]) -> str:
    """``srcly rules [list|off|on] [rule ...] [folder]``: a folder where the other commands take one works here too."""
    action, rest = (words[0], list(words[1:])) if words and words[0] in ("list", "off", "on") else ("list", list(words))
    if path is None and rest and rest[-1] not in stakes.RULES and Path(rest[-1]).exists():
        path = rest.pop()
    return run(resolve(path), action, rest, fmt)


def run(root: Path, action: str = "list", names: Sequence[str] = (), fmt: str = "md") -> str:
    root = root.resolve()
    if action != "list":
        return switch(root, action, names)
    if unknown := [n for n in names if n not in stakes.RULES]:
        raise SystemExit(_unknown(unknown))
    config = srcly_config.load(root)
    idle = switched_off(root)
    rows = [
        {"rule": r, "state": "off" if r in config.off else "needs setup" if r in idle else "on", "stakes": level, "finds": WHAT[r]}
        for level in stakes.LEVELS for r, own in stakes.RULES.items() if own == level and (not names or r in names)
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
