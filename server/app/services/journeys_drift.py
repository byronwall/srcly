"""
What changed in a map's code since it was stamped as reviewed, from Git.

The lock records the commit it was stamped at (``commit``); an older lock without one falls back to the last
commit before its ``stamped`` time. From that commit:

- each changed linked file's line counts, and the user-visible strings (string literals and JSX text) its diff
  added and removed, which is what a map's labels are made of;
- **lost labels**: a title, control or move label the map uses that was in a linked file at the stamp and is not
  there now (``2x2`` renamed to ``Quadrants``). Only words that were present at the stamp count, so a control the
  map describes in prose never raises one;
- **new files**: added since the stamp beside a surface's files, or imported by a changed linked file, and linked
  by no surface (a new view the map does not show yet).

Nothing here edits the map. ``srcly journeys check`` reports the counts; ``srcly journeys diff`` prints the detail.
"""

from __future__ import annotations

import posixpath
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

_STRING = re.compile(r"""(?<![\w$])(?:"([^"\\\n]{2,80})"|'([^'\\\n]{2,80})'|`([^`$\\\n]{2,80})`)""")
_JSX_TEXT = re.compile(r">\s*([^<>{}\n]*[A-Za-z][^<>{}\n]*?)\s*<")
_IMPORT = re.compile(r"""(?:from|import)\s*\(?\s*["'](\.{1,2}/[^"']+)["']""")
_CODE_EXT = (".tsx", ".ts", ".jsx", ".js", ".vue", ".svelte", ".astro", ".py")


def _is_test(name: str) -> bool:
    base = posixpath.basename(name)
    return bool(re.search(r"\.(test|spec)\.[jt]sx?$|^test_.*\.py$|_test\.py$", base)) or "/__tests__/" in name or "/e2e/" in name


def git(root: Path, *args: str) -> Optional[str]:
    try:
        res = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout if res.returncode == 0 else None


def head(root: Path) -> Optional[str]:
    out = git(root, "rev-parse", "HEAD")
    return out.strip() if out else None


def stamp_commit(root: Path, lock: Optional[Dict[str, Any]]) -> Optional[str]:
    """The commit a stamp was made at: the lock's own, or the last commit before its time."""
    if not lock:
        return None
    if lock.get("commit") and git(root, "cat-file", "-e", f"{lock['commit']}^{{commit}}") is not None:
        return str(lock["commit"])
    if lock.get("stamped"):
        out = git(root, "rev-list", "-1", f"--before={lock['stamped']}", "HEAD")
        if out and out.strip():
            return out.strip()
    return None


def _strings(lines: List[str]) -> List[str]:
    found: List[str] = []
    for line in lines:
        for m in _STRING.finditer(line):
            s = next(g for g in m.groups() if g)
            if re.search(r"[A-Za-z0-9]", s) and not re.fullmatch(r"[\w./@-]+\.(tsx?|jsx?|css|py|json)", s):
                found.append(s)
        for m in _JSX_TEXT.finditer(line):
            found.append(m.group(1).strip())
    seen: List[str] = []
    for s in found:
        if s and s not in seen:
            seen.append(s)
    return seen


def _labels(m: Dict[str, Any], sid: str) -> List[str]:
    """The words a map uses for a surface: its title, controls and the labels of moves out of it."""
    s = next(x for x in m["surfaces"] if x["id"] == sid)
    terms = [s["title"], *s["controls"]]
    terms += [str(t.get("label")) for t in m["transitions"] if t["from"] == sid and t.get("label")]
    out: List[str] = []
    for t in terms:
        for piece in [t, *re.split(r"\s*[›>]\s*", t)]:
            piece = piece.strip()
            if len(piece) >= 2 and piece not in out:
                out.append(piece)
    return out


def drift(root: Path, m: Dict[str, Any], lock: Optional[Dict[str, Any]], with_hunks: bool = False) -> Optional[Dict[str, Any]]:
    """What changed since the stamp, or None when the repo is not Git or the stamp's commit is unknown."""
    commit = stamp_commit(root, lock)
    if commit is None:
        return None
    linked: Dict[str, List[str]] = {}
    for s in m["surfaces"]:
        for f in s["files"]:
            linked.setdefault(f, []).append(s["id"])
    changed = [f for f in m["freshness"]["files"] if f["state"] in ("changed", "missing")]

    files = []
    imported: Dict[str, str] = {}
    for f in changed:
        path = f["path"]
        diff = git(root, "diff", "--unified=0", commit, "--", path) or ""
        added = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        removed = [ln[1:] for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")]
        plus, minus = _strings(added), _strings(removed)
        old = git(root, "show", f"{commit}:{path}")
        # Not in Git at the stamp commit (an uncommitted new file): there is no line diff to show.
        baseline = old is not None
        old = old or ""
        now_path = root / path
        now = now_path.read_text(encoding="utf-8", errors="replace") if now_path.is_file() else ""
        # Each hunk's strings, so a label that left the code can name what took its place in the same hunk.
        hunks: List[tuple] = []
        for chunk in re.split(r"^@@.*$", diff, flags=re.M)[1:]:
            lines = chunk.splitlines()
            gone = [ln[1:] for ln in lines if ln.startswith("-") and not ln.startswith("---")]
            came = _strings([ln[1:] for ln in lines if ln.startswith("+") and not ln.startswith("+++")])
            hunks.append((gone, [c for c in came if c not in _strings(gone)]))
        lost = []
        for sid in f["surfaces"]:
            for term in _labels(m, sid):
                if term in old and term not in now:
                    now_says = [c for gone, came in hunks if any(term in g for g in gone) for c in came if "/" not in c]
                    lost.append({"surface": sid, "label": term, "now": list(dict.fromkeys(now_says))[:4]})
        for line in added:
            for imp in _IMPORT.findall(line):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), imp))
                imported[target] = path
        entry = {
            "path": path,
            "state": f["state"],
            "surfaces": f["surfaces"],
            "added_lines": len(added),
            "removed_lines": len(removed),
            "strings_added": [s for s in plus if s not in minus],
            "strings_removed": [s for s in minus if s not in plus],
            "lost_labels": lost,
            "baseline": baseline,
        }
        if with_hunks and baseline:
            entry["diff"] = git(root, "diff", "--unified=2", commit, "--", path) or ""
        files.append(entry)

    names = (git(root, "diff", "--name-only", "--diff-filter=A", commit) or "").splitlines()
    names += (git(root, "ls-files", "--others", "--exclude-standard") or "").splitlines()
    dirs: Dict[str, List[str]] = {}
    for f, owners in linked.items():
        dirs.setdefault(posixpath.dirname(f), []).extend(owners)
    exts = {posixpath.splitext(f)[1] for f in linked} or set(_CODE_EXT)
    roots = [posixpath.commonpath(list(linked))] if linked else []
    new_files, also_new = [], []
    for name in dict.fromkeys(n.strip() for n in names if n.strip()):
        if name in linked or posixpath.splitext(name)[1] not in exts or _is_test(name):
            continue
        stem = posixpath.splitext(name)[0]
        if stem in imported:
            owner = imported[stem]
            new_files.append({"path": name, "surfaces": linked[owner], "why": f"imported by {owner}"})
        elif posixpath.dirname(name) in dirs:
            new_files.append({"path": name, "surfaces": sorted(set(dirs[posixpath.dirname(name)])), "why": "beside the surface's files"})
        elif roots and roots[0] and name.startswith(roots[0] + "/"):
            also_new.append(name)
    log = git(root, "log", "--oneline", "--no-decorate", f"{commit}..HEAD", "--", *linked.keys()) if linked else ""
    return {
        "commit": commit,
        "head": head(root),
        "commits": [ln for ln in (log or "").splitlines() if ln][:20],
        "files": files,
        "new_files": new_files,
        "also_new": also_new[:30],
        "scope": roots[0] if roots else None,
    }


def problems(m: Dict[str, Any], d: Optional[Dict[str, Any]], warn) -> None:
    """Lost labels and unlinked new files as map problems, so the check and the view list them with the rest."""
    if not d:
        return
    titles = {s["id"]: s["title"] for s in m["surfaces"]}

    def uses(term: str) -> List[str]:
        """Every place the map says ``term``, so one rename fixes them all."""
        out = []
        for s in m["surfaces"]:
            if term in s["title"]:
                out.append(f"surfaces.{s['id']}.title")
            if any(term in c for c in s["controls"]):
                out.append(f"surfaces.{s['id']}.controls")
        for t in m["transitions"]:
            if term in str(t.get("label") or ""):
                out.append(f"transition {t['from']} → {t['to']}")
        return out

    for f in d["files"]:
        for lost in f["lost_labels"]:
            where = uses(lost["label"])
            warn(
                f"{titles.get(lost['surface'], lost['surface'])}: {lost['label']!r} was in {f['path']} at the stamp and is gone now",
                lost["surface"],
                code="lost-label",
                fix=(
                f"the map says {lost['label']!r} at: {'; '.join(where) or 'surfaces.' + lost['surface']}. "
                + (
                    f"The same change added {', '.join(repr(x) for x in lost['now'])}: rename it there if one replaced it, or remove it"
                    if lost.get("now")
                    else "Rename or remove it there; srcly journeys diff shows the change"
                )
            ),
            )
    # Other new files under the code the map covers: maybe a new screen. A hint, since most new files are not.
    for name in d.get("also_new", []):
        warn(
            f"{name} is new under {d['scope']} since the stamp and no surface links it",
            None,
            code="new-file",
            severity="hint",
            fix="if it draws a screen or panel a person reaches, give it a surface and a move that reaches it; otherwise nothing",
        )
    for n in d["new_files"]:
        warn(
            f"{n['path']} is new since the stamp ({n['why']}) and no surface links it",
            n["surfaces"][0] if n["surfaces"] else None,
            code="unlinked-new-file",
            fix=f"add it to surfaces.{n['surfaces'][0]}.files, or give it a surface of its own with a move that reaches it" if n["surfaces"] else "link it from the surface it renders",
        )


def render(m: Dict[str, Any], d: Optional[Dict[str, Any]]) -> str:
    rel = m["file"]
    if d is None:
        if m["freshness"]["status"] == "no-files":
            return f"{rel}: not linked to code (no surface names files); nothing to diff."
        if not m["freshness"].get("stamped"):
            return f"{rel}: never stamped; review it, then: srcly journeys stamp --map {rel}"
        return f"{rel}: cannot tell which commit the stamp was made at (not a Git repo, or history is missing)."
    titles = {s["id"]: s["title"] for s in m["surfaces"]}
    out = [f"{rel}: stamped at {d['commit'][:8]}, now at {(d['head'] or '?')[:8]}"]
    if d["commits"]:
        out.append(f"Commits since the stamp that touch linked files ({len(d['commits'])}):")
        out.extend(f"  {c}" for c in d["commits"])
    if not d["files"] and not d["new_files"]:
        out.append("No linked file changed and no new file sits beside one. The map is current.")
    for f in d["files"]:
        owners = ", ".join(f"{titles.get(s, s)} ({s})" for s in f["surfaces"])
        out.append("")
        counts = f"+{f['added_lines']} −{f['removed_lines']}" if f.get("baseline", True) else "not in Git at the stamp commit, no line diff"
        out.append(f"{f['path']}  {f['state']}  {counts}  → {owners}")
        if f["lost_labels"]:
            out.append("  map words now gone: " + "; ".join(f"{x['label']!r} ({x['surface']})" for x in f["lost_labels"]))
        if f["strings_added"] or f["strings_removed"]:
            if f["strings_added"]:
                out.append("  strings added:   " + ", ".join(repr(s) for s in f["strings_added"][:12]))
            if f["strings_removed"]:
                out.append("  strings removed: " + ", ".join(repr(s) for s in f["strings_removed"][:12]))
        else:
            out.append("  no user-visible strings changed (a refactor or logic change; check behavior before re-stamping)")
        if f.get("diff"):
            body = [ln for ln in f["diff"].splitlines() if not ln.startswith(("diff --git", "index ", "--- ", "+++ "))]
            out.extend(f"  | {ln}" for ln in body[:60])
            if len(body) > 60:
                out.append(f"  | … {len(body) - 60} more lines: git diff {d['commit'][:8]} -- {f['path']}")
    if d["new_files"]:
        out.append("")
        out.append("New since the stamp, linked by no surface:")
        for n in d["new_files"]:
            out.append(f"  {n['path']}  ({n['why']}; {', '.join(titles.get(s, s) for s in n['surfaces'])})")
    if d["also_new"]:
        out.append("")
        out.append(f"Also new under {d['scope']} (may be a screen the map lacks): " + ", ".join(d["also_new"][:12]))
    out.append("")
    out.append(
        "Next: edit the map where it no longer matches, then  srcly journeys stamp --map " + rel
        + "   (if nothing the map says changed:  stamp --reason \"<why the map still holds>\")"
    )
    return "\n".join(out)
