"""Confidence tiers: a second, independent check on a rule's findings.

A rule gives ``high`` only when a second check that does not share its method
agrees. ``srcly fix`` acts only on ``high`` findings. A rule with no second
check gives ``medium``.

``unreachable-file`` reads the import graph. Its second check reads text: a
file that another file names (a ``package.json`` script, a README command, a
``?raw`` import, a skill file) is often run or loaded in a way the graph does
not see. On explorEDA this demoted 43 of 51 live hits and 0 of 10 dead files
(TASK-0123). A file is ``low`` when:

- a file that is not itself unreachable names it (its file name, with the
  extension). In a ``docs`` folder only code counts (``docs/site/build.ts``): a
  docs page names dead files as often as live ones, and the graph skips
  ``docs/`` code as sample data, so it cannot see that code's imports;
- a file that is ``low`` this way names it, or imports it (its module as a
  path, ``"./prepare/shared"``): the files run together;
- git holds no copy of its bytes: it is untracked, or its index entry
  differs from the file (edits only on disk, or ``git add -N``, which lists the
  path with no bytes). ``git restore`` could not give the file back if you delete it;
- a ``.git`` exists but git cannot read the index (a corrupt index, or an owner
  git refuses): srcly cannot check what git holds, so no hit is ``high``;
- a scan outside git (no ``.git`` at or above the root) reads every file, so
  a hit with no git around it can be ``high``. A hit below a folder that holds
  a ``.git`` (a checkout in a folder of checkouts, or a repo nested in the
  scanned one and not tracked by it) is checked against that repo's own index,
  as above: untracked work there is ``low``, committed work can be ``high``;
- it names itself (a usage line in a hand-run script's header: 6 of 7 such
  hits on explorEDA were live, the 7th noise).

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
from collections import Counter
import os
import posixpath
import re
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Optional

from app.services.findings.model import Finding

UNREACHABLE = "unreachable-file"
_DOCS = re.compile(r"(^|/)docs/")
# Files that name every file by accident, not because something runs it.
_SKIP_NAMES = frozenset({"pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lockb", "npm-shrinkwrap.json"})
_PROSE = re.compile(r"\.(md|mdx|markdown|txt|rst|csv|tsv)$", re.I)
# What counts in a ``docs`` folder: code that can run, import or load a file.
_CODE = re.compile(r"\.([cm]?[jt]sx?|vue|svelte|astro|py|sh)$", re.I)
_WORD = re.compile(r"[A-Za-z_$][\w$]*")
# A run of file-name characters; ``.rstrip(".")`` drops a sentence's full stop. No backtracking: minified files are long.
_FILE_TOKEN = re.compile(r"[\w$.-]+")
NAMED_EXPORT_RULES = ("export-used-in-file-only", "unused-export")
_SKIP_DIRS = frozenset({".git", "node_modules", "dist", "build", "coverage", ".venv", "venv", "__pycache__"})
MAX_BYTES = 2_000_000


def _git(repo: Path, *args: str, stdin: bytes = b"") -> Optional[bytes]:
    try:
        done = subprocess.run(["git", *args], cwd=repo, input=stdin, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _index(repo: Path) -> Optional[bytes]:
    """
    ``git ls-files -s -z``: each index entry's mode, blob, stage and path; None outside git. The index file is
    stamped first (``inputs.note``), so a cached result holds only while the index is the one this read saw:
    a stage or unstage between the cache key's read and this one is a miss (#821).
    """
    from app.services import inputs

    if (index_file := _index_file(repo)) is not None:
        inputs.note(index_file)
    return _git(repo, "ls-files", "-s", "-z")


def _index_file(repo: Path) -> Optional[Path]:
    """``.git/index``, or a linked worktree's own index (``.git`` is then a ``gitdir:`` file); None outside git."""
    dot = repo / ".git"
    if dot.is_dir():
        return dot / "index"
    try:
        line = dot.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    gitdir = Path(line.split(":", 1)[1].strip())
    return (gitdir if gitdir.is_absolute() else repo / gitdir) / "index"


def _tracked(index: Optional[bytes]) -> Optional[list[str]]:
    """The files git tracks (relative, ``/``-separated), from ``_index``; None outside git."""
    if index is None:
        return None
    return sorted({e.split("\t", 1)[1] for e in index.decode("utf-8", "replace").split("\0") if "\t" in e})


def _restorable(repo: Path, index: bytes, rels: Iterable[str]) -> set[str]:
    """
    Which of ``rels`` git can give back byte for byte: a regular file whose index blob is the hash
    of its bytes now. ``git add -N`` lists a path with the empty blob, and an edit not yet staged
    differs from the index: ``git restore`` would give back other bytes, or none.
    """
    blobs: dict[str, str] = {}
    for e in index.decode("utf-8", "replace").split("\0"):
        meta, tab, path = e.partition("\t")
        parts = meta.split()
        if tab and len(parts) == 3 and parts[0] in ("100644", "100755") and parts[2] == "0":
            blobs[path] = parts[1]
    want = sorted(r for r in rels if r in blobs and not (repo / r).is_symlink() and (repo / r).is_file())
    if not want:
        return set()
    # --stdin-paths applies each path's clean filters (autocrlf, LFS), as `git add` would.
    out = _git(repo, "hash-object", "--stdin-paths", stdin="".join(f"{r}\n" for r in want).encode())
    hashes = out.decode().split() if out is not None else []
    if len(hashes) != len(want):
        return set()
    same = [r for r, h in zip(want, hashes) if h == blobs[r]]
    # Equal blobs are not yet equal bytes after `git restore`: it skips a skip-worktree path and writes the file
    # as the filters (`eol=lf`, autocrlf, LFS) smudge it. Keep what a restore would give back byte for byte.
    flags = _git(repo, "ls-files", "-v", "-z")
    skipped = {e[2:] for e in flags.decode("utf-8", "replace").split("\0") if e[:1] in ("S", "s")} if flags is not None else set(same)
    same = [r for r in same if r not in skipped]
    if not same:
        return set()
    out = _git(repo, "cat-file", "--batch", "--filters", stdin="".join(f"{blobs[r]} {r}\n" for r in same).encode())
    given = _batch_blobs(out, len(same)) if out is not None else None
    if given is None:
        return set()
    return {r for r, data in zip(same, given) if (repo / r).read_bytes() == data}


def _batch_blobs(out: bytes, count: int) -> Optional[list[bytes]]:
    """The contents in ``git cat-file --batch`` output (``<sha> blob <size>``, the bytes, a newline); None when it does not parse."""
    blobs, pos = [], 0
    for _ in range(count):
        end = out.find(b"\n", pos)
        head = out[pos:end].split() if end >= 0 else []
        if len(head) != 3 or head[1] != b"blob":
            return None
        size = int(head[2])
        blobs.append(out[end + 1 : end + 1 + size])
        pos = end + 1 + size + 1
    return blobs


def _owner(root: Path, rel: str) -> Optional[str]:
    """The nearest folder between ``rel``'s folder and ``root`` (exclusive) that holds a ``.git``, relative to ``root``."""
    parts = rel.split("/")[:-1]
    for i in range(len(parts), 0, -1):
        sub = "/".join(parts[:i])
        if os.path.lexists(root / sub / ".git"):
            return sub
    return None


def _nested_repos(root: Path) -> list[str]:
    """The folders below ``root`` that hold a ``.git`` (dir or file), relative to ``root``."""
    found = []
    for folder, dirs, names in os.walk(root):
        if ".git" in dirs or ".git" in names:
            found.append(Path(folder).relative_to(root).as_posix())
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
    return sorted(f for f in found if f != ".")


def _git_risk(repo: Path, index: Optional[bytes], rels: list[str]) -> tuple[set[str], set[str]]:
    """
    Which of ``rels`` (relative to ``repo``) git cannot vouch for: (unreadable, unrestorable).
    Unreadable: their repo has a ``.git`` whose index git cannot read. Unrestorable: git holds no
    copy of their bytes. Each hit is checked against the repo that holds it: a repo below ``repo``
    (a checkout in a folder of checkouts, or one nested in ``repo`` and not tracked by it), else ``repo``.
    Outside git, a hit in no repo has nothing to check.
    """
    unreadable: set[str] = set()
    unrestorable: set[str] = set()
    by_owner: dict[str, list[str]] = {}
    for r in rels:
        by_owner.setdefault(_owner(repo, r) or "", []).append(r)
    for sub, group in by_owner.items():
        if not sub and index is None and not os.path.lexists(repo / ".git"):
            continue  # outside git: the walk read every file
        inner = {r: r[len(sub) + 1:] if sub else r for r in group}
        sub_index = _index(repo / sub) if sub else index
        if sub_index is None:
            unreadable |= set(group)
            continue
        keep = _restorable(repo / sub, sub_index, inner.values())
        unrestorable |= {r for r, i in inner.items() if i not in keep}
    return unreadable, unrestorable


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
    For each of ``listed`` (relative to ``repo``; in a ``docs`` folder, its code files only), which of
    ``files`` (file names such as ``use-mobile.ts``, matched as a whole
    file-name token, so ``my-use-mobile.ts`` is another file) and ``idents``
    (whole words, in code files only) it holds. One read of each file.
    """
    files, wanted = set(files), set(idents)
    out: dict[str, set[str]] = {}
    for rel in listed:
        if _DOCS.search(rel) and not _CODE.search(rel) or rel.rsplit("/", 1)[-1] in _SKIP_NAMES or rel.endswith(".map"):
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


def _resolves_to(g: str, spec: str, r: str) -> bool:
    """
    Whether the import path ``spec`` written in file ``g`` names file ``r`` (both relative to the repo). A
    relative path is resolved from ``g``'s folder; an alias or package path (``@/lib/util``) is matched by
    the path it ends in. Used when two files share a module name, so one's import is not the other's.
    """
    mod = re.sub(r"\.[cm]?[jt]sx?$", "", r)
    targets = {mod, *([posixpath.dirname(r)] if posixpath.basename(mod) == "index" else [])}
    spec = re.sub(r"\.[cm]?[jt]sx?$", "", spec)
    if spec.startswith("."):
        return posixpath.normpath(posixpath.join(posixpath.dirname(g), spec)) in targets
    head, _, tail = spec.partition("/")
    rest = tail if head[:1] in "@~#" and tail else spec
    return any(t == rest or t.endswith("/" + rest) for t in targets)


def _imports_name(text: Optional[str], name: str, stem: str, resolves: Optional[Callable[[str], bool]] = None) -> bool:
    """
    Whether ``text`` imports ``name`` from a path that ends in the module
    ``stem``: ``import { a, NAME } from "~/lib/stem"``, ``const { NAME } =
    require("../stem")``. A re-export (``export { NAME } from``) is not one:
    the graph already follows those.
    """
    if text is None:
        return False
    clause = rf"\{{[^{{}}]*(?<![\w$]){re.escape(name)}(?![\w$])[^{{}}]*\}}"

    def spec(group: str) -> str:
        return rf"['\"`](?P<{group}>[^'\"`\n]*(?<=[/'\"`]){re.escape(stem)}(?:\.[\w.]+)?)['\"`]"

    imported = rf"\bimport\s+(?:type\s+)?(?:[\w$]+\s*,\s*)?{clause}\s*from\s*{spec('a')}"
    required = rf"{clause}\s*=\s*(?:await\s+)?(?:require|import)\s*\(\s*{spec('b')}"
    return any(resolves is None or resolves(m.group("a") or m.group("b")) for m in re.finditer(f"{imported}|{required}", text))


def _names_module(text: Optional[str], stem: str, resolves: Optional[Callable[[str], bool]] = None) -> bool:
    """Whether ``text`` names a module by ``stem`` as a path segment: ``"./prepare/shared"``, ``"@/lib/fieldProfiles.js"``."""
    if text is None:
        return False
    if resolves is None:
        return re.search(rf"(?<=[/'\"`]){re.escape(stem)}(?=[/'\"`.])", text) is not None
    # With two modules of this name, only a path that leads to this one counts.
    strings = re.findall(rf"['\"`]([^'\"`\n]*(?<=[/'\"`]){re.escape(stem)}(?:\.[\w.]+)?)['\"`]", text)
    return any(resolves(spec) for spec in strings)


def signature(root: Path) -> str:
    """
    What the text check reads beyond ``root``: a scan of a subfolder reads the
    whole repo, whose changes the scan's own fingerprint does not see.
    """
    from app.services import cache
    from app.services.analysis import find_repo_root

    repo = find_repo_root(root)
    # Staging, unstaging or `git add -N` changes what the check reads, and what git can restore, with no change on disk.
    index = _index(repo)
    digest = hashlib.blake2b(index or b"", digest_size=10)
    # Each repo below the root vouches for its own hits: its index is an input too. Inside git, one the outer
    # repo ignores holds no hit (the scan skips it), and a worktree's staging must not miss the cache.
    nested = _nested_repos(repo)
    if index is not None and nested:
        ignored = _git(repo, "check-ignore", "-z", "--stdin", stdin="\0".join(nested).encode()) or b""
        nested = [n for n in nested if n not in set(ignored.decode("utf-8", "replace").split("\0"))]
    for sub in nested:
        sub_index = _index(repo / sub)
        digest.update(f"\0{sub}\0{'-' if sub_index is None else len(sub_index)}\0".encode() + (sub_index or b""))
    listed = digest.hexdigest()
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
    index = _index(repo)
    tracked = _tracked(index)
    listed = tracked if tracked is not None else _walk_files(repo)
    # Two files named alike (`a/util.ts`, `b/util.ts`): an import path must lead to this one to count as a use of it.
    shared = {st for st, n in Counter(_module_stem(g) for g in listed if _CODE.search(g)).items() if n > 1}

    def leads_to(g: str, r: str, st: str) -> Optional[Callable[[str], bool]]:
        return (lambda spec: _resolves_to(g, spec, r)) if st in shared else None

    by_file = names_by_file(repo, listed, [os.path.basename(rel[f.path]) for f in hits], [n for _, n in exports])
    texts: dict[str, Optional[str]] = {}

    def text(g: str) -> Optional[str]:
        if g not in texts:
            texts[g] = _read(repo / g)
        return texts[g]

    # A `.git` that git cannot read is not "outside git", and neither is a repo below a folder with no git:
    # the file walk would read their untracked work as restorable.
    hit_rels = sorted({rel[f.path] for f in hits})
    unreadable, unrestorable = _git_risk(repo, index, hit_rels)
    # The checkouts below the root are separate projects: a module path cannot import across them.
    owner = {r: _owner(repo, r) for r in hit_rels}
    _tier_unreachable(hits, rel, by_file, {rel[f.path]: stems[f.path] for f in hits}, text, unreadable, unrestorable, owner, shared)
    for f, name in exports:
        # Another file imports the name from a path that ends in its module: an import the graph did not
        # resolve. A same-named local, a comment, a string or a re-export is not (10 of 10 hand-checked on visual-notes).
        others = sorted(
            g for g, found in by_file.items()
            if name in found and g != rel[f.path] and _imports_name(text(g), name, stems[f.path], leads_to(g, rel[f.path], stems[f.path]))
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
    unreadable: set[str],
    unrestorable: set[str],
    owner: dict[str, Optional[str]],
    shared: frozenset[str] | set[str] = frozenset(),
) -> None:
    hit_rels = {rel[f.path] for f in hits}
    # Who names each hit: every file whose text holds the hit's file name, except the hit itself.
    named_by: dict[str, list[str]] = {}
    # Who imports it: a hit that names its module as a path (`"./prepare/shared"`) with no extension.
    imported_by: dict[str, list[str]] = {}
    for r in hit_rels:
        base = os.path.basename(r)
        named_by[r] = sorted(f for f, found in by_file.items() if base in found and f != r)
        imported_by[r] = sorted(
            f for f in hit_rels if f != r and _names_module(text(f), stem[r], (lambda spec, f=f, r=r: _resolves_to(f, spec, r)) if stem[r] in shared else None)
        )

    why: dict[str, str] = {}
    for r in sorted(hit_rels):
        live = [f for f in named_by[r] if f not in hit_rels]
        if r in unreadable:
            why[r] = "git cannot read the index: srcly cannot check that git can restore it"
        elif live:
            more = f" and {len(live) - 1} more" if len(live) > 1 else ""
            why[r] = f"named by {live[0]}{more}: it may be run or loaded by name"
        elif r in unrestorable:
            # New work: there is no copy in git to restore it from.
            why[r] = "git holds no copy of its bytes (untracked, unstaged edits or git add -N): git cannot restore it"
        elif os.path.basename(r) in {t.rstrip(".-") for t in _FILE_TOKEN.findall(text(r) or "")}:
            # A usage line (`pnpm tsx apps/data-samples/yield_gap.ts`) in its own header: a script run by hand.
            why[r] = "it names itself, as a script's usage line does: it may be run by hand"
    # Closure: a file that a demoted file names runs with it, in the same checkout: outside git, a draft in one
    # checkout that names `./shared.ts` or imports `./shared` does not run another checkout's file.
    while True:
        more = {}
        for r in sorted(hit_rels - why.keys()):
            via = next((g for g in [*named_by[r], *imported_by[r]] if g in why and owner.get(g) == owner.get(r)), None)
            if via is not None:
                more[r] = f"named by {via}, which is named elsewhere"
        if not more:
            break
        why.update(more)

    for f in hits:
        r = rel[f.path]
        if r in why:
            f.confidence, f.why = "low", why[r]
        else:
            f.confidence, f.why = "high", "no file names it, other than docs/ pages"
