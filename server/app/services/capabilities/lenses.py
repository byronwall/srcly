"""
Inputs for the Capabilities view's server-side lenses, each from the map ``check()`` already made.

Changed since: the lines changed per file between a base and a head (the working tree by default).
Edges: the file import graph collapsed to capabilities, which Blast radius and the inspector read.

Git input for the Capabilities view's "Changed since" lens: the lines changed per file between a
base and a head (the working tree by default). The view turns it into a share of each capability's
allocated code, from the map it already has, so a lens never runs the map check again.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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
        sha = run_git(root, "rev-list", "-1", "--first-parent", "--before=7 days ago", tip).strip()
        if not sha:
            raise GitError("no commit is older than 7 days")
        return sha, "7 days ago"
    try:
        return run_git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").strip(), base
    except GitError:
        raise GitError(f"{base} is not a commit in this repository") from None


def changed_files(root: Path, base: str = "pr", head: Optional[str] = None) -> Dict[str, Any]:
    """``{status: ok, base, head, files: {path: [added, deleted]}}``, or ``unavailable`` with the reason.

    Binary files are left out. Renames count as a delete and an add, so a moved file reads as
    rewritten. Untracked files are not in a working-tree diff.
    """
    try:
        sha, label = _resolve_base(root, base, head)
        if not sha:
            raise GitError(f"{base} is not a commit")
        out = run_git(root, "diff", "--numstat", "--no-renames", sha, *([head] if head else []))
        subject = run_git(root, "log", "-1", "--format=%s", sha).strip()
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "changed", "reason": str(exc).strip() or f"Git could not compare with {base}"}
    files: Dict[str, list] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0] != "-":
            files[parts[2]] = [int(parts[0]), int(parts[1])]
    return {
        "status": "ok",
        "lens": "changed",
        "base": {"ref": base, "label": label, "sha": sha, "subject": subject},
        "head": head,
        "files": files,
    }


def capability_edges(root: Path, nodes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Capability → capability edges from imports between their claimed code files.

    ``{status: ok, edges: [{from, to, imports, files}], na: {id: reason}}``: ``from`` imports ``to``;
    ``imports`` counts distinct importing-file → imported-file pairs, and ``files`` keeps the first
    few as evidence. File level: an ``only:`` narrowing is not applied, so a shared file links every
    claimant. A capability none of whose code files the graph reads is in ``na``, never an edge count of 0.
    """
    from app.services.deps.graph import build_dependency_graph

    try:
        graph = build_dependency_graph(root)
    except Exception as exc:  # the graph reads every source file; any failure makes the lens unavailable, not empty
        return {"status": "unavailable", "lens": "edges", "reason": f"the import graph could not be built: {exc}"}
    read = {n.id for n in graph.nodes if n.kind == "file"}
    claims: Dict[str, List[str]] = {}
    na: Dict[str, str] = {}
    for node in nodes:
        code = [r["path"] for r in node["refs"] if r["role"] != "tests" and r.get("exists")]
        for p in dict.fromkeys(code):
            claims.setdefault(p, []).append(node["id"])
        if code and not any(p in read for p in code):
            exts = sorted({Path(p).suffix or Path(p).name for p in code})
            na[node["id"]] = f"no import graph for {', '.join(exts)}"
    pairs: Dict[Tuple[str, str], Set[Tuple[str, str]]] = {}
    for e in graph.edges:
        src, tgt = e.source.split("#", 1)[0], e.target.split("#", 1)[0]
        if src == tgt or src not in claims or tgt not in claims:
            continue
        for a in claims[src]:
            for b in claims[tgt]:
                if a != b:
                    pairs.setdefault((a, b), set()).add((src, tgt))
    edges = [
        {"from": a, "to": b, "imports": len(files), "files": [list(f) for f in sorted(files)[:5]]}
        for (a, b), files in sorted(pairs.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    ]
    return {"status": "ok", "lens": "edges", "edges": edges, "na": na}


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
            out = subprocess.run(["git", "-C", str(root), "diff", "--name-status", "--find-renames", "HEAD"], env=env, capture_output=True, text=True, timeout=60).stdout
        finally:
            if env:
                shutil.rmtree(Path(env["GIT_INDEX_FILE"]).parent, ignore_errors=True)
    except (GitError, subprocess.SubprocessError, OSError):
        return []
    pairs = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0][:1] == "R":
            pairs.append((parts[1], parts[2]))
    return pairs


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


def co_changes(root: Path, nodes: List[Dict[str, Any]], limit: int = 2000) -> Dict[str, Any]:
    """The last ``limit`` first-parent commits as the capabilities each one touched, for "Changes with…".

    ``{status: ok, commits: [{sha, subject, caps}], dropped, scanned}``. A merged PR counts as one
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
        out = run_git(root, "log", "--first-parent", "--diff-merges=first-parent", "--name-status", "--find-renames", f"-n{limit}", "--format=%x00%H%x09%s")
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "together", "reason": str(exc).strip() or "Git could not read the history"}
    commits: List[Dict[str, Any]] = []
    dropped = scanned = 0
    names = _TodayNames(root, set(claims))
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
            commits.append({"sha": sha, "subject": subject, "caps": caps})
    return {"status": "ok", "lens": "together", "commits": commits, "dropped": dropped, "scanned": scanned}


def history(root: Path, days: int = 90) -> Dict[str, Any]:
    """Lines changed per file and per author over the last ``days``, for the churn window and the Ownership lens.

    ``{status: ok, window: {days, since, commits}, files: {path: [added, deleted]}, authors: {path: {author: lines}},
    mailmap}``. Every non-merge commit counts, credited to its author after ``.mailmap``; an author is
    ``Name <email>``. Paths are today's names: a rename in the window is followed, and a file deleted
    since is left out. Binary files are left out. One read serves both lenses, so they never disagree
    on what changed.
    """
    days = max(1, min(int(days), 3650))
    try:
        out = run_git(
            root,
            "log", "--no-merges", "--use-mailmap", "--raw", "--numstat", "-z", "--find-renames",
            f"--since={days} days ago", "--format=%x01%H%x09%aN%x09%aE",
        )
        # Today's files: tracked or untracked-but-not-ignored, and still on disk (an uncommitted move lands here).
        listed = {p for p in run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0") if p and (root / p).is_file()}
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "history", "reason": str(exc).strip() or "Git could not read the history"}
    names = _TodayNames(root, listed)
    files: Dict[str, List[int]] = {}
    authors: Dict[str, Dict[str, int]] = {}
    commits = 0
    for chunk in out.split("\x01")[1:]:
        tokens = chunk.split("\0")
        _, name, email = (tokens[0].split("\t") + ["", "", ""])[:3]
        author = f"{name} <{email}>" if email else name
        commits += 1
        changes: List[Tuple[str, str, str]] = []
        counts: Dict[str, Tuple[int, int]] = {}
        i = 1
        while i < len(tokens):
            tok = tokens[i].lstrip("\n")
            if tok.startswith(":"):
                status = tok.rsplit(" ", 1)[-1][:1]
                if status in "RC":
                    changes.append((status, tokens[i + 1], tokens[i + 2]))
                    i += 3
                else:
                    changes.append((status, tokens[i + 1], tokens[i + 1]))
                    i += 2
            elif tok.count("\t") == 2:
                added, deleted, path = tok.split("\t")
                if not path:  # a rename or copy: the old and new paths follow
                    path = tokens[i + 2]
                    i += 3
                else:
                    i += 1
                if added != "-":
                    counts[path] = (int(added), int(deleted))
            else:
                i += 1
        # Name each change before stepping back past this commit: its paths are this commit's names.
        for (_status, _old, new), now in zip(changes, names.step(changes)):
            if now is None or now not in listed or new not in counts:
                continue
            added, deleted = counts[new]
            row = files.setdefault(now, [0, 0])
            row[0] += added
            row[1] += deleted
            per = authors.setdefault(now, {})
            per[author] = per.get(author, 0) + added + deleted
    return {
        "status": "ok",
        "lens": "history",
        "window": {"days": days, "commits": commits},
        "files": files,
        "authors": authors,
        "mailmap": (root / ".mailmap").is_file(),
    }

