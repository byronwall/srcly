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
            out = subprocess.run(["git", "-C", str(root), "diff", "--name-status", "-z", "--find-renames", "HEAD"], env=env, capture_output=True, text=True, timeout=60).stdout
        finally:
            if env:
                shutil.rmtree(Path(env["GIT_INDEX_FILE"]).parent, ignore_errors=True)
    except (GitError, subprocess.SubprocessError, OSError):
        return []
    # NUL-separated: a status, then one path (two for a rename or copy), so quoted names never appear.
    pairs = []
    tokens = out.split("\0")
    i = 0
    while i < len(tokens) and tokens[i]:
        status = tokens[i][:1]
        if status in "RC":
            if status == "R":
                pairs.append((tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            i += 2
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


def _log_records(out: str) -> List[Tuple[List[str], List[Tuple[str, str, str]], Dict[str, Tuple[int, int]]]]:
    """Parse ``git log -z --raw --numstat --format=%x01<NUL-separated header>%x00``.

    Each record is ``(header fields, [(status, old, new)], {path: (added, deleted)})``; a binary file
    has no counts. Paths are split on NUL only, so tabs and newlines in names survive.
    """
    records = []
    for chunk in out.split("\x01")[1:]:
        tokens = chunk.split("\0")
        header, rest = tokens[:HEADER_FIELDS], tokens[HEADER_FIELDS:]
        changes: List[Tuple[str, str, str]] = []
        counts: Dict[str, Tuple[int, int]] = {}
        i = 0
        while i < len(rest):
            tok = rest[i].lstrip("\n")
            if tok.startswith(":"):
                status = tok.rsplit(" ", 1)[-1][:1]
                if status in "RC":
                    changes.append((status, rest[i + 1], rest[i + 2]))
                    i += 3
                else:
                    changes.append((status, rest[i + 1], rest[i + 1]))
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
        records.append((header, changes, counts))
    return records


# %H, %P, %aN, %aE: one field each, NUL-separated, so a tab in a name is kept.
HEADER = "%x01%H%x00%P%x00%aN%x00%aE%x00"
HEADER_FIELDS = 4


def _author(header: List[str]) -> str:
    name, email = header[2], header[3]
    return f"{name} <{email}>" if email else name


def _renames_between(root: Path, spans: List[Tuple[str, str]]) -> List[List[Tuple[str, str]]]:
    """For each ``(a, b)``, ``(path at a, path at b)`` for each file Git sees moved between the two
    commits. One ``git diff-tree --stdin`` for all of them: a repo with a hundred merges in the window
    spent seconds starting a ``git diff`` per merge."""
    if not spans:
        return []
    try:
        # `git log` above, like `git diff`, honors diff.relative; the plumbing diff-tree needs it asked for.
        relative = ["--relative"] if run_git(root, "config", "--type=bool", "--default=false", "diff.relative").strip() == "true" else []
        # A line "b a" diffs a → b; --always prints each b's header even when nothing changed.
        out = run_git(root, "diff-tree", "--stdin", "--always", "-r", "--raw", "-z", "--find-renames", *relative, input="".join(f"{b} {a}\n" for a, b in spans))
    except GitError:
        return [[] for _ in spans]
    tokens = out.split("\0")
    found: List[List[Tuple[str, str]]] = []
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
            if status == "R":
                found[-1].append((tokens[i + 1], tokens[i + 2]))
            i += 3
        else:
            i += 2
    if len(found) != len(spans):  # never expected; reading it wrong would misname files, so read none
        return [[] for _ in spans]
    return found


def history(root: Path, days: int = 90) -> Dict[str, Any]:
    """Lines changed per file and per author over the last ``days``, for the churn window and the Ownership lens.

    ``{status: ok, window: {days, commits}, files: {path: [added, deleted]}, authors: {path: {author: lines}},
    mailmap}``. Every non-merge commit in the window counts once, with its own lines and its author
    (mailmap applied). Merges count no lines; they carry file names: the first-parent line is walked
    newest first, and the commits each merge brought in are walked from the names at that merge, so
    a rename on either side lands on today's name. A file deleted since is left out, and binary files
    are too. Commits are picked by committer date (``--since-as-filter``).
    """
    days = max(1, min(int(days), 3650))
    since = f"--since-as-filter={days} days ago"
    diff = ["--use-mailmap", "--raw", "--numstat", "-z", "--find-renames", since, f"--format={HEADER}"]
    try:
        if run_git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
            return {"status": "unavailable", "lens": "history", "reason": "the clone is shallow, so Git cannot tell what each commit changed; fetch the full history"}
        line = run_git(root, "log", "--first-parent", "--diff-merges=first-parent", *diff)
        # Every commit in the window, newest first in topological order; merges off the line print no diff.
        every = run_git(root, "log", "--topo-order", *diff)
        listed = {p for p in run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0") if p and (root / p).is_file()}
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        return {"status": "unavailable", "lens": "history", "reason": str(exc).strip() or "Git could not read the history"}
    chain = _log_records(line)
    on_chain = {h[0] for h, _, _ in chain}
    records = _log_records(every)
    order = {h[0]: i for i, (h, _, _) in enumerate(records)}
    graph = {h[0]: (h, changes, counts) for h, changes, counts in records}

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
        counted += 1
        who = _author(header)
        for (status, _old, new), now in zip(changes, names.step(changes)):
            # A deletion is never today's file, even when another file has the name now.
            if now is None or status == "D" or now not in listed or new not in counts:
                continue
            added, deleted = counts[new]
            row = files.setdefault(now, [0, 0])
            row[0] += added
            row[1] += deleted
            per = authors.setdefault(now, {})
            per[who] = per.get(who, 0) + added + deleted

    # A rename on the first-parent side since the fork: the branch's commits still use the old name.
    merges = [h for h, _, _ in chain if len(h[1].split()) > 1 and brought[h[0]]]
    moved = dict(zip((h[0] for h in merges), _renames_between(root, [(h[1].split()[1], h[0]) for h in merges])))
    names = _TodayNames(root, listed)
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
        "codeowners": codeowners(root, listed),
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
