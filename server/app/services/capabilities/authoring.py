"""
``srcly capabilities claim`` and ``suggest``: write explicit paths into area files, so a large map
needs no generator script.

- ``claim <id> <folder> [--tests <folder>]`` appends the folder's unclaimed code files to the
  capability's ``implementation``, and the test folder's unlinked test files to its ``tests``.
- ``suggest`` proposes one owner for each unclaimed code file: the capability whose files import it
  or that it imports, and whose files change in the same commits. It prints YAML to accept, with a
  reason per file; ``--write`` accepts all of it.

Both skip files another capability already has, and print the LOC they add. The area file is edited
as text: new lines go after the list's last item (a flow list ``[a, b]`` becomes a block list), so
comments, order and every other line stay as written. Each edit is loaded back and must add exactly
the new paths, or nothing is written.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

from app.services import file_classes
from app.services.capabilities import links
from app.services.capabilities.check import TEST_CLASSES, _area_texts, _head_tree, _git, eligible_loc
from app.services.capabilities.model import Capability, CapabilityMap, load

ROUNDS = 5  # suggest: files placed in one round can place the files only they link to, in the next
SHARED = 3  # suggest: a file that this many capabilities import is plumbing, not one capability's code


def _scalar(path: str) -> str:
    """``path`` as a YAML scalar on one line, quoted only when YAML needs it (``[id].tsx``)."""
    out = yaml.safe_dump(path, width=10**9)
    return out[: -len("\n...\n")] if out.endswith("\n...\n") else out.rstrip("\n")


def add_paths(text: str, cid: str, role: str, paths: List[str]) -> str:
    """``text`` with ``paths`` appended to ``cid``'s ``role`` list, every other line kept."""
    doc = yaml.compose(text, Loader=yaml.SafeLoader)
    node = next((v for k, v in (doc.value if isinstance(doc, yaml.MappingNode) else []) if k.value == cid), None)
    if not isinstance(node, yaml.MappingNode) or node.flow_style or not node.value:
        raise SystemExit(f"{cid} is not a block map in its area file; edit it by hand")
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    items = [_scalar(p) for p in paths]

    def last_content(node: yaml.Node) -> int:
        """The last line of ``node`` that holds YAML, not a blank or a comment."""
        # A block collection ends where the next token starts; its last scalar or flow item ends exactly.
        while isinstance(node, (yaml.MappingNode, yaml.SequenceNode)) and not node.flow_style and node.value:
            node = node.value[-1][1] if isinstance(node, yaml.MappingNode) else node.value[-1]
        mark = node.end_mark
        i = mark.line if mark.column > 0 else mark.line - 1
        while i >= 0 and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
            i -= 1
        return i

    keys = {k.value: (k, v) for k, v in node.value}
    if role not in keys:
        col = node.value[0][0].start_mark.column
        block = [f"{' ' * col}{role}:\n", *(f"{' ' * (col + 2)}- {i}\n" for i in items)]
        if role != "tests" and "tests" in keys:  # keep code roles before tests
            at = keys["tests"][0].start_mark.line
        else:
            at = last_content(node) + 1
        lines[at:at] = block
        return "".join(lines)

    key, seq = keys[role]
    if not isinstance(seq, yaml.SequenceNode) or not seq.value:
        raise SystemExit(f"{cid}.{role} is not a list; edit it by hand")
    if seq.flow_style:
        col = node.value[0][0].start_mark.column + 2
        old = [text[v.start_mark.index : v.end_mark.index] for v in seq.value]
        block = "".join(f"\n{' ' * col}- {i}" for i in [*old, *items])
        return text[: key.end_mark.index] + ":" + block + text[seq.end_mark.index :]
    first = lines[seq.value[0].start_mark.line]
    dash = re.match(r"\s*", first).group(0) if first.lstrip().startswith("-") else " " * (seq.value[0].start_mark.column - 2)
    at = last_content(seq) + 1
    lines[at:at] = [f"{dash}- {i}\n" for i in items]
    return "".join(lines)


def _write(texts: Dict[str, str], file: str, edits: List[Tuple[str, str, List[str]]], root: Path) -> None:
    """Apply ``(cid, role, paths)`` edits to one area file; load it back and check before writing."""
    text = texts[file]
    for cid, role, paths in edits:
        text = add_paths(text, cid, role, paths)
    before, after = load({file: texts[file]}), load({file: text})
    for cid, role, paths in edits:
        had = [r.path for r in before.nodes[cid].role(role)]
        has = [r.path for r in after.nodes[cid].role(role)] if cid in after.nodes else []
        if has != had + paths or len(after.diagnostics) > len(before.diagnostics):
            raise SystemExit(f"could not add the paths to {cid}.{role} in {file} without changing other lines; nothing written")
    (root / file).write_text(text, encoding="utf-8")


class _Map:
    """The head's map with what the authoring commands need: claims, sizes and the file list."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        top = Path(_git(self.root, "rev-parse", "--show-toplevel").strip()).resolve()
        if top != self.root:
            raise SystemExit(f"run it on the repository root ({top}), not a folder inside it")
        head = _head_tree(self.root)
        self.files = head.files
        self.texts = _area_texts(head)
        if not self.texts:
            raise SystemExit("no area files under docs/capabilities/; write one node first (see docs/capabilities.md)")
        self.cmap: CapabilityMap = load(self.texts)
        self.sizes = {p: v for p, v in eligible_loc(self.root).items() if p in self.files}
        self.owners: Dict[str, List[str]] = {}
        for cid, n in self.cmap.nodes.items():
            for p in n.code_paths():
                self.owners.setdefault(p, []).append(cid)
        self.tested = {r.path for n in self.cmap.nodes.values() for r in n.role("tests")}

    def node(self, cid: str) -> Capability:
        if cid not in self.cmap.nodes:
            raise SystemExit(f"{cid} is not a capability ID in docs/capabilities/")
        return self.cmap.nodes[cid]

    def folder(self, arg: str) -> str:
        """A folder argument as a repo-relative prefix: given from the repo root, or from the shell's folder."""
        p = Path(arg)
        if p.is_absolute() or (Path.cwd() / p).exists():
            try:
                rel = (Path.cwd() / p).resolve().relative_to(self.root).as_posix()
            except ValueError:
                raise SystemExit(f"{arg} is outside the repository") from None
            return "" if rel == "." else rel
        return arg.strip("/")

    def under(self, prefix: str) -> List[str]:
        return sorted(p for p in self.files if not prefix or p == prefix or p.startswith(prefix + "/"))


def claim(root: Path, cid: str, folder: str, tests: Optional[str] = None) -> str:
    m = _Map(root)
    n = m.node(cid)
    prefix = m.folder(folder)
    inside = [p for p in m.under(prefix) if p in m.sizes]
    if not inside:
        raise SystemExit(f"{folder} holds no code files that Srcly counts")
    code = [p for p in inside if p not in m.owners]
    elsewhere = [p for p in inside if p in m.owners and cid not in m.owners[p]]
    test_files: List[str] = []
    if tests is not None:
        test_files = [p for p in m.under(m.folder(tests)) if file_classes.classify(p)[0] in TEST_CLASSES and p not in m.tested]
    edits = [(cid, role, paths) for role, paths in (("implementation", code), ("tests", test_files)) if paths]
    if edits:
        _write(m.texts, n.file, edits, m.root)

    out = [f"{cid} ({n.file}):"]
    out.append(f"  claimed {len(code)} code files, {sum(m.sizes[p] for p in code):,} LOC")
    out += [f"    + {p} ({m.sizes[p]:,} LOC)" for p in code]
    if tests is not None:
        out.append(f"  linked {len(test_files)} test files")
        out += [f"    + {p}" for p in test_files]
    if elsewhere:
        out.append(f"  skipped {len(elsewhere)} files claimed elsewhere, {sum(m.sizes[p] for p in elsewhere):,} LOC")
        out += [f"    = {p} ({', '.join(m.owners[p])})" for p in elsewhere]
    if not edits:
        out.append("  nothing to add; the area file is unchanged")
    return "\n".join(out)


def _suggestions(m: _Map) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]], List[str]]:
    """One proposed owner per unclaimed code file; the files several capabilities import (plumbing,
    with those capabilities); and the files with no link to any claimed file."""
    deps = links.imports(m.root)
    users: Dict[str, Set[str]] = {}
    for src, targets in deps.items():
        for t in targets:
            users.setdefault(t, set()).add(src)
    unclaimed = sorted(p for p in m.sizes if p not in m.owners)
    together: Dict[str, List[Set[str]]] = {p: [] for p in unclaimed}
    for files in links.commits(m.root):
        for p in files & together.keys():
            together[p].append(files - {p})

    owner: Dict[str, Tuple[str, bool]] = {p: (cids[0], False) for p, cids in m.owners.items() if len(cids) == 1}
    picks: Dict[str, Dict[str, Any]] = {}
    shared: Dict[str, List[str]] = {}
    for _ in range(ROUNDS):
        placed = {}
        for p in unclaimed:
            if p in picks or p in shared:
                continue
            ins: Dict[str, List[str]] = {}
            outs: Dict[str, List[str]] = {}
            for src in users.get(p, ()):
                if src in owner:
                    ins.setdefault(owner[src][0], []).append(src)
            for t in deps.get(p, ()):
                if t in owner:
                    outs.setdefault(owner[t][0], []).append(t)
            if len(ins) >= 2:
                # Imported across capabilities: the nearest capability above all of them owns it, if any.
                common = _common_ancestor(m.cmap, list(ins))
                if common is not None:
                    users_of = sorted(f for fs in ins.values() for f in fs)
                    placed[p] = {
                        "path": p,
                        "loc": m.sizes[p],
                        "owner": common,
                        "score": float(2 * len(users_of)),
                        "reason": f"imported by files of {len(ins)} capabilities at or under it ({_few(sorted(ins), 3)})",
                    }
                    continue
                if len(ins) >= SHARED:
                    shared[p] = sorted(ins)
                    continue
            co: Counter = Counter()
            for files in together[p]:
                co.update({owner[f][0] for f in files if f in owner})
            scores = {c: 2 * len(ins.get(c, ())) + len(outs.get(c, ())) + 0.5 * min(co[c], 10) for c in {*ins, *outs, *co}}
            if not scores:
                continue
            ranked = sorted(scores, key=lambda c: (-scores[c], c))
            best = ranked[0]
            if not ins.get(best) and not outs.get(best) and co[best] < 2:
                continue  # one shared commit is not a reason
            why = []
            if ins.get(best):
                why.append(f"imported by {len(ins[best])} of its files ({_few(ins[best])})")
            if outs.get(best):
                why.append(f"imports {len(outs[best])} of its files ({_few(outs[best])})")
            if co[best]:
                why.append(f"changed with its files in {co[best]} commit{'s' if co[best] > 1 else ''}")
            if any(owner[f][1] for f in ins.get(best, []) + outs.get(best, [])):
                why.append("through files suggested here")
            pick = {"path": p, "loc": m.sizes[p], "owner": best, "score": scores[best], "reason": "; ".join(why)}
            if len(ranked) > 1 and scores[ranked[1]] >= 0.75 * scores[best]:
                pick["runner_up"] = {"owner": ranked[1], "score": scores[ranked[1]]}
            placed[p] = pick
        if not placed:
            break
        picks.update(placed)
        owner.update({p: (s["owner"], True) for p, s in placed.items()})
    return [picks[p] for p in unclaimed if p in picks], shared, [p for p in unclaimed if p not in picks and p not in shared]


def _common_ancestor(cmap: CapabilityMap, cids: List[str]) -> Optional[str]:
    """The nearest capability that is, or is above, every one of ``cids``."""
    chains = [[c, *cmap.ancestors(c)] for c in cids]
    shared = set(chains[0]).intersection(*chains[1:])
    return next((c for c in chains[0] if c in shared), None)


def _few(paths: List[str], n: int = 2) -> str:
    paths = sorted(paths)
    return ", ".join(paths[:n]) + (f", +{len(paths) - n} more" if len(paths) > n else "")


def suggest(root: Path, *, write: bool = False, fmt: str = "text") -> str:
    m = _Map(root)
    picks, shared, lost = _suggestions(m)
    by_node: Dict[str, List[Dict[str, Any]]] = {}
    for s in picks:
        by_node.setdefault(s["owner"], []).append(s)
    if write:
        by_file: Dict[str, List[Tuple[str, str, List[str]]]] = {}
        for cid, items in by_node.items():
            by_file.setdefault(m.cmap.nodes[cid].file, []).append((cid, "implementation", [s["path"] for s in items]))
        for file, edits in by_file.items():
            _write(m.texts, file, edits, m.root)
    placed_loc = sum(s["loc"] for s in picks)
    lost_loc = sum(m.sizes[p] for p in lost)
    if fmt == "json":
        return json.dumps(
            {
                "written": write,
                "placed": {"files": len(picks), "loc": placed_loc},
                "shared": [{"path": p, "loc": m.sizes[p], "imported_by": cids} for p, cids in shared.items()],
                "unplaced": {"files": len(lost), "loc": lost_loc, "paths": lost},
                "suggestions": picks,
            },
            indent=2,
        )
    shared_loc = sum(m.sizes[p] for p in shared)
    total = len(picks) + len(shared) + len(lost)
    out = [
        f"# srcly capabilities suggest: placed {len(picks)} of {total} unclaimed code files "
        f"({placed_loc:,} of {placed_loc + shared_loc + lost_loc:,} LOC).",
        f"# {len(shared)} files ({shared_loc:,} LOC) are imported by {SHARED} or more capabilities: plumbing, listed below.",
        f"# {len(lost)} files ({lost_loc:,} LOC) have no import or co-change link to a claimed file.",
        "# Written to the area files." if write else "# Copy the lines you agree with, or accept them all with --write.",
    ]
    for file in sorted({m.cmap.nodes[c].file for c in by_node}):
        out += ["", f"# {file}"]
        for cid in [c for c in m.cmap.nodes if c in by_node and m.cmap.nodes[c].file == file]:
            items = by_node[cid]
            n = m.cmap.nodes[cid]
            if n.state == "built" and not n.code_paths() and not n.role("tests"):
                out.append(f"# {cid} claims no code yet: with these files it needs a test, such as a scope: subtree one")
            out += [f"{cid}:  # +{len(items)} files, {sum(s['loc'] for s in items):,} LOC", "  implementation:"]
            for s in items:
                close = f"; close: {s['runner_up']['owner']}" if "runner_up" in s else ""
                out.append(f"    - {_scalar(s['path'])}  # {s['loc']:,} LOC; {s['reason']}{close}")
    if shared:
        out += ["", "# Shared plumbing (claim under a shared area such as app-shell, or leave unclaimed):"]
        for p in sorted(shared, key=lambda p: (-m.sizes[p], p))[:15]:
            out.append(f"#   {m.sizes[p]:>6,} {p}: imported by {len(shared[p])} capabilities ({_few(shared[p], 3)})")
    if lost:
        out += ["", "# No owner found (largest first):"]
        out += [f"#   {m.sizes[p]:>6,} {p}" for p in sorted(lost, key=lambda p: (-m.sizes[p], p))[:15]]
    return "\n".join(out)
