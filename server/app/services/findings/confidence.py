"""Confidence tiers: a second, independent check on a rule's findings.

A rule gives ``high`` only when a second check that does not share its method
agrees. ``srcly fix`` acts only on ``high`` findings. A rule with no second
check gives ``medium``.

``unreachable-file`` reads the import graph. Its second check reads text: a
file that another file names (a ``package.json`` script, a README command, a
``?raw`` import, a skill file) is often run or loaded in a way the graph does
not see. On explorEDA this demoted 43 of 51 live hits and 0 of 10 dead files
(TASK-0123). A file is ``low`` when:

- a file outside a ``docs`` folder that is not itself unreachable names it
  (its file name, with the extension);
- a file that is ``low`` this way names it (the files run together);
- it is a benchmark (``*.bench.*``), which a bench runner finds by its name.

Otherwise it is ``high``.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Iterable, Optional

from app.services.findings.model import Finding

UNREACHABLE = "unreachable-file"
_BENCH = re.compile(r"\.bench\.[cm]?[jt]sx?$")
_DOCS = re.compile(r"(^|/)docs/")
# Files that name every file by accident, not because something runs it.
_SKIP_NAMES = frozenset({"pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lockb", "npm-shrinkwrap.json"})
_SKIP_DIRS = frozenset({".git", "node_modules", "dist", "build", "coverage", ".venv", "venv", "__pycache__"})
MAX_BYTES = 2_000_000


def _repo_files(repo: Path) -> list[str]:
    """Files in ``repo`` (relative, ``/``-separated): git's tracked and untracked-not-ignored files, else a walk."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=repo, capture_output=True, timeout=60, check=True,
        ).stdout
        return sorted({p for p in out.decode("utf-8", "replace").split("\0") if p})
    except (OSError, subprocess.SubprocessError):
        pass
    files = []
    for folder, dirs, names in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        base = Path(folder).relative_to(repo).as_posix()
        files += [n if base == "." else f"{base}/{n}" for n in names]
    return sorted(files)


def _read(path: Path) -> Optional[str]:
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")


def names_by_file(repo: Path, names: Iterable[str]) -> dict[str, set[str]]:
    """For each file outside ``docs`` folders (relative to ``repo``), which of ``names`` its text contains."""
    wanted = sorted(set(names))
    if not wanted:
        return {}
    # A quick test first; then each name on its own, so `index.tsx` also counts as naming `index.ts`, as text does.
    anywhere = re.compile("|".join(re.escape(n) for n in wanted))
    out: dict[str, set[str]] = {}
    for rel in _repo_files(repo):
        if _DOCS.search(rel) or rel.rsplit("/", 1)[-1] in _SKIP_NAMES:
            continue
        text = _read(repo / rel)
        if text is None or not anywhere.search(text):
            continue
        out[rel] = {n for n in wanted if n in text}
    return out


def tier_unreachable(findings: list[Finding], root: Path) -> None:
    """Set the tier of each ``unreachable-file`` finding in ``findings`` (files under ``root``)."""
    from app.services.analysis import find_repo_root

    hits = [f for f in findings if f.rule == UNREACHABLE]
    if not hits:
        return
    repo = find_repo_root(root)
    rel = {f.path: Path(f.path).resolve().relative_to(repo).as_posix() if Path(f.path).resolve().is_relative_to(repo) else f.path for f in hits}
    hit_rels = set(rel.values())
    by_file = names_by_file(repo, (os.path.basename(p) for p in rel.values()))
    # Who names each hit: every file whose text holds the hit's file name, except the hit itself.
    named_by: dict[str, list[str]] = {}
    for r in hit_rels:
        base = os.path.basename(r)
        named_by[r] = sorted(f for f, found in by_file.items() if base in found and f != r)

    why: dict[str, str] = {}
    for r in sorted(hit_rels):
        live = [f for f in named_by[r] if f not in hit_rels]
        if live:
            more = f" and {len(live) - 1} more" if len(live) > 1 else ""
            why[r] = f"named by {live[0]}{more}: it may be run or loaded by name"
    # Closure: a file that a demoted file names runs with it.
    while True:
        more = {}
        for r in sorted(hit_rels - why.keys()):
            via = next((g for g in named_by[r] if g in why), None)
            if via is not None:
                more[r] = f"named by {via}, which is named elsewhere"
        if not more:
            break
        why.update(more)
    for r in hit_rels - why.keys():
        if _BENCH.search(r):
            why[r] = "a benchmark file: the bench runner finds it by name"

    for f in hits:
        r = rel[f.path]
        if r in why:
            f.confidence, f.why = "low", why[r]
        else:
            f.confidence, f.why = "high", "no file outside docs/ names it"
