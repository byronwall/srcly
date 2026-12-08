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
- git does not track it (new work; git could not restore a deleted copy);
- it names itself (a usage line in a hand-run script's header: 6 of 7 such
  hits on explorEDA were live, the 7th noise);
- it is a benchmark (``*.bench.*``), which a bench runner finds by its name.

Otherwise it is ``high``.

``export-used-in-file-only`` and ``unused-export`` read the same graph. Their
second check: does another file import the name from a path that ends in the
module (``import { NAME } from "~/lib/stem"``)? That is an import the graph did
not resolve, so the finding is ``low``. A same-named local, a comment, a
string, or a re-export the graph already follows is not.

Other rules set their own tier where they find the second fact:
``test-only-export`` (does the declaring file use the name too: a test seam),
``dead-nullish-fallback`` (does the value's type also type parsed JSON), and
``solid-returned-cleanup`` (is the hook imported from solid-js).
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Optional

from app.services.findings.model import Finding

UNREACHABLE = "unreachable-file"
_BENCH = re.compile(r"\.bench\.[cm]?[jt]sx?$")
_DOCS = re.compile(r"(^|/)docs/")
# Files that name every file by accident, not because something runs it.
_SKIP_NAMES = frozenset({"pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lockb", "npm-shrinkwrap.json"})
_PROSE = re.compile(r"\.(md|mdx|markdown|txt|rst|csv|tsv)$", re.I)
_WORD = re.compile(r"[A-Za-z_$][\w$]*")
# A run of file-name characters; ``.rstrip(".")`` drops a sentence's full stop. No backtracking: minified files are long.
_FILE_TOKEN = re.compile(r"[\w$.-]+")
NAMED_EXPORT_RULES = ("export-used-in-file-only", "unused-export")
_SKIP_DIRS = frozenset({".git", "node_modules", "dist", "build", "coverage", ".venv", "venv", "__pycache__"})
MAX_BYTES = 2_000_000


def _tracked(repo: Path) -> Optional[list[str]]:
    """The files git tracks in ``repo`` (relative, ``/``-separated); None outside git."""
    try:
        done = subprocess.run(["git", "ls-files", "-z", "--cached"], cwd=repo, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return sorted({p for p in done.stdout.decode("utf-8", "replace").split("\0") if p})


def _walk_files(repo: Path) -> list[str]:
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


def names_by_file(repo: Path, listed: list[str], files: Iterable[str], idents: Iterable[str]) -> dict[str, set[str]]:
    """
    For each of ``listed`` outside ``docs`` folders (relative to ``repo``), which of
    ``files`` (file names such as ``use-mobile.ts``, matched as a whole
    file-name token, so ``my-use-mobile.ts`` is another file) and ``idents``
    (whole words, in code files only) it holds. One read of each file.
    """
    files, wanted = set(files), set(idents)
    out: dict[str, set[str]] = {}
    for rel in listed:
        if _DOCS.search(rel) or rel.rsplit("/", 1)[-1] in _SKIP_NAMES or rel.endswith(".map"):
            continue
        prose = _PROSE.search(rel) is not None
        if prose and not files:
            continue
        text = _read(repo / rel)
        if text is None:
            continue
        found = {t.rstrip(".-") for t in _FILE_TOKEN.findall(text)} & files if files else set()
        if wanted and not prose:
            found |= set(_WORD.findall(text)) & wanted
        if found:
            out[rel] = found
    return out


def _imports_name(text: Optional[str], name: str, stem: str) -> bool:
    """
    Whether ``text`` imports ``name`` from a path that ends in the module
    ``stem``: ``import { a, NAME } from "~/lib/stem"``, ``const { NAME } =
    require("../stem")``. A re-export (``export { NAME } from``) is not one:
    the graph already follows those.
    """
    if text is None:
        return False
    clause = rf"\{{[^{{}}]*(?<![\w$]){re.escape(name)}(?![\w$])[^{{}}]*\}}"
    path = rf"['\"`][^'\"`\n]*(?<=[/'\"`]){re.escape(stem)}(?:\.[\w.]+)?['\"`]"
    imported = rf"\bimport\s+(?:type\s+)?(?:[\w$]+\s*,\s*)?{clause}\s*from\s*{path}"
    required = rf"{clause}\s*=\s*(?:await\s+)?(?:require|import)\s*\(\s*{path}"
    return re.search(f"{imported}|{required}", text) is not None


def _names_module(text: Optional[str], stem: str) -> bool:
    """Whether ``text`` names a module by ``stem`` as a path segment: ``"./prepare/shared"``, ``"@/lib/fieldProfiles.js"``."""
    return text is not None and re.search(rf"(?<=[/'\"`]){re.escape(stem)}(?=[/'\"`.])", text) is not None


def signature(root: Path) -> str:
    """
    What the text check reads beyond ``root``: a scan of a subfolder reads the
    whole repo, whose changes the scan's own fingerprint does not see.
    """
    from app.services import cache
    from app.services.analysis import find_repo_root

    repo = find_repo_root(root)
    # Staging a file changes what the check reads with no change on disk.
    listed = hashlib.blake2b("\0".join(_tracked(repo) or ()).encode(), digest_size=10).hexdigest()
    return listed if repo == root.resolve() else f"{listed}:{cache.fingerprint(repo)}"


def _module_stem(rel: str) -> str:
    """How an import names the file: ``lib/fieldProfiles.ts`` → ``fieldProfiles``; ``lib/dsl/index.ts`` → ``dsl``."""
    parts = rel.split("/")
    stem = parts[-1].split(".")[0]
    return parts[-2] if stem == "index" and len(parts) > 1 else stem


def _export_name(f: Finding) -> Optional[str]:
    m = re.match(r"`([^`]+)`", f.message)
    return m.group(1) if m else None


def tier_reach(findings: list[Finding], root: Path) -> None:
    """Set the tier of the reachability findings that have a text check, with one read of the repo's files."""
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
    tracked = _tracked(repo)
    listed = tracked if tracked is not None else _walk_files(repo)
    by_file = names_by_file(repo, listed, [os.path.basename(rel[f.path]) for f in hits], [n for _, n in exports])
    texts: dict[str, Optional[str]] = {}

    def text(g: str) -> Optional[str]:
        if g not in texts:
            texts[g] = _read(repo / g)
        return texts[g]

    _tier_unreachable(hits, rel, by_file, {rel[f.path]: stems[f.path] for f in hits}, text, None if tracked is None else set(tracked))
    for f, name in exports:
        # Another file imports the name from a path that ends in its module: an import the graph did not
        # resolve. A same-named local, a comment, a string or a re-export is not (10 of 10 hand-checked on visual-notes).
        others = sorted(
            g for g, found in by_file.items()
            if name in found and g != rel[f.path] and _imports_name(text(g), name, stems[f.path])
        )
        if others:
            more = f" and {len(others) - 1} more" if len(others) > 1 else ""
            f.confidence, f.why = "low", f"{others[0]}{more} imports `{name}` from a path like its module: a use the import graph may miss"
        else:
            f.confidence, f.why = "high", f"no other file imports `{name}` from a path like its module"


def _tier_unreachable(
    hits: list[Finding],
    rel: dict[str, str],
    by_file: dict[str, set[str]],
    stem: dict[str, str],
    text: Callable[[str], Optional[str]],
    tracked: Optional[set[str]],
) -> None:
    hit_rels = {rel[f.path] for f in hits}
    # Who names each hit: every file whose text holds the hit's file name, except the hit itself.
    named_by: dict[str, list[str]] = {}
    # Who imports it: a hit that names its module as a path (`"./prepare/shared"`) with no extension.
    imported_by: dict[str, list[str]] = {}
    for r in hit_rels:
        base = os.path.basename(r)
        named_by[r] = sorted(f for f, found in by_file.items() if base in found and f != r)
        imported_by[r] = sorted(f for f in hit_rels if f != r and _names_module(text(f), stem[r]))

    why: dict[str, str] = {}
    for r in sorted(hit_rels):
        live = [f for f in named_by[r] if f not in hit_rels]
        if live:
            more = f" and {len(live) - 1} more" if len(live) > 1 else ""
            why[r] = f"named by {live[0]}{more}: it may be run or loaded by name"
        elif tracked is not None and r not in tracked:
            # New work: and `fix` would delete it with no copy in git to restore.
            why[r] = "git does not track it: a new file, which git cannot restore"
        elif os.path.basename(r) in {t.rstrip(".-") for t in _FILE_TOKEN.findall(text(r) or "")}:
            # A usage line (`pnpm tsx apps/data-samples/yield_gap.ts`) in its own header: a script run by hand.
            why[r] = "it names itself, as a script's usage line does: it may be run by hand"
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
