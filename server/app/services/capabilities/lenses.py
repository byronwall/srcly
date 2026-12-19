"""
Inputs for the Capabilities view's server-side lenses, each from the map ``check()`` already made.

Changed since: the lines changed per file between a base and a head (the working tree by default).
The view turns it into a share of each capability's allocated code, from the map it already has,
so a lens never runs the map check again.
Shape: the same lines as area × layer cells, labelled vertical, horizontal, local or mixed (``change_shape``).
Edges: the file import graph collapsed to capabilities, which Blast radius and the inspector read.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.services.compare.git_refs import GitError, default_branch, run_git


def _resolve_base(root: Path, base: str, head: Optional[str]) -> Tuple[str, str]:
    """``(sha, label)`` for a preset or a ref. ``pr``: the merge base with the default branch; ``commit``: the head's parent."""
    tip = head or "HEAD"
    if base == "pr":
        branch = default_branch(root)
        return run_git(root, "merge-base", branch, tip).strip(), branch
    if base == "commit":
        return run_git(root, "rev-parse", "--verify", "--quiet", f"{tip}^{{commit}}^").strip(), "the last commit"
    if base == "week":
        # A week before the head's own date: an old head (a PR's tip, a release) would otherwise get an empty range.
        cutoff = f"{int(run_git(root, 'log', '-1', '--format=%ct', tip).strip()) - 7 * 86400}" if head else "7 days ago"
        sha = run_git(root, "rev-list", "-1", "--first-parent", f"--before={cutoff}", tip).strip()
        if not sha:
            raise GitError("no commit is older than 7 days")
        return sha, "7 days before the head" if head else "7 days ago"
    try:
        return run_git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").strip(), base
    except GitError:
        raise GitError(f"{base} is not a commit in this repository") from None


def changed_files(root: Path, base: str = "pr", head: Optional[str] = None) -> Dict[str, Any]:
    """``{status: ok, base, head, files: {path: [added, deleted]}}``, or ``unavailable`` with the reason.

    Binary files are left out. A moved file counts only the lines its move edited, at its new path.
    Against the working tree, an untracked file that Git does not ignore counts as all
    added lines, as the map check reads it: a new file is part of the change before ``git add``. If the
    base tracks the same path, only the lines that differ from the base count.
    """
    try:
        sha, label = _resolve_base(root, base, head)
        if not sha:
            raise GitError(f"{base} is not a commit")
        out = run_git(root, "diff", "--numstat", "-z", "--find-renames", sha, *([head] if head else []))
        subject = run_git(root, "log", "-1", "--format=%s", sha).strip()
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "changed", "reason": str(exc).strip() or f"Git could not compare with {base}"}
    files: Dict[str, list] = {}
    tokens = out.split("\0")
    i = 0
    while i < len(tokens):
        parts = tokens[i].lstrip("\n").split("\t")
        if len(parts) != 3:
            i += 1
            continue
        moved = not parts[2]  # a rename: the old and new paths follow as their own tokens
        path = tokens[i + 2] if moved else parts[2]
        i += 3 if moved else 1
        if parts[0] != "-" and (not moved or parts[0] != "0" or parts[1] != "0"):  # a pure move changes no line
            files[path] = [int(parts[0]), int(parts[1])]
    if not head:
        try:
            untracked = run_git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
        except (GitError, subprocess.SubprocessError, OSError):
            untracked = []
        for p in untracked:
            f = root / p
            if not p or f.is_symlink() or not f.is_file():
                continue
            try:
                if p in files:  # the base tracks it, so Git read the untracked copy as deleted
                    edit = _untracked_against_base(root, sha, p)
                    if edit:
                        files[p] = edit
                    else:
                        del files[p]
                    continue
                data = f.read_bytes()
            except OSError:  # gone since the listing: a deleted file adds nothing (a tracked one stays deleted)
                continue
            if b"\0" not in data[:8000]:  # Git's binary test
                files[p] = [data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0), 0]
    return {
        "status": "ok",
        "lens": "changed",
        "base": {"ref": base, "label": label, "sha": sha, "subject": subject},
        "head": head,
        "files": files,
    }


def _untracked_against_base(root: Path, sha: str, path: str) -> Optional[list]:
    """``[added, deleted]`` from the base's blob at ``path`` to the untracked file there; None when they match."""
    old = subprocess.run(["git", "cat-file", "blob", f"{sha}:{path}"], cwd=root, capture_output=True, check=True).stdout
    with tempfile.NamedTemporaryFile() as tmp:
        tmp.write(old)
        tmp.flush()
        out = subprocess.run(["git", "diff", "--no-index", "--numstat", tmp.name, str(root / path)], cwd=root, capture_output=True, text=True).stdout
    parts = out.split("\t")
    return [int(parts[0]), int(parts[1])] if len(parts) == 3 and parts[0] != "-" else None


# The shape rule, written once: every surface (the CLI, the matrix, the map) reads change_shape()'s label.
SHAPE_SHARE = Fraction(4, 5)  # one area (or layer) holds this share of the changed lines in the map...
SHAPE_SPAN = 3  # ...across this many layers (or areas); an area that spans fewer is local
SHAPE_RULE = (
    f"vertical: one area holds {SHAPE_SHARE:.0%} or more of the changed lines in the map, across {SHAPE_SPAN} or more layers; "
    f"horizontal: one layer holds {SHAPE_SHARE:.0%} or more, across {SHAPE_SPAN} or more areas; "
    f"local: neither of those, and one area holds {SHAPE_SHARE:.0%} or more, across fewer than {SHAPE_SPAN} layers; mixed: anything else"
)
OUTSIDE = ("tests", "docs", "unmapped")


def change_shape(root: Path, changed: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """The cells a change touches and its label, from ``changed_files()`` and a ``check()`` result.

    A cell is ``area × layer``: the area is the root capability above each claimant, and the layer is
    the ref's ``layer`` (null: unlayered). A file's lines split equally among the capabilities that
    claim it as code, as its LOC does. A file the change deletes takes its claims from the map at the
    base, so removing a capability's code still lands in its area. Test and docs files, and code no capability claims, are
    ``outside`` the map and never reach a cell. ``bands`` (shared code) stay empty until they exist.
    The label is None, with a reason, when the repo has no map, no ``[layers]``, or no changed line
    in the map; unlayered lines count in the shares but are never a layer.
    """
    if changed.get("status") != "ok":
        return {**changed, "lens": "shape"}
    out: Dict[str, Any] = {"status": "ok", "lens": "shape", "base": changed["base"], "head": changed["head"], "rule": SHAPE_RULE}
    # The cells read the map as it loads; a `layer:` the check rejects falls back to the globs, so say so.
    out["map_errors"] = (result.get("counts") or {}).get("error", 0)
    nodes = {n["id"]: n for n in result.get("nodes") or []}
    area: Dict[str, str] = {}
    for cid in nodes:
        top = cid
        while nodes[top].get("parent") in nodes:
            top = nodes[top]["parent"]
        area[cid] = top
    claims: Dict[str, List[str]] = {}  # path → the area of each capability that claims it as code
    layer_of: Dict[str, Optional[str]] = {}
    for cid, n in nodes.items():
        paths = {r["path"]: r.get("layer") for r in n["refs"] if r["role"] != "tests" and r.get("exists")}
        for p, lay in paths.items():
            claims.setdefault(p, []).append(area[cid])
            layer_of[p] = lay
    from app.services import file_classes
    from app.services.capabilities.check import TEST_CLASSES

    # Code the change deletes is gone from today's map; the map at the base still says whose it was.
    gone = _gone(root, changed["head"], [p for p in changed["files"] if p not in claims])
    if gone and result.get("status") == "checked":
        for p, owned in _base_claims(root, changed["base"]["sha"], gone).items():
            for top, lay in owned:
                claims.setdefault(p, []).append(top)
                layer_of[p] = lay

    cells: Dict[Tuple[str, Optional[str]], List[Fraction]] = {}
    outside: Dict[str, Dict[str, Any]] = {k: {"files": [], "added": 0, "deleted": 0} for k in OUTSIDE}
    for path, (added, deleted) in sorted(changed["files"].items()):
        cls = file_classes.classify(path, root)[0]
        owners = claims.get(path)
        kind = "tests" if cls in TEST_CLASSES else "docs" if cls == "docs" else None if owners else "unmapped"
        if kind:
            outside[kind]["files"].append(path)
            outside[kind]["added"] += added
            outside[kind]["deleted"] += deleted
            continue
        for top in owners:
            cell = cells.setdefault((top, layer_of[path]), [Fraction(0), Fraction(0)])
            cell[0] += Fraction(added, len(owners))
            cell[1] += Fraction(deleted, len(owners))
    out["layers"] = [x["name"] for x in result["layers"]] if result.get("layers") else None
    out["cells"] = [
        {"area": a, "layer": l, "added": float(v[0]), "deleted": float(v[1])}
        for (a, l), v in sorted(cells.items(), key=lambda kv: (-(kv[1][0] + kv[1][1]), kv[0][0], str(kv[0][1])))
        if v[0] or v[1]
    ]
    out["bands"] = []
    out["outside"] = outside
    out.update(_shape_label({k: v[0] + v[1] for k, v in cells.items()}, result, out["layers"]))
    return out


def _gone(root: Path, head: Optional[str], paths: List[str]) -> Set[str]:
    """The paths that are not a file at the head (the working tree, or a ref)."""
    if not paths:
        return set()
    if not head:
        return {p for p in paths if not (root / p).is_file()}
    try:
        there = set(run_git(root, "ls-tree", "-r", "--name-only", "-z", head).split("\0"))
    except (GitError, subprocess.SubprocessError, OSError):
        return set()
    return {p for p in paths if p not in there}


def _base_claims(root: Path, sha: str, paths: Set[str]) -> Dict[str, List[Tuple[str, Optional[str]]]]:
    """For each path the base map claims as code: ``[(area, layer)]``, one per claimant, area being the
    claimant's root in the base map and layer from today's ``[layers]`` (with the base ref's ``layer:``)."""
    from app.services import srcly_config
    from app.services.capabilities import model
    from app.services.capabilities.check import layer_reader

    try:
        names = [p for p in run_git(root, "ls-tree", "--name-only", "-z", sha, model.AREA_DIR + "/").split("\0") if model.is_area_file(p)]
        texts = {p: run_git(root, "show", f"{sha}:{p}") for p in names}
    except (GitError, subprocess.SubprocessError, OSError):
        return {}
    cmap = model.load(texts)
    layer, _ = layer_reader(cmap, srcly_config.load(root))
    out: Dict[str, List[Tuple[str, Optional[str]]]] = {}
    for cid, n in cmap.nodes.items():
        top = ([cid] + cmap.ancestors(cid))[-1]
        for p in n.code_paths():
            if p in paths:
                out.setdefault(p, []).append((top, layer(p)))
    return out


def _shape_label(lines: Dict[Tuple[str, Optional[str]], Fraction], result: Dict[str, Any], layers: Optional[List[str]]) -> Dict[str, Any]:
    """The label and its evidence: the largest area's and the largest layer's share of the lines in the map."""
    total = sum(lines.values(), Fraction(0))
    by_area: Dict[str, Fraction] = {}
    by_layer: Dict[str, Fraction] = {}
    for (a, l), v in lines.items():
        by_area[a] = by_area.get(a, Fraction(0)) + v
        if l is not None:
            by_layer[l] = by_layer.get(l, Fraction(0)) + v
    out: Dict[str, Any] = {"lines": float(total), "areas": sum(v > 0 for v in by_area.values()), "layers_touched": sum(v > 0 for v in by_layer.values())}
    if result.get("status") != "checked":
        return {**out, "label": None, "shares": None, "reason": "no capability map: add docs/capabilities/*.yaml"}
    if not layers:
        return {**out, "label": None, "shares": None, "reason": "no layers yet: add a [layers] table to srcly.toml"}
    if not total:
        return {**out, "label": None, "shares": None, "reason": "no changed line is in the map"}
    # Ties break by name, so the same change always reads the same way.
    top_area = min(by_area, key=lambda a: (-by_area[a], a))
    area_span = sum(1 for (a, l), v in lines.items() if a == top_area and l is not None and v)
    shares: Dict[str, Any] = {"area": {"name": top_area, "share": float(by_area[top_area] / total), "layers": area_span}, "layer": None}
    one_area = by_area[top_area] / total >= SHAPE_SHARE
    vertical = one_area and area_span >= SHAPE_SPAN
    horizontal = False
    if by_layer:
        top_layer = min(by_layer, key=lambda l: (-by_layer[l], l))
        layer_span = sum(1 for (a, l), v in lines.items() if l == top_layer and v)
        shares["layer"] = {"name": top_layer, "share": float(by_layer[top_layer] / total), "areas": layer_span}
        horizontal = by_layer[top_layer] / total >= SHAPE_SHARE and layer_span >= SHAPE_SPAN
    if vertical and horizontal:  # only when one cell is nearly all of it: the larger share wins, vertical on a tie
        horizontal = by_layer[top_layer] > by_area[top_area]
        vertical = not horizontal
    # An area that holds the share but is not vertical spans too few layers: local, unless one layer runs across the areas.
    label = "vertical" if vertical else "horizontal" if horizontal else "local" if one_area else "mixed"
    return {**out, "label": label, "shares": shares, "reason": None}


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _pct(share: float) -> str:
    """A whole percent that never rounds a share under the cutoff up to it: "80%" under "mixed" reads as a broken rule."""
    shown = round(share * 100)
    return f"{min(shown, int(SHAPE_SHARE * 100) - 1) if share < SHAPE_SHARE else shown}%"


def render_shape(shape: Dict[str, Any]) -> str:
    if shape["status"] != "ok":
        return f"Shape not available: {shape.get('reason')}"
    b = shape["base"]
    head = shape["head"] or "the working tree"
    lines = [f"Shape of {b['sha'][:8]} ({b['label']}) → {head}: {shape['label'] or 'no label'}"]
    if shape["reason"]:
        lines.append(f"  {shape['reason']}")
    if shape["map_errors"]:
        lines.append(f"  the map has {_n(shape['map_errors'], 'error')}: run srcly capabilities check; a layer: it rejects reads as the globs' layer")
    s = shape["shares"]
    if s:
        lines.append(f"  area  {s['area']['name']}: {_pct(s['area']['share'])} of {shape['lines']:,.0f} changed lines in the map, across {_n(s['area']['layers'], 'layer')}")
        if s["layer"]:
            lines.append(f"  layer {s['layer']['name']}: {_pct(s['layer']['share'])}, across {_n(s['layer']['areas'], 'area')}")
        lines.append(f"  {_n(shape['areas'], 'area')} × {_n(shape['layers_touched'], 'layer')}")
        lines.append(f"  rule: {shape['rule']}")
    if shape["cells"]:
        lines.append("")
        lines.append("Cells (area × layer):")
        for c in shape["cells"]:
            lines.append(f"  {c['area']} × {c['layer'] or 'unlayered'}  +{c['added']:,.0f} −{c['deleted']:,.0f}")
    parts = [
        f"{k} {_n(len(o['files']), 'file')} (+{o['added']:,} −{o['deleted']:,})" for k, o in shape["outside"].items() if o["files"]
    ]
    if parts:
        lines.append("")
        lines.append("Outside the map: " + ", ".join(parts))
    return "\n".join(lines)


def run_shape(root: Path, base: str, head: Optional[str], fmt: str) -> int:
    from app.services.capabilities.check import check

    changed = changed_files(root, base, head)
    shape = change_shape(root, changed, check(root, None, graph_rules=False) if changed["status"] == "ok" else {})
    print(json.dumps(shape, indent=2) if fmt == "json" else render_shape(shape))
    return 0 if shape["status"] == "ok" else 1


def capability_edges(root: Path, nodes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Capability → capability edges from imports between their claimed code files.

    ``{status: ok, edges: [{from, to, imports, files}], importers: {file: [file]}, na: {id: reason}}``:
    ``importers`` has, for each claimed code file the graph reads, every file that imports it (an empty
    list: none; a file absent from it was not read). In ``edges``, ``from`` imports ``to``;
    ``imports`` counts distinct importing-file → imported-file pairs, and ``files`` keeps the first
    few as evidence. File level: an ``only:`` narrowing is not applied, so a shared file links every
    claimant. A capability none of whose code files the graph reads is in ``na``, never an edge count of 0.
    """
    from app.services.capabilities import links

    try:
        imports = links.imports(root)
        named = links.barrels_named(root)
    except Exception as exc:  # the graph reads every source file; any failure makes the lens unavailable, not empty
        return {"status": "unavailable", "lens": "edges", "reason": f"the import graph could not be built: {exc}"}
    read = set(imports)  # every file the graph read is a key
    claims: Dict[str, List[str]] = {}
    na: Dict[str, str] = {}
    for node in nodes:
        code = [r["path"] for r in node["refs"] if r["role"] != "tests" and r.get("exists")]
        for p in dict.fromkeys(code):
            claims.setdefault(p, []).append(node["id"])
        if code and not any(p in read for p in code):
            exts = sorted({Path(p).suffix or Path(p).name for p in code})
            na[node["id"]] = f"no import graph for {', '.join(exts)}"
    # A test file listed as implementation is still a test: what it imports uses nothing.
    tests = {r["path"] for node in nodes for r in node["refs"] if r.get("class") == "test"}
    pairs: Dict[Tuple[str, str], Set[Tuple[str, str]]] = {}
    for src, targets in imports.items():
        if src not in claims or src in tests:
            continue
        for tgt in targets & claims.keys():
            for a in claims[src]:
                for b in claims[tgt]:
                    if a != b:
                        pairs.setdefault((a, b), set()).add((src, tgt))
    edges = [
        {"from": a, "to": b, "imports": len(files), "files": [list(f) for f in sorted(files)[:5]]}
        for (a, b), files in sorted(pairs.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    importers: Dict[str, List[str]] = {p: [] for p in claims.keys() & read}
    # A file's importers include the code that names it as a barrel, though the graph's edge goes to the definer.
    for src, targets in sorted(imports.items()):
        for tgt in (targets | named.get(src, set())) & importers.keys():
            importers[tgt].append(src)
    return {"status": "ok", "lens": "edges", "edges": edges, "importers": dict(sorted(importers.items())), "na": na}


def _working_tree_renames(root: Path, claimed: Set[str]) -> List[Tuple[str, str]]:
    """Moves not committed yet, ``(path at HEAD, path now)``: the map reads the working tree, the log ends at HEAD.

    A staged move shows in ``git diff HEAD``; an unstaged one is a deletion plus an untracked file, so the
    untracked claimed paths go into a scratch copy of the index as intent-to-add, where rename detection
    pairs them. The real index is never touched.
    """
    import os
    import shutil
    import tempfile

    try:
        git_dir = Path(run_git(root, "rev-parse", "--absolute-git-dir").strip())
        untracked = [p for p in run_git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if p in claimed]
        env = None
        if untracked:
            tmp = tempfile.mkdtemp(prefix="srcly-index-")
            index = Path(tmp) / "index"
            if (git_dir / "index").exists():
                shutil.copyfile(git_dir / "index", index)
            env = {**os.environ, "GIT_INDEX_FILE": str(index)}
            subprocess.run(["git", "-C", str(root), "add", "-N", "--", *untracked], env=env, capture_output=True, timeout=30, check=False)
        try:
            out = subprocess.run(["git", "-C", str(root), "diff", "--name-status", "-z", "-B", "--find-renames", "HEAD"], env=env, capture_output=True, text=True, timeout=60).stdout
        finally:
            if env:
                shutil.rmtree(Path(env["GIT_INDEX_FILE"]).parent, ignore_errors=True)
    except (GitError, subprocess.SubprocessError, OSError):
        return []
    # NUL-separated: a status, then one path (two for a rename or copy), so quoted names never appear.
    changes: List[Tuple[str, str, str]] = []
    tokens = out.split("\0")
    i = 0
    while i < len(tokens) and tokens[i]:
        status = tokens[i][:1]
        if status in "RC":
            changes.append((status, tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            changes.append((status, tokens[i + 1], tokens[i + 1]))
            i += 2
    return [(old, new) for status, old, new in _promote_moves(changes) if status == "R"]


class _TodayNames:
    """Which of today's files each path held, walking the log back in time (newest commit first).

    A path absent from ``holds`` still holds the file of the same name; None means the path held a
    file that no longer exists (deleted, or replaced by another file under the same name), so its
    older commits count for nobody. Moves not committed yet are read from the working tree first.
    """

    def __init__(self, root: Path, paths: Set[str]) -> None:
        self.holds: Dict[str, Optional[str]] = {}
        for old, new in _working_tree_renames(root, paths):
            self.holds[old] = new
            self.holds.setdefault(new, None)

    def now(self, path: str) -> Optional[str]:
        return self.holds.get(path, path)

    def fork(self) -> "_TodayNames":
        """A copy to walk a merged branch from the merge's names, apart from the first-parent line."""
        other = object.__new__(_TodayNames)
        other.holds = dict(self.holds)
        return other

    def step(self, changes: List[Tuple[str, str, str]]) -> List[Optional[str]]:
        """Today's name for each ``(status, old, new)`` change of one commit, then move to its parent."""
        paths: List[Optional[str]] = []
        before: Dict[str, Optional[str]] = {}
        for status, old, new in changes:
            paths.append(self.now(new))
            if status == "R":
                # Before this commit, today's file lived at `old`; whatever was at `new` is another file.
                before[old] = self.now(new)
                before.setdefault(new, None)
            elif status in "AD":
                # Created here, or deleted (the deleted file is not today's): older commits to this path were another file.
                before.setdefault(new, None)
        self.holds.update(before)
        return paths


# Commits that touch more than this many capabilities are mass edits (a format, a rename) and say nothing about coupling.
MASS_COMMIT = 20


def co_changes(root: Path, nodes: List[Dict[str, Any]], unclaimed: Iterable[str] = (), limit: int = 2000) -> Dict[str, Any]:
    """The last ``limit`` first-parent commits as the capabilities each one touched, for "Changes with…".

    ``{status: ok, commits: [{sha, subject, caps, unclaimed}], dropped, scanned}``. ``unclaimed``: the
    commit's files among ``unclaimed`` (the map's unclaimed code), so code no capability claims can
    show as a partner too. A merged PR counts as one
    commit (its diff against the first parent), so a branch's many small commits do not inflate a pair.
    Only code claims count (``entry`` and ``implementation``), the same files the map sizes.
    """
    claims: Dict[str, List[str]] = {}
    for node in nodes:
        for r in node["refs"]:
            # A stale pointer (the file is gone) claims nothing: its history is not today's code.
            if r["role"] != "tests" and r.get("exists"):
                claims.setdefault(r["path"], []).append(node["id"])
    try:
        # The boundary commit of a shallow clone lists every file as added: a false partner for all of them.
        if run_git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
            return {"status": "unavailable", "lens": "together", "reason": SHALLOW_REASON}
        out = run_git(root, "log", "--first-parent", "--diff-merges=first-parent", "--name-status", "--find-renames", f"-n{limit}", "--format=%x00%H%x09%s")
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "together", "reason": str(exc).strip() or "Git could not read the history"}
    commits: List[Dict[str, Any]] = []
    dropped = scanned = 0
    loose = set(unclaimed)
    names = _TodayNames(root, set(claims) | loose)
    for chunk in out.split("\0")[1:]:
        head, _, body = chunk.partition("\n")
        sha, _, subject = head.partition("\t")
        scanned += 1
        changes: List[Tuple[str, str, str]] = []
        for line in body.splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[0][:1] in "RC":
                changes.append((parts[0][:1], parts[1], parts[2]))
            elif len(parts) == 2:
                changes.append((parts[0][:1], parts[1], parts[1]))
        paths = names.step(changes)
        caps = sorted({c for p in paths if p for c in claims.get(p, ())})
        if len(caps) > MASS_COMMIT:
            dropped += 1
        elif caps:
            commits.append({"sha": sha, "subject": subject, "caps": caps, "unclaimed": sorted({p for p in paths if p in loose})})
    return {"status": "ok", "lens": "together", "commits": commits, "dropped": dropped, "scanned": scanned}


def _promote_moves(changes: List[Tuple[str, str, str]], counts: Optional[Dict[str, Tuple[int, int]]] = None) -> List[Tuple[str, str, str]]:
    """Read a move that leaves a shim behind as a move plus a new file.

    With break detection (``-B``), Git reports a source that was moved away and replaced as a copy
    (``C old new``) beside a modification of ``old``. When ``old`` has that one copy, the content went to
    ``new`` and the file now at ``old`` is another, new file: ``R old new`` and ``A old``. The new file's
    lines are the ones added; the lines the move took away were never deleted (``counts`` is updated).
    """
    copies: Dict[str, List[str]] = {}
    for status, old, new in changes:
        if status == "C":
            copies.setdefault(old, []).append(new)
    edited = {old for status, old, new in changes if status == "M" and old in copies and len(copies[old]) == 1}
    if not edited:
        return changes
    out: List[Tuple[str, str, str]] = []
    for status, old, new in changes:
        if status == "C" and old in edited:
            out.append(("R", old, new))
        elif status == "M" and old in edited:
            out.append(("A", old, new))
            if counts is not None and old in counts:
                counts[old] = (counts[old][0], 0)
        else:
            out.append((status, old, new))
    return out


def _log_records(out: str, raw: Optional[Dict[str, List[Tuple[str, str, str]]]] = None) -> List[Tuple[List[str], List[Tuple[str, str, str]], Dict[str, Tuple[int, int]]]]:
    """Parse ``git log -z --raw --numstat --format=%x01<NUL-separated header>%x00``.

    Each record is ``(header fields, [(status, old, new)], {path: (added, deleted)})``; a binary file
    has no counts. Paths are split on NUL only, so tabs and newlines in names survive. With ``raw``,
    each commit's raw lines (modes, blobs, status with its score, paths) are kept there by sha.
    """
    records = []
    for chunk in out.split("\x01")[1:]:
        tokens = chunk.split("\0")
        header, rest = tokens[:HEADER_FIELDS], tokens[HEADER_FIELDS:]
        changes: List[Tuple[str, str, str]] = []
        counts: Dict[str, Tuple[int, int]] = {}
        lines: List[Tuple[str, str, str]] = []
        if raw is not None:
            raw[header[0]] = lines
        i = 0
        while i < len(rest):
            tok = rest[i].lstrip("\n")
            if tok.startswith(":"):
                status = tok.rsplit(" ", 1)[-1][:1]
                if status in "RC":
                    changes.append((status, rest[i + 1], rest[i + 2]))
                    lines.append((tok, rest[i + 1], rest[i + 2]))
                    i += 3
                else:
                    changes.append((status, rest[i + 1], rest[i + 1]))
                    lines.append((tok, rest[i + 1], rest[i + 1]))
                    i += 2
            elif tok.count("\t") >= 2:
                added, deleted, path = tok.split("\t", 2)
                if not path:  # a rename or copy: the old and new paths follow
                    path = rest[i + 2]
                    i += 3
                else:
                    i += 1
                if added != "-":
                    counts[path] = (int(added), int(deleted))
            else:
                i += 1
        records.append((header, _promote_moves(changes, counts), counts))
    return records


# %H, %P, %aN, %aE: one field each, NUL-separated, so a tab in a name is kept.
HEADER = "%x01%H%x00%P%x00%aN%x00%aE%x00"
HEADER_FIELDS = 4


def _author(header: List[str]) -> str:
    name, email = header[2], header[3]
    return f"{name} <{email}>" if email else name


def _changes_between(root: Path, spans: List[Tuple[str, str]], *opts: str) -> List[List[Tuple[str, str, str]]]:
    """For each ``(a, b)``, the ``(status, old, new)`` changes from commit a to commit b, as `git log`
    reads them with ``opts``. One ``git diff-tree --stdin`` for all of them: a repo with a hundred merges
    in the window spent seconds starting a ``git diff`` per merge. A span Git cannot read gives none."""
    if not spans:
        return []
    try:
        # `git log` above, like `git diff`, honors diff.relative; the plumbing diff-tree needs it asked for.
        relative = ["--relative"] if run_git(root, "config", "--type=bool", "--default=false", "diff.relative").strip() == "true" else []
        # A line "b a" diffs a → b; --always prints each b's header even when nothing changed.
        out = run_git(root, "diff-tree", "--stdin", "--always", "-r", "--raw", "-z", "--find-renames", *opts, *relative, input="".join(f"{b} {a}\n" for a, b in spans))
    except GitError:
        return [[] for _ in spans]
    tokens = out.split("\0")
    found: List[List[Tuple[str, str, str]]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i].lstrip("\n")
        if not tok.startswith(":"):
            if tok:  # the next pair's header: b's sha
                found.append([])
            i += 1
            continue
        status = tok.rsplit(" ", 1)[-1][:1]
        if status in "RC":
            found[-1].append((status, tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            found[-1].append((status, tokens[i + 1], tokens[i + 1]))
            i += 2
    if len(found) != len(spans):  # never expected; reading it wrong would misname files, so read none
        return [[] for _ in spans]
    return found


# -B breaks a rewritten file apart so a move that leaves a shim reads as a move (_promote_moves); /100%
# keeps its numstat the real edit, not "every line deleted and added" for a file rewritten past 60%.
BREAKS = ["-B/100%"]


def _read_log(root: Path, diff: List[str], *revs: str) -> List[Tuple[List[str], List[Tuple[str, str, str]], Dict[str, Tuple[int, int]]]]:
    """``_log_records`` of ``git log <revs> <diff> --numstat``, each commit as ``-B`` reads it.

    ``-B`` changes few commits, but its break check costs more than the whole numstat log. So the log
    without it and a raw-only log with it run side by side, and only the commits whose raw lines
    differ are read again with ``-B``. A commit with the same raw lines has the same numstat: under
    /100% an unpaired broken file is merged back whole, and a rewrite score would show in its status.
    """
    with ThreadPoolExecutor(2) as pool:
        plain = pool.submit(run_git, root, "log", *revs, *diff, "--numstat")
        broken = pool.submit(run_git, root, "log", *revs, *diff, *BREAKS)
        plain_out, broken_out = plain.result(), broken.result()
    raw: Dict[str, List[Tuple[str, str, str]]] = {}
    want: Dict[str, List[Tuple[str, str, str]]] = {}
    records = _log_records(plain_out, raw)
    _log_records(broken_out, want)
    shas = [sha for sha, lines in raw.items() if want.get(sha) != lines]
    if shas:
        again = {h[0]: (ch, co) for h, ch, co in _log_records(run_git(root, "log", "--no-walk=unsorted", "--stdin", *diff, "--numstat", *BREAKS, input="".join(f"{s}\n" for s in shas)))}
        records = [(h, *again[h[0]]) if h[0] in again else (h, ch, co) for h, ch, co in records]
    return records


SHALLOW_REASON = "the clone is shallow, so Git cannot tell what each commit changed; fetch the full history"


def history(root: Path, days: int = 90) -> Dict[str, Any]:
    """Lines changed per file and per author over the last ``days``, for the churn window and the Ownership lens.

    ``{status: ok, window: {days, commits}, files: {path: [added, deleted]}, authors: {path: {author: lines}},
    mailmap, unmeasured}``. ``unmeasured`` lists the submodules: their files have history of their own,
    which this log does not read, so a file under one has no churn here, not zero. Every non-merge commit in the window counts once, with its own lines and its author
    (mailmap applied). Merges count no lines; they carry file names: the first-parent line is walked
    newest first, and the commits each merge brought in are walked from the names at that merge, so
    a rename on either side lands on today's name. A file deleted since is left out, and binary files
    are too. Commits count by committer date (``--since-as-filter``); older commits are still read for the renames they hold.
    """
    from app.services.capabilities.check import disk_paths

    days = max(1, min(int(days), 3650))
    since = f"--since-as-filter={days} days ago"
    diff = ["--use-mailmap", "--raw", "-z", "--no-abbrev", "--find-renames", f"--format={HEADER}"]
    try:
        if run_git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
            return {"status": "unavailable", "lens": "history", "reason": SHALLOW_REASON}
        # The commits that count lines: by committer date. The names need more: a rename dated before the
        # window can sit after an in-window edit, so the logs below reach back to the oldest counted commit.
        inwin = set(run_git(root, "log", since, "--format=%H").split())
        topo = run_git(root, "rev-list", "--topo-order", "HEAD").split()
        reach = max((i for i, sha in enumerate(topo) if sha in inwin), default=-1) + 1
        first = [sha for sha in run_git(root, "rev-list", "--first-parent", "HEAD").split()]
        position = {sha: i for i, sha in enumerate(topo)}
        on_line = [sha for sha in first if position[sha] < reach]
        # Every commit back to there, newest first in topological order; merges print no diff.
        records = _read_log(root, diff, "--topo-order", f"-n{reach}") if reach else []
        listed = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        paths = disk_paths(root, set(filter(None, listed.split("\0"))))
        staged = run_git(root, "ls-files", "-z", "--stage")
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "history", "reason": str(exc).strip() or "Git could not read the history"}
    order = {h[0]: i for i, (h, _, _) in enumerate(records)}
    graph = {h[0]: (h, changes, counts) for h, changes, counts in records}
    # The first-parent line is in that log too: each commit's own diff is already read. A merge's diff
    # against its first parent carries the renames made on its branch; it counts no lines.
    on_chain = set(on_line)
    merged = [(graph[sha][0][1].split()[0], sha) for sha in on_line if len(graph[sha][0][1].split()) > 1]
    sides = dict(zip((b for _, b in merged), _changes_between(root, merged, *BREAKS)))
    chain = [(graph[sha][0], _promote_moves(sides[sha]), {}) if sha in sides else graph[sha] for sha in on_line]

    # The commits each merge brought in: reachable from its other parents, stopping at the first-parent
    # line. A commit reachable from two merges (a branch merged twice) belongs to the older one, so it
    # counts once. Walked oldest merge first to claim them; each list is newest first.
    brought: Dict[str, List[str]] = {}
    claimed: Set[str] = set()
    for header, _, _ in reversed(chain):
        parents = header[1].split()
        stack = [p for p in parents[1:] if p in graph and p not in on_chain and p not in claimed]
        mine: List[str] = []
        while stack:
            sha = stack.pop()
            if sha in claimed:
                continue
            claimed.add(sha)
            mine.append(sha)
            stack.extend(p for p in graph[sha][0][1].split() if p in graph and p not in on_chain and p not in claimed)
        brought[header[0]] = sorted(mine, key=order.__getitem__)

    files: Dict[str, List[int]] = {}
    authors: Dict[str, Dict[str, int]] = {}
    counted = 0

    def count(header: List[str], changes: List[Tuple[str, str, str]], counts: Dict[str, Tuple[int, int]], names: _TodayNames) -> None:
        nonlocal counted
        todays = names.step(changes)
        if header[0] not in inwin:  # read for its renames only
            return
        counted += 1
        who = _author(header)
        for (status, _old, new), now in zip(changes, todays):
            # A deletion is never today's file, even when another file has the name now.
            if now is None or status == "D" or now not in paths or new not in counts:
                continue
            now = paths[now]  # Follow Git's renames first, then any case-only move it missed.
            added, deleted = counts[new]
            row = files.setdefault(now, [0, 0])
            row[0] += added
            row[1] += deleted
            per = authors.setdefault(now, {})
            per[who] = per.get(who, 0) + added + deleted

    # A rename on the first-parent side since the fork: the branch's commits still use the old name.
    merges = [h for h, _, _ in chain if len(h[1].split()) > 1 and brought[h[0]]]
    spans = _changes_between(root, [(h[1].split()[1], h[0]) for h in merges])
    moved = {h[0]: [(old, new) for status, old, new in ch if status == "R"] for h, ch in zip(merges, spans)}
    names = _TodayNames(root, set(paths))
    for header, changes, counts in chain:
        parents = header[1].split()
        if len(parents) < 2:
            count(header, changes, counts, names)
            continue
        # The branch's commits read names as they were at the merge; the merge itself counts no lines.
        if not brought[header[0]]:
            names.step(changes)
            continue
        side = names.fork()
        side.step([("R", old, new) for old, new in moved[header[0]]])
        for sha in brought[header[0]]:
            h, ch, co = graph[sha]
            if len(h[1].split()) < 2:
                count(h, ch, co, side)
        names.step(changes)
    return {
        "status": "ok",
        "lens": "history",
        "window": {"days": days, "commits": counted},
        "files": files,
        "authors": authors,
        "mailmap": (root / ".mailmap").is_file(),
        "codeowners": codeowners(root, set(paths.values())),
        # A gitlink (mode 160000) is a submodule.
        "unmeasured": sorted(e.split("\t", 1)[1] for e in staged.split("\0") if e.startswith("160000 ")),
    }


CODEOWNERS_PLACES = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")


def codeowners(root: Path, paths: Set[str]) -> Optional[Dict[str, Any]]:
    """``{file, owners: {path: [owner]}}`` from the first CODEOWNERS file GitHub would read, or None without one.

    GitHub's rules: gitignore-style patterns, and the last matching line wins. A matching line with
    no owners leaves the path unowned.
    """
    import pathspec

    for place in CODEOWNERS_PLACES:
        f = root / place
        if f.is_file():
            break
    else:
        return None
    rules = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("#", 1)[0].split()
        if parts:
            rules.append((pathspec.PathSpec.from_lines("gitignore", [parts[0]]), parts[1:]))
    owners: Dict[str, List[str]] = {}
    for p in paths:
        hit = next((who for spec, who in reversed(rules) if spec.match_file(p)), None)
        if hit:
            owners[p] = hit
    return {"file": place, "owners": owners}
