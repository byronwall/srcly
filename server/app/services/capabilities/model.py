"""
Load and validate a repo's capabilities: every ``docs/capabilities/*.yaml`` area file, read as one map.

The schema is in ``docs/capabilities.md``. Each area file is a flat map of stable IDs to
capabilities, with ``parent`` for the hierarchy, a ``promise`` of observable behavior, and exact
file paths grouped by role. An ``only:`` list narrows a path to named declarations or test titles.

Loading takes file texts, not paths on disk, so the head and the base of a check read the map with
one code path. Paths are kept exactly as written: a path that is not already canonical (``./a``,
``a//b``, a trailing slash) is an error, never silently fixed. Brackets are legal (``[id].tsx`` is
a route file); a glob that matches no file fails as a stale pointer at check time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

import yaml

AREA_DIR = "docs/capabilities"
GUIDE_DIR = AREA_DIR + "/guides"
GUIDE_FIELDS = {"title", "intro", "sections"}
SECTION_FIELDS = {"title", "text", "capabilities", "code"}
ROLES = ("entry", "implementation", "tests")
CODE_ROLES = ("entry", "implementation")
FIELDS = {"title", "promise", "how", "parent", "order", "state", "reason", "tasks", "entry", "implementation", "tests", "docs", "uses"}
STATES = ("planned", "built", "untested")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

Severity = Literal["error", "review", "warning"]


@dataclass
class Diagnostic:
    rule: str
    severity: Severity
    message: str
    file: Optional[str] = None  # the area file
    node: Optional[str] = None
    path: Optional[str] = None  # the code path the diagnostic is about
    suggestion: Optional[str] = None

    def to_json(self) -> Dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class Ref:
    role: str
    path: str
    only: Optional[List[str]] = None  # None: the whole file
    scope: Optional[str] = None  # "subtree": a test that also proves every descendant (tests only)
    layer: Optional[str] = None  # a `[layers]` name that places the whole file, ahead of the globs (code refs only)


@dataclass
class Capability:
    id: str
    file: str
    title: str = ""
    promise: str = ""
    how: Optional[str] = None  # how it works: steps, data, interaction; the promise stays the contract
    parent: Optional[str] = None
    order: Optional[int] = None  # place among its siblings; used only when every sibling has one
    state: str = "built"
    reason: Optional[str] = None  # why a node is untested: required with, and only with, state: untested
    tasks: List[str] = field(default_factory=list)
    refs: List[Ref] = field(default_factory=list)  # entry, implementation and tests, in file order
    docs: List[str] = field(default_factory=list)
    children: List[str] = field(default_factory=list)
    # Authored labels for edges the import graph derives: other capability ID → one sentence of data flow.
    uses: Dict[str, str] = field(default_factory=dict)

    def role(self, role: str) -> List[Ref]:
        return [r for r in self.refs if r.role == role]

    def code_paths(self) -> List[str]:
        """Distinct paths this node claims as code (``entry`` or ``implementation``), in order."""
        return list(dict.fromkeys(r.path for r in self.refs if r.role in CODE_ROLES))


@dataclass
class CapabilityMap:
    nodes: Dict[str, Capability]
    files: List[str]
    diagnostics: List[Diagnostic]

    def roots(self) -> List[str]:
        return [i for i, n in self.nodes.items() if n.parent is None or n.parent not in self.nodes]

    def ancestors(self, cid: str) -> List[str]:
        """The parent chain of ``cid``, nearest first."""
        out: List[str] = []
        cur = self.nodes[cid].parent
        while cur is not None and cur in self.nodes:
            out.append(cur)
            cur = self.nodes[cur].parent
        return out


@dataclass
class GuideSection:
    title: str = ""
    text: str = ""
    capabilities: List[str] = field(default_factory=list)  # canonical capability IDs
    code: List[Ref] = field(default_factory=list)  # role "code": a whole file, or `only:` names in it


@dataclass
class Guide:
    """
    A walkthrough of one subsystem in its own order (#527). It points into the map (capability IDs)
    or straight at code (``{path, only}``), and owns no coverage: the check sizes and lints the map
    alone, and only asks that each guide reference still resolves.
    """

    id: str
    file: str
    title: str = ""
    intro: str = ""
    sections: List[GuideSection] = field(default_factory=list)


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that fails on a duplicate key instead of keeping the last one."""


def _construct_mapping(loader: _StrictLoader, node: yaml.MappingNode, deep: bool = False) -> Dict[Any, Any]:
    out: Dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, (str, int, float, bool)) and key is not None:
            raise yaml.constructor.ConstructorError(None, None, "a key must be plain text", key_node.start_mark)
        if key in out:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark
            )
        out[key] = loader.construct_object(value_node, deep=deep)
    return out


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def _yaml_message(exc: Exception, text: str) -> str:
    """The YAML error as one line. A `[ ]` list that stops at a `[`, `{` or a stray quote (a path such as
    `routes/[id]/x.tsx`) gets the line and the fix, since the parser's own words do not say what to change."""
    msg = f"not valid YAML: {exc}".replace("\n", " ")
    mark = getattr(exc, "problem_mark", None)
    if mark is not None and "flow " in str(exc) and mark.line < len(text.splitlines()):
        line = text.splitlines()[mark.line].strip()
        msg += f" · line {mark.line + 1} is `{line}`: quote it"
        msg += " (an unquoted `[`, `{`, or comma ends a `[ ]` item), or write the list as a block list, one `- item` per line"
    return msg


def is_area_file(rel: str) -> bool:
    head, _, name = rel.rpartition("/")
    return head == AREA_DIR and name.endswith(".yaml") and not name.startswith(".")


def is_guide_file(rel: str) -> bool:
    head, _, name = rel.rpartition("/")
    return head == GUIDE_DIR and name.endswith(".yaml") and not name.startswith(".")


def load_guides(texts: Dict[str, str]) -> tuple[List[Guide], List[Diagnostic]]:
    """Parse the guide files ``{repo-relative path: text}``. References are resolved by the check, not here."""
    diags: List[Diagnostic] = []
    guides: List[Guide] = []

    def err(message: str, file: str, node: Optional[str] = None, path: Optional[str] = None) -> None:
        # `node` names a capability; a guide's name can equal one, so a guide diagnostic is known by its file.
        diags.append(Diagnostic("invalid-data", "error", message, file=file, path=path))

    for file in sorted(texts):
        gid = file.rpartition("/")[2].removesuffix(".yaml")
        if not ID_RE.match(gid):
            err(f"guide file name {gid!r} must be lower-kebab-case", file)
            continue
        try:
            data = yaml.load(texts[file], Loader=_StrictLoader)
        except (yaml.YAMLError, ValueError, TypeError) as exc:
            err(_yaml_message(exc, texts[file]), file)
            continue
        if not isinstance(data, dict):
            err("a guide must be a map with title, intro and sections", file)
            continue
        g = Guide(gid, file)
        for key in data:
            if key not in GUIDE_FIELDS:
                err(f"unknown field {key!r}", file)
        if isinstance(data.get("title"), str) and data["title"].strip():
            g.title = " ".join(data["title"].split())
        else:
            err("title must be non-empty text", file)
        if "intro" in data:
            if isinstance(data["intro"], str) and data["intro"].strip():
                g.intro = data["intro"].strip()
            else:
                err("intro must be non-empty text", file)
        sections = data.get("sections")
        if not isinstance(sections, list) or not sections:
            err("sections must be a non-empty list", file)
            sections = []
        for i, raw in enumerate(sections):
            where = f"sections[{i}]"
            if not isinstance(raw, dict):
                err(f"{where}: a section must be a map", file)
                continue
            sec = GuideSection()
            for key in raw:
                if key not in SECTION_FIELDS:
                    err(f"{where}: unknown field {key!r}", file)
            for key in ("title", "text"):
                value = raw.get(key)
                if isinstance(value, str) and value.strip():
                    setattr(sec, key, " ".join(value.split()) if key == "title" else value.strip())
                else:
                    err(f"{where}: {key} must be non-empty text", file)
            if "capabilities" in raw:
                ids = raw["capabilities"]
                if isinstance(ids, list) and ids and all(isinstance(x, str) and x for x in ids):
                    sec.capabilities = list(dict.fromkeys(ids))
                else:
                    err(f"{where}: capabilities must be a non-empty list of capability IDs", file)
            if "code" in raw:
                if _non_empty_list(raw["code"], err, file, gid, f"{where}: code"):
                    for j, item in enumerate(raw["code"]):
                        ref = _ref("code", item, f"{where}: code[{j}]", file, gid, err)
                        if ref is not None:
                            sec.code.append(ref)
            if "capabilities" not in raw and "code" not in raw:
                err(f"{where}: name capabilities, code, or both", file)
            g.sections.append(sec)
        guides.append(g)
    return guides, diags


def path_problem(p: Any) -> Optional[str]:
    """Why ``p`` is not an exact repo-relative POSIX file path, or None."""
    if not isinstance(p, str) or not p:
        return "a path must be a non-empty string"
    if p != p.strip():
        return "a path must not start or end with whitespace"
    if "\\" in p:
        return "use forward slashes"
    if p.startswith("/"):
        return "use a repo-relative path, not an absolute one"
    if p.endswith("/"):
        return "name a file, not a folder"
    if any(part in ("", ".", "..") for part in p.split("/")):
        return "write the canonical path (no '.', '..' or '//')"
    return None


def load(texts: Dict[str, str]) -> CapabilityMap:
    """Parse and validate the area files ``{repo-relative path: text}`` as one map."""
    diags: List[Diagnostic] = []
    nodes: Dict[str, Capability] = {}
    files = sorted(texts)

    def err(message: str, file: str, node: Optional[str] = None, path: Optional[str] = None) -> None:
        diags.append(Diagnostic("invalid-data", "error", message, file=file, node=node, path=path))

    for file in files:
        try:
            data = yaml.load(texts[file], Loader=_StrictLoader)
        except (yaml.YAMLError, ValueError, TypeError) as exc:  # a bad implicit date raises ValueError
            err(_yaml_message(exc, texts[file]), file)
            continue
        if data is None:
            err("the area file is empty", file)
            continue
        if not isinstance(data, dict):
            err("an area file must be a map of capability IDs", file)
            continue
        for cid, raw in data.items():
            if not isinstance(cid, str) or not ID_RE.match(cid):
                err(f"ID {cid!r} must be lower-kebab-case", file)
                continue
            if cid in nodes:
                err(f"duplicate ID {cid!r}; it is also in {nodes[cid].file}", file, cid)
                continue
            if not isinstance(raw, dict):
                err("a capability must be a map of fields", file, cid)
                continue
            nodes[cid] = _node(cid, file, raw, err)

    for cid, n in nodes.items():
        if n.parent is None:
            continue
        if n.parent == cid:
            err("a capability cannot be its own parent", n.file, cid)
            n.parent = None
        elif n.parent not in nodes:
            err(f"parent {n.parent!r} is not a capability ID", n.file, cid)
            n.parent = None
    for cid, n in nodes.items():
        for target in list(n.uses):
            if target == cid or target not in nodes:
                err(f"uses: {target!r} is not another capability ID", n.file, cid)
                del n.uses[target]
    for cid in _cycle_members(nodes):
        err("the parent chain loops back to this capability", nodes[cid].file, cid)
        nodes[cid].parent = None
    for cid, n in nodes.items():
        if n.parent is not None:
            nodes[n.parent].children.append(cid)
    for cid, n in nodes.items():
        if any(r.scope for r in n.refs) and not n.children:
            err("a scope: subtree test needs children to pass to; write a plain test entry", n.file, cid)
    cmap = CapabilityMap(nodes, files, diags)
    _check_order(cmap)
    return cmap


def _check_order(cmap: CapabilityMap) -> None:
    """Warn when some siblings have ``order:`` and some do not, or two share a value: the view then sorts by size."""
    sets = [("root capabilities", cmap.roots())] + [(f"children of {cid}", n.children) for cid, n in cmap.nodes.items()]
    for where, ids in sets:
        given = [i for i in ids if cmap.nodes[i].order is not None]
        if not given:
            continue
        first = cmap.nodes[given[0]]
        if len(given) < len(ids):
            missing = [i for i in ids if cmap.nodes[i].order is None]
            msg = f"{len(given)} of the {len(ids)} {where} have order:, so the view sorts them by size; missing: {', '.join(missing)}"
            cmap.diagnostics.append(Diagnostic("partial-order", "warning", msg, file=first.file, node=given[0], suggestion="give every sibling an order:, or remove it from all"))
            continue
        seen: Dict[int, str] = {}
        for i in given:
            o = cmap.nodes[i].order
            if o in seen:
                msg = f"{seen[o]} and {i} both have order: {o}, so the view sorts the {where} by size"
                cmap.diagnostics.append(Diagnostic("partial-order", "warning", msg, file=cmap.nodes[i].file, node=i, suggestion="give each sibling its own order: value"))
            seen.setdefault(o, i)


def _node(cid: str, file: str, raw: Dict[Any, Any], err) -> Capability:
    n = Capability(cid, file)
    for key in raw:
        if key not in FIELDS:
            err(f"unknown field {key!r}", file, cid)
    for key in ("title", "promise"):
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            err(f"{key} must be non-empty text", file, cid)
        else:
            setattr(n, key, " ".join(value.split()))
    if "how" in raw:
        if isinstance(raw["how"], str) and raw["how"].strip():
            n.how = raw["how"].strip()
        else:
            err("how must be non-empty text", file, cid)
    if "parent" in raw:
        if isinstance(raw["parent"], str) and raw["parent"]:
            n.parent = raw["parent"]
        else:
            err("parent must be a capability ID", file, cid)
    if "order" in raw:
        if isinstance(raw["order"], int) and not isinstance(raw["order"], bool):
            n.order = raw["order"]
        else:
            err("order must be an integer", file, cid)
    if "state" in raw:
        if raw["state"] in STATES:
            n.state = raw["state"]
        else:
            err(f"state must be one of {', '.join(STATES)}", file, cid)
    if "reason" in raw:
        if not isinstance(raw["reason"], str) or not raw["reason"].strip():
            err("reason must be non-empty text", file, cid)
        elif len(raw["reason"].strip().splitlines()) > 1:  # \r, \u2028 and the like split a line too
            err("reason must be one line", file, cid)
        elif n.state != "untested":
            err("reason is only for state: untested; say why the node has no tests", file, cid)
        else:
            n.reason = raw["reason"].strip()
    elif n.state == "untested":
        err("state: untested needs a one-line reason: why the code has no tests", file, cid)
    if "tasks" in raw:
        tasks = raw["tasks"]
        if _non_empty_list(tasks, err, file, cid, "tasks") and all(isinstance(t, str) and t.strip() for t in tasks):
            n.tasks = list(tasks)
        elif isinstance(tasks, list) and tasks:
            err("tasks must be a list of planning IDs", file, cid)
    for role in ROLES:
        if role not in raw:
            continue
        items = raw[role]
        if not _non_empty_list(items, err, file, cid, role):
            continue
        seen: set[tuple] = set()  # a test file may appear once per scope: its scenario cases and its local ones
        for i, item in enumerate(items):
            ref = _ref(role, item, f"{role}[{i}]", file, cid, err)
            if ref is None:
                continue
            if (ref.path, ref.scope) in seen:
                err(f"{role} lists {ref.path} twice; merge the entries", file, cid, ref.path)
                continue
            seen.add((ref.path, ref.scope))
            n.refs.append(ref)
    if "uses" in raw:
        uses = raw["uses"]
        if isinstance(uses, dict) and uses and all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in uses.items()):
            n.uses = {k: " ".join(v.split()) for k, v in uses.items()}
        else:
            err("uses must map capability IDs to a sentence each", file, cid)
    if n.state == "untested" and n.role("tests"):
        err("state: untested links tests; remove the state and its reason, or the tests", file, cid)
    if "docs" in raw and _non_empty_list(raw["docs"], err, file, cid, "docs"):
        for i, p in enumerate(raw["docs"]):
            if problem := path_problem(p):
                err(f"docs[{i}]: {problem}", file, cid, p if isinstance(p, str) else None)
            elif p in n.docs:
                err(f"docs lists {p} twice", file, cid, p)
            else:
                n.docs.append(p)
    return n


def _non_empty_list(value: Any, err, file: str, cid: str, key: str) -> bool:
    if not isinstance(value, list):
        err(f"{key} must be a list", file, cid)
        return False
    if not value:
        err(f"{key} is empty; leave the field out", file, cid)
        return False
    return True


def _ref(role: str, item: Any, where: str, file: str, cid: str, err) -> Optional[Ref]:
    if isinstance(item, str):
        if problem := path_problem(item):
            err(f"{where}: {problem}", file, cid, item)
            return None
        return Ref(role, item)
    if not isinstance(item, dict):
        err(f"{where}: write a path, or a map with path and only, scope or layer", file, cid)
        return None
    extra = set(item) - {"path", "only", "scope", "layer"}
    if extra:
        err(f"{where}: unknown keys {sorted(map(str, extra))}", file, cid)
        return None
    path, only = item.get("path"), item.get("only")
    if problem := path_problem(path):
        err(f"{where}: {problem}", file, cid, path if isinstance(path, str) else None)
        return None
    scope = item.get("scope")
    if "scope" in item:
        if role != "tests":
            err(f"{where}: scope is only for tests", file, cid, path)
            return None
        if scope != "subtree":
            err(f"{where}: scope must be subtree", file, cid, path)
            return None
    layer = item.get("layer")
    if "layer" in item:
        if role not in CODE_ROLES:
            err(f"{where}: layer is only for entry and implementation", file, cid, path)
            return None
        if not isinstance(layer, str) or not layer or layer != layer.strip():
            err(f"{where}: layer must name a [layers] entry in srcly.toml", file, cid, path)
            return None
    if "only" not in item:
        if scope or layer:
            return Ref(role, path, None, scope, layer)
        err(f"{where}: a map needs only:, scope: or layer:; write a plain path to claim the whole file", file, cid, path)
        return None
    if not isinstance(only, list) or not only:
        err(f"{where}: only must be a non-empty list of names", file, cid, path)
        return None
    if not all(isinstance(x, str) and x and x == x.strip() for x in only):
        err(f"{where}: each only name must be non-empty text", file, cid, path)
        return None
    if len(set(only)) != len(only):
        err(f"{where}: only lists a name twice", file, cid, path)
        return None
    return Ref(role, path, list(only), scope, layer)


def _cycle_members(nodes: Dict[str, Capability]) -> List[str]:
    """IDs on a parent cycle (each cycle reported once, at its smallest ID)."""
    out: List[str] = []
    done: set[str] = set()
    for start in sorted(nodes):
        trail: List[str] = []
        on_trail: set[str] = set()
        cur: Optional[str] = start
        while cur is not None and cur not in done and cur not in on_trail:
            trail.append(cur)
            on_trail.add(cur)
            cur = nodes[cur].parent if nodes[cur].parent in nodes else None
        if cur is not None and cur in on_trail:
            cycle = trail[trail.index(cur):]
            out.append(min(cycle))
        done.update(trail)
    return out

