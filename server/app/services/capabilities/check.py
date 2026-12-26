"""
``srcly capabilities check``: lint a repo's capabilities against its code, and size each capability.

Head is the working tree (tracked files plus untracked ones Git does not ignore), so the check runs
before a commit. Base is the merge base of HEAD with a ref (``origin/main`` by default); the rules
that compare two sides read the base's map and files from that commit with ``git``. Both sides take
in the files of checked-out submodules: head from each submodule's working tree, base from the
commit the base records for it.

Rules (see ``docs/capabilities.md``):

- ``invalid-data`` (error): the area files break the schema (``model.load``).
- ``stale-pointer`` (error): a path is not a file at head, or an ``only:`` name matches zero or
  several declarations or test titles. A Git rename, a case-only match or a folder gets a suggestion.
- ``unclaimed-new-code`` (error): a code file added since base that no ``entry`` or
  ``implementation`` claims. Code that was unclaimed at base stays allowed, and shows as Unclaimed.
- ``missing-test`` (error): a built capability that claims code has no test reference that resolves.
- ``deleted-test`` (review): a test file or case the base map linked is gone at head. Listed even
  when the capability keeps other tests; it never fails the check on its own.
- ``map-removed`` (error): base had area files and head has none.
- ``partial-order`` (warning): some siblings have ``order:`` and some do not, or two share a value.
- ``not-code`` / ``not-a-test`` (warning): a code role names a file that is not code, or ``tests``
  names a file that is not a test.

Sizing: each eligible code file (in Srcly's scan, file class ``code``) gives ``LOC / k`` to each of
its ``k`` direct claimants ("allocated LOC"); tests and docs add no area. A parent's total is its own
allocation plus its children's. The roots' totals plus Unclaimed equal the eligible LOC, and the
check asserts it. Summed complexity, functions and files are allocated the same way (``MEASURES``).
"""

from __future__ import annotations

import difflib
import fnmatch
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from app.services import file_classes, srcly_config
from app.services.capabilities import anchors, describe, quality, summaries
from app.services.capabilities.model import (
    AREA_DIR,
    CODE_ROLES,
    GUIDE_DIR,
    Capability,
    CapabilityMap,
    Diagnostic,
    Guide,
    Ref,
    is_area_file,
    is_guide_file,
    load,
    load_guides,
)

DEFAULT_BASE = "origin/main"
TEST_CLASSES = ("test", "fixture")


def _git(root: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout if proc.returncode == 0 else ""


@dataclass
class Tree:
    """One side of a check: its file set and how to read a file's text."""

    files: Set[str]
    read: Callable[[str], Optional[str]]
    # Folders (``sub/``) whose files this side cannot list: a submodule commit missing from its clone.
    unknown: Tuple[str, ...] = ()


def _index_paths(repo: Path) -> Tuple[Set[str], Set[str]]:
    """The tracked files and checked-out submodules in ``repo``'s index."""
    files, links = set(), set()
    for entry in _git(repo, "ls-files", "-z", "--stage", check=False).split("\0"):
        if not entry:
            continue
        path = entry.split("\t", 1)[1]
        if entry.startswith("160000 "):  # a gitlink: "mode sha stage\tpath"
            if (repo / path / ".git").exists():
                links.add(path)
        else:
            files.add(path)
    return files, links


def _has_commit(repo: Path, sha: str) -> bool:
    return bool(_git(repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", check=False).strip())


def _module_paths(config: str) -> Dict[str, str]:
    """Submodule name → path, from `git config --get-regexp` lines `submodule.<name>.path <path>`."""
    out = {}
    for line in config.splitlines():
        key, _, path = line.partition(" ")
        out[key[len("submodule.") : -len(".path")]] = path
    return out


def _listed(repo: Path, prefix: str = "") -> Set[str]:
    """What Git lists in ``repo``'s working tree, and in each checked-out submodule below it."""
    out = _git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", check=not prefix)
    files = {prefix + p for p in out.split("\0") if p}
    _, links = _index_paths(repo)
    for sub in links:
        files |= _listed(repo / sub, f"{prefix}{sub}/")
    return files


def _is_file(entry: os.DirEntry) -> bool:
    """Like ``Path.is_file``: an entry the OS cannot stat (a symlink loop) is not a file, and hides nothing else."""
    try:
        return entry.is_file()
    except OSError:
        return False


def disk_paths(root: Path, listed: Set[str]) -> Dict[str, str]:
    """Git path → spelling on disk, for files that still exist. Git can miss a case-only rename."""
    entries: Dict[str, Dict[str, bool]] = {}  # folder ("" is the root) → {name: is a file}
    dirs: Dict[str, Optional[str]] = {"": ""}

    def listing(rel_dir: str) -> Dict[str, bool]:
        if rel_dir not in entries:
            try:
                with os.scandir(root / rel_dir if rel_dir else root) as it:
                    entries[rel_dir] = {e.name: _is_file(e) for e in it}
            except OSError:
                entries[rel_dir] = {}
        return entries[rel_dir]

    def spelling(rel: str, *, file: bool) -> Optional[str]:
        parent, _, name = rel.rpartition("/")
        if parent not in dirs:
            dirs[parent] = spelling(parent, file=False)
        folder = dirs[parent]
        if folder is None:
            return None
        names = listing(folder)
        if name not in names:
            # A lookalike on a case-sensitive disk can be a different file. Require the OS to agree.
            try:
                path = root / rel
                if not path.exists():
                    return None
                matches = [n for n in names if n.casefold() == name.casefold()]
                if len(matches) != 1 or not path.samefile(root / folder / matches[0]):
                    return None
            except OSError:
                return None
            name = matches[0]
        if file and not names[name]:
            return None
        return f"{folder}/{name}" if folder else name

    return {p: actual for p in listed if (actual := spelling(p, file=True)) is not None}


def _head_tree(root: Path) -> Tree:
    # The map requires the exact spelling in both Git and the directory.
    files = {p for p, actual in disk_paths(root, _listed(root)).items() if p == actual}

    def read(rel: str) -> Optional[str]:
        # The reader that stays in the repo: a symlink to a file outside it reads as missing.
        data = summaries.read_bytes(root, rel)
        return None if data is None else summaries.decode(data).replace("\r\n", "\n").replace("\r", "\n")

    return Tree(files, read)


def _base_tree(root: Path, sha: str) -> Tree:
    where: Dict[str, Tuple[Path, str]] = {}  # path → (repo, "commit:path in that repo")
    unknown: List[str] = []

    def walk(repo: Path, commit: str, prefix: str) -> None:
        for entry in _git(repo, "ls-tree", "-r", "-z", commit, check=not prefix).split("\0"):
            if not entry:
                continue
            meta, rel = entry.split("\t", 1)
            _, kind, obj = meta.split()
            if kind == "blob":
                where[prefix + rel] = (repo, f"{commit}:{rel}")
            elif kind == "commit" and (repo / rel / ".git").exists():
                # A submodule: its files at the commit the base records, when its clone has that commit.
                if _has_commit(repo / rel, obj):
                    walk(repo / rel, obj, f"{prefix}{rel}/")
                else:
                    unknown.append(f"{prefix}{rel}/")

    walk(root, sha, "")

    def read(rel: str) -> Optional[str]:
        if rel not in where:
            return None
        repo, spec = where[rel]
        proc = subprocess.run(["git", "-C", str(repo), "cat-file", "blob", spec], capture_output=True)
        return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None

    return Tree(set(where), read, tuple(unknown))


def _resolve_base(root: Path, base: Optional[str], exact: bool) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    """``({ref, sha}, None)`` for the merge base of HEAD with ``base`` (``exact``: ``base`` itself,
    a commit or a tree), or ``(None, why not)``."""
    if base is None:
        return None, "no base asked for"
    if exact:
        sha = _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{tree}}", check=False).strip()
        return ({"ref": base, "sha": sha}, None) if sha else (None, f"{base} is not a commit or tree here")
    if not _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", check=False).strip():
        return None, f"{base} is not a commit here"
    sha = _git(root, "merge-base", "HEAD", base, check=False).strip()
    if not sha:
        return None, f"HEAD and {base} share no history"
    return {"ref": base, "sha": sha}, None


def _renames(repo: Path, sha: str, new: str = "", old: str = "") -> Dict[str, str]:
    """
    Old path → new path for every rename Git sees between ``sha`` and the working tree, inside
    checked-out submodules too. A submodule moved since base (one gitlink gone, one new) renames
    each of its files. ``old`` and ``new`` prefix the paths of a submodule at base and at head.
    """
    out = _git(repo, "diff", "-z", "-M", "--name-status", "--diff-filter=R", sha, check=False)
    parts = out.split("\0")
    renames: Dict[str, str] = {}
    i = 0
    while i + 2 < len(parts):
        if parts[i].startswith("R"):
            renames[old + parts[i + 1]] = new + parts[i + 2]
            i += 3
        else:
            i += 1
    base_links: Dict[str, str] = {}
    for entry in _git(repo, "ls-tree", "-r", "-z", sha, check=False).split("\0"):
        meta, _, rel = entry.partition("\t")
        if meta.split()[1:2] == ["commit"]:
            base_links[rel] = meta.split()[2]
    _, head_links = _index_paths(repo)
    # A submodule at the same path, or one moved: its name in .gitmodules stays.
    pairs = [(p, p) for p in base_links if p in head_links]
    head_paths = _module_paths(_git(repo, "config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$", check=False))
    base_paths = _module_paths(_git(repo, "config", "--blob", f"{sha}:.gitmodules", "--get-regexp", r"^submodule\..*\.path$", check=False))
    for name, p in base_paths.items():
        q = head_paths.get(name)
        if q and q != p and p in base_links and p not in head_links and q in head_links:
            pairs.append((p, q))
    for p, q in pairs:
        sub, commit = repo / q, base_links[p]
        if not _has_commit(sub, commit):
            continue
        if old + p != new + q:  # moved here or in a submodule above: every file moves with it
            for rel in _git(sub, "ls-tree", "-r", "-z", "--name-only", commit, check=False).split("\0"):
                if rel:
                    renames[f"{old}{p}/{rel}"] = f"{new}{q}/{rel}"
        renames.update(_renames(sub, commit, f"{new}{q}/", f"{old}{p}/"))
    return renames


def _area_texts(tree: Tree) -> Dict[str, str]:
    return {p: text for p in sorted(tree.files) if is_area_file(p) and (text := tree.read(p)) is not None}


# What a capability box can be sized by. Each is a per-file count from Srcly's scan, allocated the
# same way: a file gives ``value / k`` to each of its ``k`` claimants, so every measure adds up.
MEASURES = ("loc", "complexity", "functions", "files")
Sizes = Dict[str, Dict[str, Optional[int]]]  # path → measure → value; None: the scan did not measure it


def eligible_sizes(root: Path, verbose: bool = False) -> Sizes:
    """Repo-relative path → its measures, for every file in Srcly's scan whose file class is ``code``."""
    from app.services import cache
    from app.services.reporting import load_or_scan

    data, *_ = load_or_scan(root, cache.fingerprint(root), verbose=verbose)
    return code_sizes(data, root)


def code_sizes(tree: Dict[str, Any], root: Path) -> Sizes:
    """
    ``eligible_sizes`` from a scan tree already in hand; its paths are absolute under ``root`` or
    relative to it. ``complexity`` is the sum of the cyclomatic complexity of the file's functions
    (the scan keeps their mean and count), ``functions`` is how many functions, methods and
    components it has, and ``files`` is 1. Complexity and functions are None for a file the scan
    does not count functions in (an unsupported language, or a file it skipped).
    """
    out: Sizes = {}
    stack = [tree]
    while stack:
        node = stack.pop()
        if node.get("type") == "file":
            p = Path(node["path"])
            rel = (p.relative_to(root) if p.is_absolute() else p).as_posix()
            if file_classes.classify(rel, root)[0] == "code":
                m = node.get("metrics") or {}
                count = m.get("function_count")
                out[rel] = {
                    "loc": int(m.get("loc") or 0),
                    # The scan keeps the mean and the count; their product is the sum.
                    "complexity": None if count is None else round((m.get("complexity_avg") or 0) * count),
                    "functions": count,
                    "files": 1,
                }
            continue
        stack.extend(node.get("children") or [])
    return out


class _Anchors:
    """``only:`` lookups for one tree. Builds declaration and test-title tables on demand."""

    def __init__(self, root: Path, tree: Tree, rels: Set[str]):
        self.tree = tree
        supported = sorted(r for r in rels if r in tree.files and anchors.supported(r))
        self.decls = anchors.declarations(root, supported) if supported else {}
        self.titles: Dict[str, Dict[str, List[anchors.Anchor]]] = {}

    def candidates(self, rel: str, name: str, tests: bool) -> List[anchors.Anchor]:
        found = list(self.decls.get(rel, {}).get(name, []))
        if tests and not rel.endswith(".py"):
            if rel not in self.titles:
                self.titles[rel] = anchors.test_titles(self.tree.read(rel) or "", rel)
            found += self.titles[rel].get(name, [])
        return found


def _anchor_index(root: Path, tree: Tree, rels: Set[str], materialize: bool) -> _Anchors:
    """Anchors over ``tree``. A base tree is written to a temp folder first, so both sides use one extractor."""
    if not materialize:
        return _Anchors(root, tree, rels)
    with tempfile.TemporaryDirectory(prefix="srcly-capabilities-") as tmp:
        tmp_root = Path(tmp)
        for rel in rels:
            text = tree.read(rel)
            if text is None or not anchors.supported(rel):
                continue
            dest = tmp_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
        # Declarations are read here, while the folder exists; test titles read the tree itself later.
        return _Anchors(tmp_root, tree, rels)


def _missing_hint(path: str, files: Set[str], renames: Dict[str, str]) -> Optional[str]:
    if set("*?[]{}") & set(path) and any(fnmatch.fnmatchcase(f, path) for f in files):
        return "globs are not allowed; name each file"
    if path in renames:
        return f"Git renamed it to {renames[path]}; rebind the path"
    lower = path.lower()
    same = sorted(f for f in files if f.lower() == lower)
    if same:
        return f"the file is {same[0]} (paths are case-sensitive)"
    if any(f.startswith(path + "/") for f in files):
        return "this is a folder; name each file instead"
    return None


def _split_title(ref: Ref, name: str, idx: _Anchors) -> str | None:
    """A name that is one piece of a title with commas in it: `only: [a, b, and c]` is three items. The joined
    run of adjacent items (with ", ") that names a real declaration or test title, when the run holds ``name``."""
    names = ref.only or []
    at = [i for i, n in enumerate(names) if n == name]
    if not at:
        return None
    for start in range(len(names)):
        for end in range(len(names), start + 1, -1):
            if not start <= at[0] < end:
                continue
            joined = ", ".join(names[start:end])
            if idx.candidates(ref.path, joined, ref.role == "tests"):
                return joined
    return None


def _resolve_ref(root: Path, ref: Ref, head: Tree, idx: _Anchors) -> Dict[str, Any]:
    """The resolved form of one reference at head, for the JSON and the rules."""
    out: Dict[str, Any] = {"role": ref.role, "path": ref.path, "exists": ref.path in head.files}
    if ref.scope:
        out["scope"] = ref.scope
    if out["exists"]:
        out["class"] = file_classes.classify(ref.path, root)[0]
    if ref.only is not None:
        out["only"] = []
        for name in ref.only:
            cands = idx.candidates(ref.path, name, ref.role == "tests") if out["exists"] else []
            out["only"].append(
                {
                    "name": name,
                    "resolved": cands[0].to_json() if len(cands) == 1 else None,
                    "candidates": [c.to_json() for c in cands] if len(cands) != 1 else [],
                }
            )
    out["resolves"] = out["exists"] and all(a["resolved"] for a in out.get("only", []))
    # A tests link counts only when it is a test or fixture file; a README is not proof.
    if ref.role == "tests" and out.get("class") not in TEST_CLASSES:
        out["resolves"] = False
    return out


_E2E_DIRS = {"e2e", "playwright", "cypress"}


def _test_evidence(refs: List[Dict[str, Any]], head: Tree) -> Dict[str, Any]:
    """
    How much test code a node links: the distinct lines of its resolving test references (the
    named suites or cases when ``only:`` narrows a file, else the whole file), split into unit and
    end-to-end by folder (``e2e/``, ``playwright/``, ``cypress/``). A nested case inside a linked
    suite adds no lines. A size of what is linked, not coverage.
    """
    lines: Dict[str, Set[int]] = {}
    for r in refs:
        if r["role"] != "tests" or not r["resolves"]:
            continue
        seen = lines.setdefault(r["path"], set())
        if r.get("only"):
            for a in r["only"]:
                seen.update(range(a["resolved"]["line"], a["resolved"]["end_line"] + 1))
        else:
            seen.update(range(1, len((head.read(r["path"]) or "").splitlines()) + 1))
    unit = e2e = 0
    for path, seen in lines.items():
        if _E2E_DIRS & set(path.split("/")[:-1]):
            e2e += len(seen)
        else:
            unit += len(seen)
    return {"unit_lines": unit, "e2e_lines": e2e}


def check(
    root: Path,
    base: Optional[str] = DEFAULT_BASE,
    *,
    verbose: bool = False,
    sizes: Optional[Sizes] = None,
    exact_base: bool = False,
    graph_rules: bool = True,
) -> Dict[str, Any]:
    """
    The full check of ``root`` against ``base`` as one JSON-ready result. The base rules read the
    merge base of HEAD with ``base``; ``exact_base`` reads ``base`` itself, for a caller that diffs it.
    ``graph_rules=False`` skips the warnings that read the import graph (``unbacked-use`` and map
    quality), which take seconds on a big repo with no cache: ``report.md`` shows neither.
    """
    root = root.resolve()
    top = Path(_git(root, "rev-parse", "--show-toplevel").strip()).resolve()
    if top != root:
        raise SystemExit(f"run it on the repository root ({top}), not a folder inside it")

    head = _head_tree(root)
    base_info, base_note = _resolve_base(root, base, exact_base)
    base_tree = _base_tree(root, base_info["sha"]) if base_info else None
    renames = _renames(root, base_info["sha"]) if base_info else {}

    if base is not None and base_info is None:
        diags_base = [Diagnostic("base-missing", "error", f"cannot compare with base: {base_note}", suggestion="fetch the base ref, pass --base <ref>, or --no-base to skip the base rules")]
    else:
        diags_base = []
    head_texts = _area_texts(head)
    base_texts = _area_texts(base_tree) if base_tree else {}
    diags: List[Diagnostic] = list(diags_base)
    for p in sorted(head.files):
        if p.startswith(AREA_DIR + "/") and p.count("/") == AREA_DIR.count("/") + 1 and not is_area_file(p):
            diags.append(Diagnostic("invalid-data", "warning", "not read: area files end in .yaml", file=p))
        elif p.startswith(GUIDE_DIR + "/") and p.count("/") == GUIDE_DIR.count("/") + 1 and not is_guide_file(p):
            diags.append(Diagnostic("invalid-data", "warning", "not read: guide files end in .yaml", file=p))

    for p in sorted(head.files):
        if is_area_file(p) and p not in head_texts:
            diags.append(Diagnostic("invalid-data", "error", "the area file resolves outside the repository; it is not read", file=p))

    result: Dict[str, Any] = {
        "root": str(root),
        "base": base_info,
        "base_note": base_note,
        "area_files": sorted(head_texts),
    }
    descs: Dict[str, Optional[str]] = {}

    def desc(rel: str) -> Optional[str]:
        if rel not in descs:
            data = summaries.read_bytes(root, rel) if describe.supported(rel) else None
            descs[rel] = describe.description(data, rel) if data is not None else None
        return descs[rel]

    # Through the reader that stays in the repo: a guide symlinked to a file outside it is not read.
    guide_texts = {p: summaries.decode(data) for p in sorted(head.files) if is_guide_file(p) and (data := summaries.read_bytes(root, p)) is not None}
    for p in sorted(head.files):
        if is_guide_file(p) and p not in guide_texts:
            diags.append(Diagnostic("invalid-data", "error", "the guide file resolves outside the repository; it is not read", file=p))
    guides, guide_diags = load_guides(guide_texts)
    # A guide anchor is read only through the same reader: a path that resolves outside the repo is
    # never handed to a parser, so neither its text nor its declarations reach the result.
    outside = {
        r.path for g in guides for sec in g.sections for r in sec.code if r.path in head.files and summaries.read_bytes(root, r.path) is None
    }
    guide_rels = {r.path for g in guides for sec in g.sections for r in sec.code if r.only is not None and r.path not in outside}
    diags.extend(guide_diags)

    if not head_texts:
        if base_texts:
            diags.append(Diagnostic("map-removed", "error", f"base had {len(base_texts)} area files under {AREA_DIR}/ and head has none"))
        # How big the mapping job is: the first number someone needs before writing any YAML.
        measures = eligible_sizes(root, verbose=verbose) if sizes is None else sizes
        measures = {p: v for p, v in measures.items() if p in head.files}
        # A guide with no map still names code; its references are checked all the same.
        if guides:
            empty = CapabilityMap({}, [], [])
            result["guides"] = _check_guides(root, guides, empty, head, _anchor_index(root, head, guide_rels, materialize=False), renames, desc, outside, diags)
        result.update(
            status="no-map",
            ok=not any(d.severity == "error" for d in diags),
            diagnostics=[d.to_json() for d in diags],
            nodes=[],
            loc={"eligible": sum(v["loc"] for v in measures.values()), "eligible_files": len(measures)},
            measures=_size(load({}), {}, {}, measures)[1],  # all of it unclaimed
            unclaimed=_unclaimed(measures, {}, set()),
        )
        return result

    cmap = load(head_texts)
    diags.extend(cmap.diagnostics)
    base_map = load(base_texts) if base_texts else None
    measures = eligible_sizes(root, verbose=verbose) if sizes is None else sizes
    # One inventory for every rule: a file Git does not list (ignored, or in a submodule that is not
    # checked out) is not eligible. ``sizes`` is LOC, which the rules and messages use.
    measures = {p: v for p, v in measures.items() if p in head.files}
    sizes = {p: v["loc"] for p, v in measures.items()}

    # Every path an `only:` must resolve in, on each side.
    head_rels = {r.path for n in cmap.nodes.values() for r in n.refs if r.only is not None}
    head_rels |= guide_rels
    base_tests: List[Tuple[Capability, Ref]] = []
    if base_map is not None:
        base_tests = [(n, r) for n in base_map.nodes.values() for r in n.role("tests") if r.path in base_tree.files]
        head_rels |= {renames.get(r.path, r.path) for _, r in base_tests if r.only is not None}
    head_idx = _anchor_index(root, head, head_rels, materialize=False)

    resolved = {cid: [_resolve_ref(root, r, head, head_idx) for r in n.refs] for cid, n in cmap.nodes.items()}
    nodes_json: Dict[str, Dict[str, Any]] = {}
    for cid, n in cmap.nodes.items():
        refs = resolved[cid]
        # End-to-end tests an ancestor marks scope: subtree; they count for missing-test, apart from own lines.
        inherited = [(a, res) for a in cmap.ancestors(cid) for res in resolved[a] if res.get("scope")]
        for res in refs:
            if res["path"] in measures:  # whole-file measures, so a reader can see where the code is
                res.update(measures[res["path"]])
            if res["exists"] and (text := desc(res["path"])):
                res["description"] = text
        for r, res in zip(n.refs, refs):
            if not res["exists"]:
                diags.append(
                    Diagnostic(
                        "stale-pointer",
                        "error",
                        f"{r.role}: {r.path} is not a file at head",
                        file=n.file,
                        node=cid,
                        path=r.path,
                        suggestion=_missing_hint(r.path, head.files, renames),
                    )
                )
                continue
            for a in res.get("only", []):
                if a["resolved"]:
                    continue
                what = "declaration or test title" if r.role == "tests" else "declaration"
                if a["candidates"]:
                    lines = ", ".join(f"{c['detail']} at line {c['line']}" for c in a["candidates"])
                    msg = f"{r.role}: only {a['name']!r} matches {len(a['candidates'])} of them in {r.path} ({lines})"
                    hint = "use the qualified name (Class.method) or rename one"
                else:
                    msg = f"{r.role}: only {a['name']!r} matches no {what} in {r.path}"
                    hint = None if anchors.supported(r.path) else "only: works in TS, JS and Python files"
                    if (joined := _split_title(r, a["name"], head_idx)) is not None:
                        hint = f"quote it: the adjacent only items joined with \", \" are the title {joined!r}; a comma inside `[ ]` split it. Write the list as `- \"{joined}\"` on its own line"
                diags.append(Diagnostic("stale-pointer", "error", msg, file=n.file, node=cid, path=r.path, suggestion=hint))
            cls = res["class"]
            if r.role in CODE_ROLES and r.path not in sizes:
                diags.append(
                    Diagnostic("not-code", "warning", f"{r.role}: {r.path} is {cls}, not eligible code; it adds no LOC", file=n.file, node=cid, path=r.path)
                )
            if r.role == "tests" and cls not in TEST_CLASSES:
                diags.append(Diagnostic("not-a-test", "warning", f"tests: {r.path} is {cls}, not a test file; it does not count as a test", file=n.file, node=cid, path=r.path))
        for d in n.docs:
            if d not in head.files:
                diags.append(
                    Diagnostic("stale-pointer", "error", f"docs: {d} is not a file at head", file=n.file, node=cid, path=d, suggestion=_missing_hint(d, head.files, renames))
                )
        tests = [res for res in refs if res["role"] == "tests"]
        proven_above = [(a, r) for a, r in inherited if r["resolves"]]  # a README or stale path proves nothing
        if n.state == "untested" and proven_above:
            diags.append(
                Diagnostic(
                    "invalid-data",
                    "error",
                    f"state: untested, but it inherits {proven_above[0][1]['path']} from {proven_above[0][0]} (scope: subtree); remove the state and its reason",
                    file=n.file,
                    node=cid,
                )
            )
        elif n.state == "untested" and n.code_paths():
            # Declared on purpose: a warning, so the map can be complete without borrowing a test.
            diags.append(Diagnostic("missing-test", "warning", f"untested: {n.reason}", file=n.file, node=cid))
        elif n.state == "built" and n.code_paths() and not any(t["resolves"] for t in tests + [r for _, r in inherited]):
            diags.append(
                Diagnostic(
                    "missing-test",
                    "error",
                    "claims code but has no test reference that resolves" if tests else "claims code but links no test",
                    file=n.file,
                    node=cid,
                    suggestion="add a tests entry; state: planned if it is not built yet; or state: untested with a reason",
                )
            )
        nodes_json[cid] = {
            "_evidence": _test_evidence(refs, head),
            "_inherited": {
                "inherited_lines": sum(_test_evidence([r for _, r in inherited], head).values()),
                "inherited_from": [{"node": a, "path": r["path"], "resolves": r["resolves"]} for a, r in inherited],
            },
            "id": cid,
            "file": n.file,
            "title": n.title,
            "promise": n.promise,
            "how": n.how,
            "parent": n.parent,
            "order": n.order,
            "children": list(n.children),
            "state": n.state,
            "reason": n.reason,
            "tasks": list(n.tasks),
            "refs": refs,
            "docs": list(n.docs),
            "uses": dict(n.uses),
            # The node's own claimed code files that state what they do (#531).
            "descriptions": _described([p for p in n.code_paths() if p in sizes], desc),
        }

    # Unclaimed new code: added since base, eligible, and no code claim at head.
    claimants: Dict[str, List[str]] = {}
    for cid, n in cmap.nodes.items():
        for p in n.code_paths():
            claimants.setdefault(p, []).append(cid)
    renamed_to = set(renames.values())
    added: Set[str] = set()
    if base_tree is not None:
        added = {
            p for p in head.files - base_tree.files if p in sizes and p not in renamed_to and not p.startswith(base_tree.unknown)
        }
        for p in sorted(added):
            if p not in claimants:
                diags.append(
                    Diagnostic(
                        "unclaimed-new-code",
                        "error",
                        f"{p} ({sizes[p]} LOC) is new since base and no capability claims it",
                        path=p,
                        suggestion="add it to the entry or implementation of the capability it serves",
                    )
                )

    # Deleted tests: what the base map linked and head no longer has.
    if base_map is not None:
        base_rels = {r.path for _, r in base_tests if r.only is not None}
        base_idx = _anchor_index(root, base_tree, base_rels, materialize=True)

        def lost(n: Any, r: Any, message: str, path: str) -> None:
            diags.append(Diagnostic("deleted-test", "review", message, file=n.file, node=n.id, path=path))
            if r.scope == "subtree":  # every descendant in the base map inherited it
                for c in sorted(c for c in base_map.nodes if n.id in base_map.ancestors(c)):
                    note = f"{message}; {c} inherited it from {n.id} (scope: subtree)"
                    diags.append(Diagnostic("deleted-test", "review", note, file=base_map.nodes[c].file, node=c, path=path))

        for n, r in base_tests:
            now = renames.get(r.path, r.path)
            if now not in head.files:
                lost(n, r, f"the linked test file {r.path} was deleted", r.path)
                continue
            for name in r.only or []:
                if len(base_idx.candidates(r.path, name, True)) == 1 and not head_idx.candidates(now, name, True):
                    lost(n, r, f"the linked test {name!r} in {now} was deleted", now)

    if graph_rules:
        diags.extend(_unbacked_uses(root, cmap, nodes_json))
    guides_json = _check_guides(root, guides, cmap, head, head_idx, renames, desc, outside, diags)
    config = srcly_config.load(root)
    layer, layer_diags = layer_reader(cmap, config)
    diags.extend(layer_diags)
    for node in nodes_json.values():
        for res in node["refs"]:
            res["layer"] = layer(res["path"])  # null: unlayered, or no [layers] at all
    layer_of = {p: layer(p) for p in sizes} if config.layers else None
    loc, by_measure = _size(cmap, nodes_json, claimants, measures, layer_of)
    next_fixes: List[Dict[str, Any]] = []
    if graph_rules:
        quality_diags, next_fixes = quality.assess(root, cmap, nodes_json, claimants, sizes)
        diags.extend(quality_diags)
    unclaimed = _unclaimed(measures, claimants, added)
    shared = sorted(
        ({"path": p, "loc": sizes[p], "owners": owners} for p, owners in claimants.items() if p in sizes and len(owners) > 1),
        key=lambda x: (-x["loc"], x["path"]),
    )
    order = _tree_order(cmap)
    result.update(
        status="checked",
        ok=not any(d.severity == "error" for d in diags),
        counts={sev: sum(d.severity == sev for d in diags) for sev in ("error", "review", "warning")},
        loc=loc,
        measures=by_measure,
        nodes=[nodes_json[i] for i in order],
        roots=[i for i in order if i in cmap.roots()],
        diagnostics=[d.to_json() for d in diags],
        unclaimed=unclaimed,
        shared=shared,
        next_fixes=next_fixes,
        descriptions=_described([p for p in sizes if p in claimants], desc),
        guides=guides_json,
        # The `[layers]` rules from srcly.toml, in file order; None when it has none (the view hides the Layer lens).
        layers=[{"name": name, "globs": list(globs)} for name, globs in config.layers] or None,
        config_errors=list(config.errors),
    )
    summaries.annotate(root, result)
    return result


def layer_reader(cmap: CapabilityMap, config: srcly_config.Config) -> Tuple[Callable[[str], Optional[str]], List[Diagnostic]]:
    """The one rule for a file's layer: its ref's ``layer:``, else the first ``[layers]`` glob, else None."""
    placed, diags = _layer_overrides(cmap, config)

    def layer(p: str) -> Optional[str]:
        return (placed.get(p) or config.layer(p)) if config.layers else None

    return layer, diags


def _layer_overrides(cmap: CapabilityMap, config: srcly_config.Config) -> Tuple[Dict[str, str], List[Diagnostic]]:
    """``{path: layer}`` from the ``layer:`` on code refs, which wins over the ``[layers]`` globs.

    A layer places the whole file, so two refs that place one file in two layers are an error, and
    the first one in file order is kept. A name that is not a ``[layers]`` entry is an error too.
    """
    names = [name for name, _ in config.layers]
    placed: Dict[str, str] = {}
    diags: List[Diagnostic] = []
    for n in cmap.nodes.values():
        for r in n.refs:
            if r.layer is None:
                continue
            if r.layer not in names:
                hint = f"use one of: {', '.join(names)}" if names else "add a [layers] table to srcly.toml"
                diags.append(Diagnostic("invalid-data", "error", f"{r.role}: layer {r.layer!r} is not a [layers] entry in srcly.toml", file=n.file, node=n.id, path=r.path, suggestion=hint))
                continue
            first = placed.setdefault(r.path, r.layer)
            if first != r.layer:
                diags.append(Diagnostic("invalid-data", "error", f"{r.role}: {r.path} is placed in layer {first!r} by another ref and {r.layer!r} here; a file has one layer", file=n.file, node=n.id, path=r.path))
    return placed, diags


def _unbacked_uses(root: Path, cmap: CapabilityMap, nodes_json: Dict[str, Dict[str, Any]]) -> List[Diagnostic]:
    """A ``uses:`` label with no import behind it. The import graph is built only when a map has a label."""
    labeled = [n for n in cmap.nodes.values() if n.uses]
    if not labeled:
        return []
    from app.services.capabilities.lenses import capability_edges

    edges = capability_edges(root, list(nodes_json.values()))
    if edges["status"] != "ok":
        return [Diagnostic("unbacked-use", "warning", f"uses: labels are not checked: {edges['reason']}", file=n.file, node=n.id) for n in labeled]
    pairs = {(e["from"], e["to"]) for e in edges["edges"]}

    def under(cid: str) -> List[str]:
        return [cid, *(d for c in cmap.nodes[cid].children for d in under(c))]

    out = []
    for n in labeled:
        for target in n.uses:
            # An area's label is backed by any import between the two subtrees.
            if not any((a, b) in pairs for a in under(n.id) for b in under(target)):
                out.append(
                    Diagnostic(
                        "unbacked-use",
                        "warning",
                        f"uses: {target} has no import behind it: no file of {n.id} imports a file of {target}",
                        file=n.file,
                        node=n.id,
                        suggestion="remove the label, or claim the importing file",
                    )
                )
    return out


def _described(paths: List[str], desc: Callable[[str], Optional[str]]) -> Dict[str, int]:
    return {"files": len(paths), "described": sum(desc(p) is not None for p in paths)}


def _check_guides(
    root: Path,
    guides: List[Guide],
    cmap: CapabilityMap,
    head: Tree,
    idx: _Anchors,
    renames: Dict[str, str],
    desc: Callable[[str], Optional[str]],
    outside: Set[str],
    diags: List[Diagnostic],
) -> List[Dict[str, Any]]:
    """
    Each guide with its references resolved at head (#527). A capability ID must be in the map; a code
    path must be a file, and each ``only:`` name one declaration (or, in a test file, one test title).
    A reference that does not resolve is a ``stale-guide-ref`` error. Each section's ``nodes`` lists the
    capabilities it shows, in order: its IDs, then the capabilities that claim its code (for an
    ``only:`` anchor, those that claim the whole file or share a name with it).
    """
    out: List[Dict[str, Any]] = []
    for g in guides:
        sections = []
        for sec in g.sections:
            where = f"guide {g.id}, section {sec.title!r}"
            shows: List[str] = []
            caps = []
            for cid in sec.capabilities:
                ok = cid in cmap.nodes
                caps.append({"id": cid, "resolves": ok})
                if ok:
                    shows.append(cid)
                    continue
                close = difflib.get_close_matches(cid, list(cmap.nodes), n=1)
                diags.append(
                    Diagnostic(
                        "stale-guide-ref",
                        "error",
                        f"{where}: capability {cid!r} is not in the map",
                        file=g.file,
                        suggestion=f"did you mean {close[0]!r}?" if close else None,
                    )
                )
            code = []
            for r in sec.code:
                if r.path in outside:
                    code.append({"role": "code", "path": r.path, "exists": True, "resolves": False, "outside": True, "claimants": []})
                    diags.append(
                        Diagnostic("stale-guide-ref", "error", f"{where}: {r.path} resolves outside the repository; it is not read", file=g.file, path=r.path)
                    )
                    continue
                # Test titles only in a TS/JS test file; elsewhere an `only:` name must be a declaration.
                is_test = r.path in head.files and file_classes.classify(r.path, root)[0] in TEST_CLASSES and anchors.supported(r.path) and not r.path.endswith(".py")
                res = _resolve_ref(root, Ref("tests" if is_test else "code", r.path, r.only), head, idx)
                res["role"] = "code"
                res["resolves"] = res["exists"] and all(a["resolved"] for a in res.get("only", []))
                if res["exists"] and (text := desc(r.path)):
                    res["description"] = text
                res["claimants"] = [
                    n.id
                    for n in cmap.nodes.values()
                    if any(x.role in CODE_ROLES and x.path == r.path and (x.only is None or r.only is None or set(x.only) & set(r.only)) for x in n.refs)
                ]
                code.append(res)
                if not res["exists"]:
                    diags.append(
                        Diagnostic(
                            "stale-guide-ref",
                            "error",
                            f"{where}: {r.path} is not a file at head",
                            file=g.file,
                            path=r.path,
                            suggestion=_missing_hint(r.path, head.files, renames),
                        )
                    )
                    continue
                for a in res.get("only", []):
                    if not a["resolved"]:
                        n_c = len(a["candidates"])
                        what = f"matches {n_c} of them" if n_c else "matches nothing"
                        diags.append(
                            Diagnostic("stale-guide-ref", "error", f"{where}: only {a['name']!r} {what} in {r.path}", file=g.file, path=r.path)
                        )
                if res["resolves"]:
                    shows.extend(res["claimants"])
            sections.append({"title": sec.title, "text": sec.text, "capabilities": caps, "code": code, "nodes": list(dict.fromkeys(shows))})
        out.append({"id": g.id, "file": g.file, "title": g.title, "intro": g.intro, "sections": sections})
    return out


def _unclaimed(measures: Sizes, claimants: Dict[str, List[str]], added: Set[str]) -> List[Dict[str, Any]]:
    """Each eligible file no capability claims, with its measures, largest LOC first."""
    rows = ({"path": p, **v, "new": p in added} for p, v in measures.items() if p not in claimants)
    return sorted(rows, key=lambda x: (-x["loc"], x["path"]))


def _measure_lines(result: Dict[str, Any]) -> List[str]:
    """One invariant line per measure beyond LOC, with how many files the scan could not measure."""
    lines = []
    for m, label in (("complexity", "Complexity (summed)"), ("functions", "Functions"), ("files", "Files")):
        t = (result.get("measures") or {}).get(m)
        if t:
            lines.append(
                f"{label}: {t['eligible']:,} in all. Claimed {t['claimed']:,.0f}; unclaimed {t['unclaimed']:,}. "
                + ("Totals + unclaimed = eligible." if t["invariant_holds"] else "TOTALS DO NOT ADD UP.")
                + (f" {t['unmeasured_files']:,} files not measured." if t.get("unmeasured_files") else "")
            )
    return lines


def _tree_order(cmap: CapabilityMap) -> List[str]:
    """IDs depth-first from each root, in file order."""
    out: List[str] = []

    def walk(cid: str) -> None:
        out.append(cid)
        for c in cmap.nodes[cid].children:
            walk(c)

    for r in cmap.roots():
        walk(r)
    return out


def _size(
    cmap: CapabilityMap,
    nodes_json: Dict[str, Dict[str, Any]],
    claimants: Dict[str, List[str]],
    measures: Sizes,
    layer_of: Optional[Dict[str, Optional[str]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Allocate every measure to the nodes. Returns the LOC totals and each measure's totals.

    With ``layer_of`` (path → ``[layers]`` name, None when no rule matches), each node's ``loc`` also
    splits its rolled-up total by layer: ``layers`` + ``unlayered`` = ``total``.
    """
    by_measure: Dict[str, Any] = {}
    alloc: Dict[str, Dict[str, Tuple[Fraction, Fraction]]] = {}  # measure → node → (direct, total)
    for m in MEASURES:
        direct: Dict[str, Fraction] = {cid: Fraction(0) for cid in cmap.nodes}
        for p, owners in claimants.items():
            if p in measures:
                for cid in owners:
                    direct[cid] += Fraction(measures[p][m] or 0, len(owners))
        total: Dict[str, Fraction] = {}

        def roll(cid: str) -> Fraction:
            if cid not in total:
                total[cid] = direct[cid] + sum((roll(c) for c in cmap.nodes[cid].children), Fraction(0))
            return total[cid]

        claimed = sum((roll(r) for r in cmap.roots()), Fraction(0))
        eligible = sum(v[m] or 0 for v in measures.values())
        unclaimed = sum(v[m] or 0 for p, v in measures.items() if p not in claimants)
        if claimed + unclaimed != eligible:
            raise AssertionError(f"capability {m} {float(claimed)} + unclaimed {unclaimed} != eligible {eligible}")
        alloc[m] = {cid: (direct[cid], roll(cid)) for cid in cmap.nodes}
        by_measure[m] = {
            "eligible": eligible,
            "claimed": float(claimed),
            "claimed_exact": [claimed.numerator, claimed.denominator],
            "unclaimed": unclaimed,
            "invariant_holds": True,
            # Eligible files the scan has no value for; they add 0, so the totals undercount by them.
            "unmeasured_files": sum(v[m] is None for v in measures.values()),
        }
    # LOC per layer, rolled up the tree the same way as the totals.
    mixes: Dict[str, Dict[Optional[str], Fraction]] = {}
    if layer_of is not None:
        own: Dict[str, Dict[Optional[str], Fraction]] = {cid: {} for cid in cmap.nodes}
        for p, owners in claimants.items():
            if p in measures:
                key = layer_of.get(p)
                for cid in owners:
                    own[cid][key] = own[cid].get(key, Fraction(0)) + Fraction(measures[p]["loc"] or 0, len(owners))

        def roll_mix(cid: str) -> Dict[Optional[str], Fraction]:
            if cid not in mixes:
                mix = dict(own[cid])
                for c in cmap.nodes[cid].children:
                    for k, v in roll_mix(c).items():
                        mix[k] = mix.get(k, Fraction(0)) + v
                mixes[cid] = mix
            return mixes[cid]

        for cid in cmap.nodes:
            roll_mix(cid)
    for cid, n in cmap.nodes.items():
        files = [p for p in n.code_paths() if p in measures]
        direct, total = alloc["loc"][cid]
        nodes_json[cid]["loc"] = {
            "direct": float(direct),
            "total": float(total),
            # Exact shares for a consumer that checks conservation: [numerator, denominator].
            "total_exact": [total.numerator, total.denominator],
            "files": len(files),
            "shared_files": sum(len(claimants[p]) > 1 for p in files),
        }
        nodes_json[cid]["measures"] = {m: {"direct": float(alloc[m][cid][0]), "total": float(alloc[m][cid][1])} for m in MEASURES}
        if layer_of is not None:
            mix = mixes[cid]
            nodes_json[cid]["loc"]["layers"] = {k: float(v) for k, v in sorted(mix.items(), key=lambda kv: (-kv[1], str(kv[0]))) if k is not None and v}
            nodes_json[cid]["loc"]["unlayered"] = float(mix.get(None, Fraction(0)))
            # Exact shares, as total_exact: floats of thirds need not add up to the float total.
            nodes_json[cid]["loc"]["layers_exact"] = {k: [v.numerator, v.denominator] for k, v in mix.items() if k is not None and v}
            nodes_json[cid]["loc"]["unlayered_exact"] = [mix.get(None, Fraction(0)).numerator, mix.get(None, Fraction(0)).denominator]
        tests = [r for r in nodes_json[cid]["refs"] if r["role"] == "tests"]
        ev = nodes_json[cid].pop("_evidence")
        inherited = nodes_json[cid].pop("_inherited")
        lines = ev["unit_lines"] + ev["e2e_lines"]
        nodes_json[cid]["tests"] = {
            "linked": len(tests),
            "resolved": sum(r["resolves"] for r in tests),
            **ev,
            # Linked test lines per 100 allocated LOC of the node's own code; None when it claims no code.
            "lines_per_100_loc": round(100 * lines / float(direct), 1) if direct else None,
            # Lines of an ancestor's scope: subtree tests: "covered end to end", never in the density above.
            **inherited,
        }
    loc = by_measure["loc"]
    claimed_files = sum(p in claimants for p in measures)
    return {
        **{k: loc[k] for k in ("eligible", "claimed", "claimed_exact", "unclaimed")},
        "eligible_files": len(measures),
        "claimed_files": claimed_files,
        "unclaimed_files": len(measures) - claimed_files,
        "claimed_pct": round(100 * loc["claimed"] / loc["eligible"], 1) if loc["eligible"] else None,
        "invariant": "capability totals + unclaimed = eligible",
        "invariant_holds": True,
    }, by_measure


SCHEMA_URL = "https://github.com/byronwall/srcly/blob/main/docs/capabilities.md"
RECIPE_URL = "https://github.com/byronwall/srcly/blob/main/skills/srcly-capabilities/SKILL.md"


def render(result: Dict[str, Any], *, unclaimed_limit: int = 15) -> str:
    """The check as text: the verdict and diagnostics first, then each capability's size and tests."""
    lines: List[str] = []
    if result["status"] == "no-map":
        loc = result.get("loc") or {}
        lines.append(f"No area files under {AREA_DIR}/; nothing to check.")
        if loc:
            lines.append(f"Code to map: {loc['eligible']:,} LOC in {loc['eligible_files']:,} files.")
            lines.extend(_measure_lines(result))
        lines.append(f"Start a map: {SCHEMA_URL} (schema), {RECIPE_URL} (agent recipe).")
    else:
        loc = result["loc"]
        lines.append(f"Capabilities: {len(result['nodes'])} in {len(result['area_files'])} area files ({AREA_DIR}/)")
    b = result.get("base")
    lines.append(f"Base: {b['ref']} merge base {b['sha'][:10]}" if b else f"Base: none ({result.get('base_note')}); new-code and deleted-test rules skipped")
    if result["status"] == "checked":
        lines.append(
            f"Code: {loc['eligible']:,} LOC in {loc['eligible_files']:,} files. "
            f"Claimed {loc['claimed']:,.0f} LOC ({loc['claimed_pct']}%, {loc['claimed_files']:,} files); "
            f"unclaimed {loc['unclaimed']:,} LOC ({loc['unclaimed_files']:,} files). "
            + ("Totals + unclaimed = eligible." if loc["invariant_holds"] else "TOTALS DO NOT ADD UP.")
        )
        lines.extend(_measure_lines(result))
    by_sev: Dict[str, List[Dict[str, Any]]] = {}
    for d in result["diagnostics"]:
        by_sev.setdefault(d["severity"], []).append(d)
    for sev, label in (("error", "Errors"), ("review", "For review"), ("warning", "Warnings")):
        items = by_sev.get(sev, [])
        if not items:
            continue
        lines.append("")
        lines.append(f"{label} ({len(items)}):")
        # Map-quality warnings can be many: one line per rule here, the worst under "Next fixes".
        tally: Dict[str, int] = {}
        for d in items:
            if d["rule"] in quality.RULES:
                tally[d["rule"]] = tally.get(d["rule"], 0) + 1
                continue
            where = ":".join(x for x in (d.get("file"), d.get("node")) if x)
            lines.append(f"  [{d['rule']}] {where + ': ' if where else ''}{d['message']}")
            if d.get("suggestion"):
                lines.append(f"      → {d['suggestion']}")
        for rule in quality.RULES:
            if rule in tally:
                lines.append(f"  [{rule}] {tally[rule]} map-quality warnings (the worst are under Next fixes; all are in --format json)")
    if result["status"] == "checked":
        lines.append("")
        d = result["descriptions"]
        share = f" ({round(100 * d['described'] / d['files'])}%)" if d["files"] else ""
        gen = f" {d['summarized']:,} more have a generated summary ({d['stale']:,} may be stale)." if d["summarized"] else ""
        lines.append(f"Descriptions: {d['described']:,} of {d['files']:,} claimed code files state what they do{share}.{gen}")
        lines.append("")
        lines.append("Capabilities (allocated LOC, own files, tests resolved/linked, files with a description):")
        depth: Dict[str, int] = {}
        for n in result["nodes"]:
            depth[n["id"]] = depth[n["parent"]] + 1 if n["parent"] in depth else 0
            pad = "  " * (depth[n["id"]] + 1)
            t = n["tests"]
            planned = f" ({n['state']})" if n["state"] != "built" else ""
            proven = sum(i["resolves"] for i in t["inherited_from"])
            via = f" +{proven}/{len(t['inherited_from'])} inherited" if t["inherited_from"] else ""
            lines.append(
                f"{pad}{n['id']}{planned}: {n['loc']['total']:,.0f} LOC, {n['loc']['files']} files, tests {t['resolved']}/{t['linked']}{via}, described {n['descriptions']['described']}/{n['descriptions']['files']} · {n['title']}"
            )
        untested = [n for n in result["nodes"] if n["state"] == "untested"]
        if untested:
            lines.append("")
            lines.append(f"Untested on purpose ({len(untested)}, {sum(n['loc']['direct'] for n in untested):,.0f} LOC):")
            for n in untested:
                lines.append(f"  {n['id']}: {n['reason']}")
        if result.get("guides"):
            lines.append("")
            lines.append(f"Guides ({len(result['guides'])}):")
            for g in result["guides"]:
                lines.append(f"  {g['id']}: {len(g['sections'])} sections · {g['title']}")
        if result["unclaimed"]:
            lines.append("")
            lines.append(f"Largest unclaimed files ({len(result['unclaimed'])} in all):")
            for u in result["unclaimed"][:unclaimed_limit]:
                lines.append(f"  {u['loc']:>6,} {u['path']}{' (new)' if u['new'] else ''}")
    if result.get("next_fixes"):
        lines.append("")
        lines.append(f"Next fixes for the map ({len(result['next_fixes'])} of {result['counts']['warning']} warnings):")
        for i, f in enumerate(result["next_fixes"], 1):
            lines.append(f"  {i}. [{f['rule']}] {f['node']}: {f['message']}")
            lines.append(f"      → {f['suggestion']}")
    lines.append("")
    c = result.get("counts") or {"error": sum(d["severity"] == "error" for d in result["diagnostics"])}
    lines.append("PASS" if result["ok"] else f"FAIL: {c['error']} errors")
    return "\n".join(lines)


def run(root: Path, base: Optional[str], fmt: str, out: Optional[str] = None) -> int:
    result = check(root, base)
    text = json.dumps(result, indent=2) if fmt == "json" else render(result)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if result["ok"] else 1
