"""
``--in <path>``: every function of a file or a folder, and what srcly leaves out of it.

The functions become the targets of one session (``command._run_many``), so each gets its own control, and with the warm
pytest session each mutant runs the tests that reach its lines. Nothing is left out silently: every file and function
with no target has a ``skipped`` entry with a reason.
"""

from __future__ import annotations

import collections
import os
import subprocess
from pathlib import Path

from app.services.mutate import mutants as gen
from app.services.mutate.git_program import git


def files(given: list[str], cwd: Path, top: Path) -> list[Path]:
    """The files of ``--in``: each file named, and each folder's files that Git lists (tracked, or not ignored)."""
    out: list[Path] = []
    for name in given:
        path = next((p for base in (cwd, top) if (p := (base / name).resolve()).exists()), None)
        if path is None:
            raise SystemExit(f"srcly mutate: --in {name}: no such file or folder")
        if not path.is_relative_to(top):
            raise SystemExit(f"srcly mutate: run it inside the checkout that holds {path}")
        if path.is_file():
            out.append(path)
            continue
        listed = subprocess.run([git(), "--literal-pathspecs", "ls-files", "-z", "-co", "--exclude-standard", "--", str(path)], cwd=top,
                                capture_output=True, text=True, check=True).stdout
        out += sorted(top / f for f in listed.split("\0") if f and (top / f).is_file())
    return list(dict.fromkeys(out))


def picks(given: list[str], cwd: Path, top: Path, skip) -> list[tuple[Path, str, dict]]:
    """
    ``(file, "", {"start", "name"})`` for each named function, in file order. ``skip(ch, file, name, reason, why)``
    takes what has none: a file that is not code, a language srcly does not mutate, and code outside named functions.
    """
    from app.services.file_classes import classify

    out = []
    for path in files(given, cwd, top):
        shown = os.path.relpath(path, cwd)
        kind, why = classify(path.relative_to(top).as_posix(), top)
        if kind != "code":
            skip({}, shown, "", "not-code", f"a {kind} file ({why})")
            continue
        if gen.language(path) is None:
            skip({}, shown, "", "language", "srcly mutate reads TypeScript, JavaScript and Python")
            continue
        src = path.read_bytes()
        named, rest = gen.functions(path, src)
        out += [(path, "", {"start": start, "name": name}) for name, start in named]
        for name, points, reason in rest:
            what = ("code outside any function" if reason == "module-level" else "a function with no name")
            skip({}, shown, name, reason, f"{what} ({points} decision point{'' if points == 1 else 's'})")
        if not named and not rest:
            skip({}, shown, "", "no-function", "it has no function")
    return out


SKIPPED = {
    "not-code": "not code (tests, documents, configuration)",
    "language": "not TypeScript, JavaScript or Python",
    "no-function": "no function",
    "module-level": "branches outside any function",
    "no-name": "functions with no name that hold branches",
}


def lines(skipped: list[dict]) -> list[str]:
    """One line per reason. Files srcly never mutates are counted; code that no mutant touched is named."""
    by: dict[str, list[dict]] = collections.defaultdict(list)
    for s in skipped:
        by[s["reason"]].append(s)
    out = []
    for reason, hits in by.items():
        what = SKIPPED.get(reason, reason)
        if reason in ("not-code", "language") and len(hits) > 3:
            out.append(f"Left out, {what}: {len(hits)} files (--format json names them)")
        else:
            out.append(f"Left out, {what}: " + ", ".join(s["file"] + (f":{s['symbol']}" if s["symbol"] else "") for s in hits))
    return out
