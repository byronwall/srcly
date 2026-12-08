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
- a file that is ``low`` this way names it, or imports it (its module as a
  path, ``"./prepare/shared"``): the files run together;
- it is a benchmark (``*.bench.*``), which a bench runner finds by its name.

Otherwise it is ``high``.

``export-used-in-file-only`` and ``unused-export`` read the same graph. Their
second check: is there a code file (not prose) that names both the export, as
a whole word, and its module as a path segment (``"./fieldProfiles"``, or the
folder of an ``index`` file)? That is an import the graph did not resolve, so
the finding is ``low``. On explorEDA this demotes 5 of 457 and 2 of 51, and no
labelled right-act hit.

Other rules set their own tier where they find the second fact:
``test-only-export`` (does the declaring file use the name too: a test seam),
``dead-nullish-fallback`` (does the value's type also type parsed JSON), and
``solid-returned-cleanup`` (is the hook imported from solid-js).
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
_MODULE = "module:"
_PROSE = re.compile(r"\.(md|mdx|markdown|txt|rst|csv|tsv)$", re.I)
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
NAMED_EXPORT_RULES = ("export-used-in-file-only", "unused-export")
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


def names_by_file(repo: Path, names: Iterable[str], modules: Iterable[str] = ()) -> dict[str, set[str]]:
    """
    For each file outside ``docs`` folders (relative to ``repo``), which of
    ``names`` and ``modules`` its text holds. A file name (``use-mobile.ts``)
    counts anywhere, as a text search finds it; an identifier counts only as a
    whole word; a module stem only as a path segment (``"./fieldProfiles"``),
    and is reported as ``module:<stem>``.
    """
    wanted = sorted(set(names) | {_MODULE + m for m in modules})
    if not wanted:
        return {}
    word = {n: re.compile(rf"(?<![\w$]){re.escape(n)}(?![\w$])") for n in wanted if _IDENT.fullmatch(n)}
    word |= {
        n: re.compile(rf"(?<=[/'\"`]){re.escape(n[len(_MODULE):])}(?=[/'\"`.])") for n in wanted if n.startswith(_MODULE)
    }
    wanted = [(n, n[len(_MODULE):] if n.startswith(_MODULE) else n) for n in wanted]
    # A quick test first; then each name on its own, so `index.tsx` also counts as naming `index.ts`.
    anywhere = re.compile("|".join(re.escape(text) for _, text in wanted))
    out: dict[str, set[str]] = {}
    for rel in _repo_files(repo):
        if _DOCS.search(rel) or rel.rsplit("/", 1)[-1] in _SKIP_NAMES:
            continue
        text = _read(repo / rel)
        if text is None or not anywhere.search(text):
            continue
        found = {n for n, plain in wanted if plain in text and (n not in word or word[n].search(text))}
        if found:
            out[rel] = found
    return out


def _module_stem(rel: str) -> str:
    """How an import names the file: ``lib/fieldProfiles.ts`` → ``fieldProfiles``; ``lib/dsl/index.ts`` → ``dsl``."""
    parts = rel.split("/")
    stem = parts[-1].split(".")[0]
    return parts[-2] if stem == "index" and len(parts) > 1 else stem


def _export_name(f: Finding) -> Optional[str]:
    m = re.match(r"`([^`]+)`", f.message)
    return m.group(1) if m else None


def tier_reach(findings: list[Finding], root: Path) -> None:
    """Set the tier of the reachability findings that have a text check, with one read of the repo."""
    from app.services.analysis import find_repo_root

    hits = [f for f in findings if f.rule == UNREACHABLE]
    exports = [(f, n) for f in findings if f.rule in NAMED_EXPORT_RULES and (n := _export_name(f))]
    if not hits and not exports:
        return
    repo = find_repo_root(root)

    def rel_of(path: str) -> str:
        p = Path(path).resolve()
        return p.relative_to(repo).as_posix() if p.is_relative_to(repo) else path

    rel = {f.path: rel_of(f.path) for f in [*hits, *(f for f, _ in exports)]}
    stems = {f.path: _module_stem(rel[f.path]) for f in [*hits, *(f for f, _ in exports)]}
    by_file = names_by_file(repo, [*(os.path.basename(rel[f.path]) for f in hits), *(n for _, n in exports)], stems.values())
    _tier_unreachable(hits, rel, by_file, stems)
    for f, name in exports:
        # Code that names both the export and its module: an import the graph did not resolve. Prose, or a
        # same-named symbol in a file that never names the module, is not a use.
        others = sorted(
            g for g, found in by_file.items()
            if name in found and _MODULE + stems[f.path] in found and g != rel[f.path] and not _PROSE.search(g)
        )
        if others:
            more = f" and {len(others) - 1} more" if len(others) > 1 else ""
            f.confidence, f.why = "low", f"{others[0]}{more} names `{name}` and its module: a use the import graph may miss"
        else:
            f.confidence, f.why = "high", f"no other code file names both `{name}` and its module"


def _tier_unreachable(hits: list[Finding], rel: dict[str, str], by_file: dict[str, set[str]], stems: dict[str, str]) -> None:
    hit_rels = {rel[f.path] for f in hits}
    stem = {rel[f.path]: _MODULE + stems[f.path] for f in hits}
    # Who names each hit: every file whose text holds the hit's file name, except the hit itself.
    named_by: dict[str, list[str]] = {}
    # Who imports it: a hit that names its module as a path (`"./prepare/shared"`) with no extension.
    imported_by: dict[str, list[str]] = {}
    for r in hit_rels:
        base = os.path.basename(r)
        named_by[r] = sorted(f for f, found in by_file.items() if base in found and f != r)
        imported_by[r] = sorted(f for f in hit_rels if f != r and stem[r] in by_file.get(f, ()))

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
            via = next((g for g in [*named_by[r], *imported_by[r]] if g in why), None)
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
