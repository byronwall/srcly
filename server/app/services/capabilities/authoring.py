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
import posixpath
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

from app.services import file_classes
from app.services.cache import write_atomic
from app.services.capabilities import anchors, links
from app.services.capabilities.check import TEST_CLASSES, _area_texts, _head_tree, _git, eligible_sizes
from app.services.capabilities.model import CODE_ROLES, Capability, CapabilityMap, _StrictLoader, load

ROUNDS = 5  # suggest: files placed in one round can place the files only they link to, in the next
SHARED = 3  # suggest: a file that this many capabilities import is plumbing, not one capability's code


def _scalar(path: str) -> str:
    """``path`` as a YAML scalar on one line, quoted only when YAML needs it (``[id].tsx``)."""
    out = yaml.safe_dump(path, width=10**9)
    return out[: -len("\n...\n")] if out.endswith("\n...\n") else out.rstrip("\n")


def add_paths(text: str, cid: str, role: str, paths: List[str], only: Optional[List[str]] = None) -> str:
    """``text`` with ``paths`` appended to ``cid``'s ``role`` list, every other line kept. With ``only``,
    each path is a ``{path, only}`` item instead of a plain path."""
    if re.search("\r(?!\n)|[\x85\u2028\u2029]", text):
        raise SystemExit("the area file has unusual line breaks; edit it by hand")
    if any(getattr(ev, "anchor", None) for ev in yaml.parse(text, Loader=yaml.SafeLoader)):
        raise SystemExit("the area file uses YAML anchors or aliases; edit it by hand")
    doc = yaml.compose(text, Loader=yaml.SafeLoader)
    node = next((v for k, v in (doc.value if isinstance(doc, yaml.MappingNode) else []) if k.value == cid), None)
    if not isinstance(node, yaml.MappingNode) or node.flow_style or not node.value:
        raise SystemExit(f"{cid} is not a block map in its area file; edit it by hand")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += nl

    def item(p: str, dash: str) -> str:
        """One list item's text after ``- ``; ``dash`` is the whitespace before the dash."""
        if only is None:
            return _scalar(p)
        return f"path: {_scalar(p)}{nl}{dash}  only: [{', '.join(_scalar(x) for x in only)}]"

    def last_content(node: yaml.Node) -> int:
        """The last line of ``node`` that holds YAML, not a blank or a comment."""
        # A block collection ends where the next token starts; its last scalar or flow item ends exactly.
        while isinstance(node, (yaml.MappingNode, yaml.SequenceNode)) and not node.flow_style and node.value:
            node = node.value[-1][1] if isinstance(node, yaml.MappingNode) else node.value[-1]
        mark = node.end_mark
        i = mark.line if mark.column > 0 else mark.line - 1
        # Inside a block scalar (| or >) a line starting with # is text, not a comment.
        block_scalar = isinstance(node, yaml.ScalarNode) and node.style in ("|", ">")
        # A keep (|+ or >+) scalar owns its trailing blank lines: only it ends a value in two newlines.
        if block_scalar and node.value.endswith("\n\n"):
            return i
        while i >= 0 and (not lines[i].strip() or (not block_scalar and lines[i].lstrip().startswith("#"))):
            i -= 1
        return i

    keys = {k.value: (k, v) for k, v in node.value}
    if role not in keys:
        col = node.value[0][0].start_mark.column
        block = [f"{' ' * col}{role}:{nl}", *(f"{' ' * (col + 2)}- {item(p, ' ' * (col + 2))}{nl}" for p in paths)]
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
        span = text[seq.start_mark.index : seq.end_mark.index]
        if "#" in text[key.end_mark.index : seq.start_mark.index] or ("#" in span and seq.start_mark.line != seq.end_mark.line):
            raise SystemExit(f"{cid}.{role} is a flow list with comments inside; edit it by hand")
        col = node.value[0][0].start_mark.column + 2
        old = [text[v.start_mark.index : v.end_mark.index] for v in seq.value]
        block = "".join(f"{nl}{' ' * col}- {i}" for i in [*old, *(item(p, ' ' * col) for p in paths)])
        rest = text[seq.end_mark.index :]
        comment = re.match(r"[ \t]*#[^\r\n]*", rest)  # a comment on the list's line stays on the key's line
        if comment:
            rest = rest[comment.end() :]
        return text[: key.end_mark.index] + ":" + (comment.group(0) if comment else "") + block + rest
    first = lines[seq.value[0].start_mark.line]
    dash = re.match(r"\s*", first).group(0) if first.lstrip().startswith("-") else " " * (seq.value[0].start_mark.column - 2)
    at = last_content(seq) + 1
    lines[at:at] = [f"{dash}- {item(p, dash)}{nl}" for p in paths]
    return "".join(lines)


def add_names(text: str, cid: str, role: str, path: str, names: List[str]) -> str:
    """``text`` with ``names`` appended to the ``only:`` list of ``cid``'s ``{path, only}`` item in ``role``."""
    doc = yaml.compose(text, Loader=yaml.SafeLoader)
    node = next((v for k, v in (doc.value if isinstance(doc, yaml.MappingNode) else []) if k.value == cid), None)
    seq = next((v for k, v in (node.value if isinstance(node, yaml.MappingNode) else []) if k.value == role), None)
    entry = next(
        (i for i in (seq.value if isinstance(seq, yaml.SequenceNode) else []) if isinstance(i, yaml.MappingNode) and any(k.value == "path" and v.value == path for k, v in i.value)),
        None,
    )
    only = next((v for k, v in (entry.value if entry is not None else []) if k.value == "only"), None)
    if not isinstance(only, yaml.SequenceNode) or not only.value:
        raise SystemExit(f"{cid}.{role} has no only: list for {path}; edit it by hand")
    nl = "\r\n" if "\r\n" in text else "\n"
    if only.flow_style:
        span = text[only.start_mark.index : only.end_mark.index]
        if "#" in span:
            raise SystemExit(f"the only: list for {path} has comments inside; edit it by hand")
        old = [text[v.start_mark.index : v.end_mark.index] for v in only.value]
        return text[: only.start_mark.index] + f"[{', '.join([*old, *(_scalar(x) for x in names)])}]" + text[only.end_mark.index :]
    last = only.value[-1]
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += nl
    first = lines[only.value[0].start_mark.line]
    dash = re.match(r"\s*", first).group(0)
    at = last.end_mark.line if last.end_mark.column > 0 else last.end_mark.line - 1
    lines[at + 1 : at + 1] = [f"{dash}- {_scalar(x)}{nl}" for x in names]
    return "".join(lines)


def _write(root: Path, plan: Dict[str, List[Tuple[str, str, List[str]]]]) -> None:
    """Apply ``{area file: [(cid, role, paths)]}``. Every edited file must parse to exactly its old
    document plus those paths; all are checked before any is written, so a refusal changes nothing."""
    out: Dict[Path, str] = {}
    for file, edits in plan.items():
        path = root / file
        old = path.read_bytes().decode("utf-8")  # no newline translation: CRLF stays CRLF
        text = old
        for cid, role, paths in edits:
            text = add_paths(text, cid, role, paths)
        expected = yaml.load(old, Loader=_StrictLoader)
        for cid, role, paths in edits:
            expected[cid][role] = list(expected[cid].get(role) or []) + paths
        if yaml.load(text, Loader=_StrictLoader) != expected:
            raise SystemExit(f"could not add the paths to {file} without changing anything else; nothing written")
        out[path] = text
    for path, text in out.items():
        write_atomic(path, text.encode("utf-8"))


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
        self.sizes = {p: v["loc"] for p, v in eligible_sizes(self.root).items() if p in self.files}
        self.owners: Dict[str, List[str]] = {}
        for cid, n in self.cmap.nodes.items():
            for p in n.code_paths():
                self.owners.setdefault(p, []).append(cid)
        self.tested = {r.path for n in self.cmap.nodes.values() for r in n.role("tests")}

    def proven(self, cid: str) -> bool:
        """Whether a test file proves ``cid``: one of its own, or an ancestor's ``scope: subtree`` one.
        A README or a missing path proves nothing, as in the check's ``missing-test``."""
        refs = [*self.cmap.nodes[cid].role("tests"), *(r for a in self.cmap.ancestors(cid) for r in self.cmap.nodes[a].role("tests") if r.scope)]
        return any(r.path in self.files and file_classes.classify(r.path, self.root)[0] in TEST_CLASSES for r in refs)

    def node(self, cid: str) -> Capability:
        if cid not in self.cmap.nodes:
            raise SystemExit(f"{cid} is not a capability ID in docs/capabilities/")
        return self.cmap.nodes[cid]

    def folder(self, arg: str) -> str:
        """A folder (or file) argument as a repo-relative prefix. It may be written from the repo root
        or from the shell's folder; it must name files in the repo, and only one way."""
        cands = []
        if not Path(arg).is_absolute():
            rel = posixpath.normpath(arg.replace("\\", "/"))
            if rel != ".." and not rel.startswith("../"):
                cands.append("" if rel == "." else rel)
        try:
            rel = (Path.cwd() / arg).resolve().relative_to(self.root).as_posix()
            cands.append("" if rel == "." else rel)
        except ValueError:
            pass
        found = list(dict.fromkeys(c for c in cands if self.under(c)))
        if not found:
            raise SystemExit(f"{arg} names no file or folder in the repository")
        if len(found) > 1:
            raise SystemExit(f"{arg} could be {found[0]} (from the repo root) or {found[1]} (from here); pass the one you mean")
        return found[0]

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
        if n.state == "untested":
            raise SystemExit(f"{cid} has state: untested; remove the state and its reason before linking tests")
        test_files = [p for p in m.under(m.folder(tests)) if file_classes.classify(p, m.root)[0] in TEST_CLASSES and p not in m.tested]
    edits = [(cid, role, paths) for role, paths in (("implementation", code), ("tests", test_files)) if paths]
    proves = any(file_classes.classify(p, m.root)[0] in TEST_CLASSES for p in test_files)
    if code and n.state == "built" and not n.code_paths() and not m.proven(cid) and not proves:
        raise SystemExit(f"{cid} has no test, so claiming code would fail missing-test; pass --tests <folder>, or link a test first")
    if edits:
        _write(m.root, {n.file: edits})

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


def file_declarations(root: Path, path: str) -> Dict[str, Any]:
    """The declarations of ``path`` an ``only:`` can name, each with the capabilities that claim it:
    by name through ``only:``, or the whole file. For the inspector's assign action."""
    m = _Map(root)
    if path not in m.sizes:
        raise SystemExit(f"{path} is not a code file that Srcly counts")
    if not anchors.supported(path):
        raise SystemExit("only: works in TS, JS and Python files")
    found = anchors.declarations(m.root, [path]).get(path, {})
    whole = [cid for cid, n in m.cmap.nodes.items() if any(r.path == path and r.only is None for r in n.refs if r.role in CODE_ROLES)]
    named: Dict[str, List[str]] = {}
    for cid, n in m.cmap.nodes.items():
        for r in n.refs:
            if r.role in CODE_ROLES and r.path == path and r.only:
                for x in r.only:
                    named.setdefault(x, []).append(cid)
    decls = []
    for name, cands in sorted(found.items(), key=lambda kv: (kv[1][0].line, kv[0])):
        if len(cands) != 1:  # a name an only: cannot pick out
            continue
        a = cands[0]
        decls.append({"name": name, "line": a.line, "end_line": a.end_line, "detail": a.detail, "claimed_by": list(dict.fromkeys(named.get(name, [])))})
    return {"path": path, "loc": m.sizes[path], "whole_file": whole, "declarations": decls}


def claim_names(root: Path, cid: str, path: str, names: List[str]) -> str:
    """Add ``names`` to ``cid``'s ``only:`` claim on ``path``: into its existing ``{path, only}`` item, or as
    a new ``implementation`` item. Each name must be exactly one declaration in the file."""
    m = _Map(root)
    n = m.node(cid)
    path = m.folder(path)
    if path not in m.sizes:
        raise SystemExit(f"{path} is not a code file that Srcly counts")
    if not anchors.supported(path):
        raise SystemExit("only: works in TS, JS and Python files")
    refs = [r for r in n.refs if r.role in CODE_ROLES and r.path == path]
    if any(r.only is None for r in refs):
        raise SystemExit(f"{cid} already claims all of {path}; nothing to add")
    found = anchors.declarations(m.root, [path]).get(path, {})
    for x in names:
        cands = found.get(x, [])
        if len(cands) != 1:
            near = ", ".join(sorted(k for k in found if k.split(".")[-1] == x.split(".")[-1])[:5])
            raise SystemExit(f"{x!r} matches {len(cands)} declarations in {path}" + (f"; did you mean {near}?" if near and not cands else ""))
    have = [x for r in refs for x in r.only or []]
    new = [x for x in dict.fromkeys(names) if x not in have]
    if new and n.state == "built" and not n.code_paths() and not m.proven(cid):
        raise SystemExit(f"{cid} has no test, so claiming code would fail missing-test; link a test first")
    if new:
        file = root.resolve() / n.file
        old = file.read_bytes().decode("utf-8")
        role = refs[0].role if refs else "implementation"
        text = add_names(old, cid, role, path, new) if refs else add_paths(old, cid, role, [path], only=new)
        expected = yaml.load(old, Loader=_StrictLoader)
        items = list(expected[cid].get(role) or [])
        hit = next((i for i in items if isinstance(i, dict) and i.get("path") == path), None)
        if hit is not None:
            hit["only"] = list(hit["only"]) + new
        else:
            items.append({"path": path, "only": new})
        expected[cid][role] = items
        if yaml.load(text, Loader=_StrictLoader) != expected:
            raise SystemExit(f"could not add the names to {n.file} without changing anything else; nothing written")
        write_atomic(file, text.encode("utf-8"))
    others = sorted({c for c in m.owners.get(path, []) if c != cid})
    out = [f"{cid} ({n.file}):", f"  {path}: added {len(new)} of {len(names)} names to only:"]
    out += [f"    + {x} (lines {found[x][0].line}-{found[x][0].end_line})" for x in new]
    out += [f"    = {x} (already claimed)" for x in names if x not in new]
    if others:
        out.append(f"  also claimed by: {', '.join(others)}")
    return "\n".join(out)


def _suggestions(m: _Map, closed: Set[str] = frozenset()) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]], List[str]]:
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

    def judge(p: str) -> Optional[Tuple[str, Any]]:
        """``("pick", suggestion)``, ``("shared", capabilities)`` or None, from the owners known now."""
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
            if common is not None and common not in closed:
                users_of = sorted(f for fs in ins.values() for f in fs)
                return "pick", {
                    "path": p,
                    "loc": m.sizes[p],
                    "owner": common,
                    "score": float(2 * len(users_of)),
                    "reason": f"imported by files of {len(ins)} capabilities at or under it ({_few(sorted(ins), 3)})",
                    "_evidence": set(users_of),
                }
            if len(ins) >= SHARED:
                return "shared", sorted(ins)
        co: Counter = Counter()
        co_files: Dict[str, Set[str]] = {}
        for files in together[p]:
            co.update({owner[f][0] for f in files if f in owner})
            for f in files:
                if f in owner:
                    co_files.setdefault(owner[f][0], set()).add(f)
        scores = {c: 2 * len(ins.get(c, ())) + len(outs.get(c, ())) + 0.5 * min(co[c], 10) for c in {*ins, *outs, *co} - closed}
        if not scores:
            return None
        ranked = sorted(scores, key=lambda c: (-scores[c], c))
        best = ranked[0]
        if not ins.get(best) and not outs.get(best) and co[best] < 2:
            return None  # one shared commit is not a reason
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
        pick["_evidence"] = {*ins.get(best, ()), *outs.get(best, ()), *co_files.get(best, ())}
        if len(ranked) > 1 and scores[ranked[1]] >= 0.75 * scores[best]:
            pick["runner_up"] = {"owner": ranked[1], "score": scores[ranked[1]]}
        return "pick", pick

    picks: Dict[str, Dict[str, Any]] = {}
    shared: Dict[str, List[str]] = {}

    def apply(p: str, verdict: Tuple[str, Any]) -> bool:
        """Record a verdict; True when it changes what was recorded for ``p``."""
        kind, value = verdict
        if kind == "pick":
            if p in picks and picks[p]["owner"] == value["owner"]:
                picks[p] = value  # the reason can name the newer evidence
                return False
            shared.pop(p, None)
            picks[p] = value
            owner[p] = (value["owner"], True)
            return True
        if shared.get(p) == value:
            return False
        picks.pop(p, None)
        owner.pop(p, None)
        shared[p] = value
        return True

    # Place in rounds: a file placed in one round is evidence for the files only it links to.
    for _ in range(ROUNDS):
        verdicts = {p: v for p in unclaimed if p not in picks and p not in shared and (v := judge(p))}
        if not verdicts:
            break
        for p, v in verdicts.items():
            apply(p, v)
    # Settle: a later pick can change an earlier file's evidence (a second importer makes it shared).
    for _ in range(ROUNDS):
        changed = False
        for p in [*picks, *shared]:
            v = judge(p)
            if v is not None:
                changed |= apply(p, v)
            elif p in picks:  # its evidence became plumbing or moved away
                del picks[p]
                owner.pop(p, None)
                changed = True
        if not changed:
            break
    # Keep only picks whose chain of evidence reaches a file the map claims today; two suggested
    # files that only cite each other prove nothing.
    grounded: Set[str] = set()
    grew = True
    while grew:
        grew = False
        for p, s in picks.items():
            if p not in grounded and any((f in owner and not owner[f][1]) or f in grounded for f in s["_evidence"]):
                grounded.add(p)
                grew = True
    for p in [p for p in picks if p not in grounded]:
        del picks[p]
    for s in picks.values():
        del s["_evidence"]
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

    def needs_test(cid: str) -> bool:
        # Code on a built node with no code and no test of its own or from above fails missing-test.
        n = m.cmap.nodes[cid]
        return n.state == "built" and not n.code_paths() and not m.proven(cid)

    picks, shared, lost = _suggestions(m)
    blocked = {s["owner"] for s in picks if needs_test(s["owner"])}
    if write:
        # Plan again with those owners closed, so no written file leans on a pick that is not written.
        for _ in range(ROUNDS):
            picks, shared, lost = _suggestions(m, blocked)
            more = {s["owner"] for s in picks if needs_test(s["owner"])} - blocked
            if not more:
                break
            blocked |= more
        picks = [s for s in picks if s["owner"] not in blocked]
    blocked = {c: f"{c} claims no code and links no test; with these files it would fail missing-test" for c in sorted(blocked)}
    for s in picks:
        if s["owner"] in blocked:
            s["blocked"] = blocked[s["owner"]]
    by_node: Dict[str, List[Dict[str, Any]]] = {}
    for s in picks:
        by_node.setdefault(s["owner"], []).append(s)
    if write:
        plan: Dict[str, List[Tuple[str, str, List[str]]]] = {}
        for cid, items in by_node.items():
            plan.setdefault(m.cmap.nodes[cid].file, []).append((cid, "implementation", [s["path"] for s in items]))
        _write(m.root, plan)
    placed_loc = sum(s["loc"] for s in picks)
    lost_loc = sum(m.sizes[p] for p in lost)
    if fmt == "json":
        return json.dumps(
            {
                "written": write,
                "blocked": [{"owner": c, "reason": r} for c, r in blocked.items()],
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
        (f"# Written to the area files. Left out, because each needs a test first: {', '.join(blocked)}." if blocked else "# Written to the area files.")
        if write
        else "# Copy the lines you agree with, or accept them all with --write.",
    ]
    for file in sorted({m.cmap.nodes[c].file for c in by_node}):
        out += ["", f"# {file}"]
        for cid in [c for c in m.cmap.nodes if c in by_node and m.cmap.nodes[c].file == file]:
            items = by_node[cid]
            if cid in blocked:
                out.append(f"# Not written by --write: {blocked[cid]}. Link a test (a scope: subtree one covers its children too).")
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
