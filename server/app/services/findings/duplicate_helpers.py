"""srcly's ``duplicate-helper`` rule: one helper function copied into 2 or more files of a package.

A small helper (``sameLocation``, ``formatBytes``) gets copied instead of imported. The copies drift:
one handles a case the others miss, and callers in different files get different answers for the
same input. semguard's ``structure/duplicate-helpers`` rule finds them by name; srcly also compares the
bodies, so a finding says whether the copies match or which ones differ.

A group is the same top-level free function (``function f``, ``const f = () =>``) declared in 2 or
more non-test TypeScript files of one package (the nearest ``package.json``), when one of these holds:

- its name has 2 or more words (``formatBytes``, ``sha256Hex``), does not start with a word that names
  a role rather than a job (``get``, ``set``, ``is``, ``handle``, ``on``, ``to``, ...), and 2 or more
  of the copies do one job. A copy whose declared parameter types differ from the others and whose
  body is unlike theirs is a different function with the same name, and is left out
  (``kindOf(driver: Driver)`` vs ``kindOf(account: Account)``). Two types differ when their names
  share no word: one type has many spellings (``SourceLocation``, ``FieldTransferElement["location"]``),
  and a drifted copy is the one worth finding. When only 2 copies are left, their bodies must be
  alike: 60% when the name is in 3 or more files, 85% when it is in only 2 (most 2-file names are
  namesakes);
- any other name (``plural``, ``isInside``) has the same body in 3 or more files. Such names are too
  common to group by name alone.

A same-body group whose copies read a top-level name that each file defines differently
(``readCollapsed`` and its file's ``COLLAPSED_KEY``) does more than one job: the finding says to pass
that name in, not to import one copy.

Bodies are compared token by token, and only what runs counts: line breaks, spacing outside
strings, semicolons, comments, trailing commas, types (`: T`, `as T`, `<T>`, `x!`), the braces of
a one-statement body (`=> x` is `{ return x }`) and the names of parameters and locals do not. On srcly,
explorEDA, draftably and Visual Notes (TASK-0136), 53 of 63 name groups were real copies; this rule
keeps all 53 and drops 5 of the 10 name-only groups.
"""

from __future__ import annotations

import difflib
import functools
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from tree_sitter import Node

from app.config import MAX_ANALYZED_FILE_BYTES
from app.services.deps.common import is_test_path
from app.services.findings.model import Finding
from app.services.findings.tools import RepoTool, Tool, ToolFailed, ToolTimeout, timeout_for

RULE = "duplicate-helper"
EXTENSIONS = (".ts", ".tsx", ".mts", ".cts")
NAME = re.compile(r"^_?[a-z][a-z0-9]*([A-Z][a-z0-9]*|_[a-z0-9]+)+$")
# Any free function a helper can be: a one-word or role-word name is a group only when 3 or more files have its body.
HELPER = re.compile(r"^_?[a-z][A-Za-z0-9_]*$")
ROLE = re.compile(r"^_?(test|setup|teardown|main|init|handle|on|get|set|is|has|to|from|new|make|run)([A-Z_]|$)")
# Example, fixture and story files hold copies on purpose, and so does a repo's top-level docs/ (research snapshots).
SAMPLES = re.compile(r"(^|/)(examples?|fixtures?|__fixtures__|e2e|specs?)/|[.]stories[.]|^docs/")
_PACKAGE_FILES = ("package.json",)
_TS_PARAMS = frozenset({"required_parameter", "optional_parameter"})
# A body at least this similar (difflib ratio) to another copy's is the same job, whatever its types say.
SIMILAR = 0.6
# A name in exactly 2 files is a group only when the bodies are at least this alike: by name alone, most
# such pairs are namesakes (21 of 35 two-file names in Visual Notes are under 0.5).
ALIKE = 0.85
# A role or one-word name (`plural`, `isInside`) is a group only when this many files have one body.
WEAK_FILES = 3


@dataclass(frozen=True)
class Helper:
    name: str
    path: str
    line: int
    body: str
    """The body's tokens, comments removed, parameters named by position (`$0`)."""
    params: tuple[Optional[str], ...]
    """Each parameter's declared type, or None when it has none."""
    reads: tuple[tuple[str, str], ...] = ()
    """(name, its definition's tokens) for each name the body reads that its file declares at the top level."""


def _parser(path: str):
    from tree_sitter import Parser

    from app.services.typescript.typescript_analysis import TSX_LANGUAGE, TYPESCRIPT_LANGUAGE

    return Parser(TSX_LANGUAGE if path.endswith(".tsx") else TYPESCRIPT_LANGUAGE)


def _text(node) -> str:
    return node.text.decode("utf-8", "replace") if node is not None else ""


def _squash(text: str) -> str:
    return " ".join(text.split())


def _params(params) -> list[tuple[str, Optional[str]]]:
    """(name, declared type or None) per parameter; the name is empty for a destructured one."""
    if params is None:
        return []
    if params.type == "identifier":  # `x => x + 1`
        return [(_text(params), None)]
    out: list[tuple[str, Optional[str]]] = []
    for p in params.named_children:
        if p.type in _TS_PARAMS:
            name = p.child_by_field_name("pattern")
            t = p.child_by_field_name("type")
            out.append((_text(name) if name is not None and name.type == "identifier" else "", _squash(_text(t)).removeprefix(":").strip() if t is not None else None))
    return out


_FUNCTIONS = frozenset({"function_declaration", "arrow_function", "function_expression", "function"})


def _top(root):
    """(name, node) for each top-level declaration: the function, or a variable's value."""
    for top in root.named_children:
        node = top
        if node.type == "export_statement":
            node = node.child_by_field_name("declaration") or node
        if node.type == "function_declaration":
            yield _text(node.child_by_field_name("name")), node
        elif node.type in ("lexical_declaration", "variable_declaration"):
            for d in node.named_children:
                value = d.child_by_field_name("value") if d.type == "variable_declarator" else None
                name = d.child_by_field_name("name") if d.type == "variable_declarator" else None
                if value is not None and name is not None and name.type == "identifier":
                    yield _text(name), value


def helpers(path: str, source: bytes) -> list[Helper]:
    root = _parser(path).parse(source).root_node
    defs: dict[str, str] = {}
    fns = []
    for name, node in _top(root):
        if node.type in _FUNCTIONS:
            body, free = _body(node)
            defs[name] = body
            fns.append((name, node, body, free))
        else:
            defs[name] = " ".join(_tokens(node, {}))
    out = []
    for name, node, body, free in fns:
        if not HELPER.match(name):
            continue
        params = _params(node.child_by_field_name("parameters") or node.child_by_field_name("parameter"))
        reads = tuple(sorted((n, defs[n]) for n in free if n in defs and n != name))
        out.append(Helper(name, path, node.start_point.row + 1, body, tuple(t for _n, t in params), reads))
    return out


def _strong(name: str) -> bool:
    """A name that says what the helper does (`formatBytes`), not only a role (`isInside`) or one word (`plural`)."""
    return bool(NAME.match(name)) and not ROLE.match(name)


_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_FILLER = frozenset({"null", "undefined", "readonly", "void"})


def _words(type_text: str) -> set[str]:
    """`FieldTransferElement["location"]` → {field, transfer, element, location}."""
    return {w.lower() for w in _WORD.findall(type_text)} - _FILLER


def _same_type(x: Optional[str], y: Optional[str]) -> bool:
    """Whether two declared parameter types can name one thing: unknown, or sharing a word."""
    return x is None or y is None or x == y or bool(_words(x) & _words(y))


_TEXT = {"string_fragment", "escape_sequence", "regex", "jsx_text"}  # literal text: kept exactly, as one token
# Types: erased at runtime, so they do not count.
_TYPES = frozenset({
    "type_annotation", "type_arguments", "type_parameters", "type_predicate_annotation",
    "asserts_annotation", "type_alias_declaration", "interface_declaration",
})
# `x as T`, `x satisfies T`, `<T>x`, `x!`: only the expression counts.
_CASTS = frozenset({"as_expression", "satisfies_expression", "type_assertion", "non_null_expression"})
_CLOSE = frozenset({"}", "]", ")"})
# Statement bodies that may go without braces: `if (x) return y` is `if (x) { return y }`.
_BODIES = {"if_statement": "consequence", "for_statement": "body", "for_in_statement": "body", "while_statement": "body", "do_statement": "body"}
_SHORTHAND = frozenset({"shorthand_property_identifier", "shorthand_property_identifier_pattern"})


def _bind(pattern, names: dict[str, str]) -> None:
    """Name each binding in a pattern (`x`, `{ a, b: c }`, `[d, ...e]`) by position, the first time it is seen."""
    if pattern is None:
        return
    if pattern.type in ("identifier", "shorthand_property_identifier_pattern"):
        names.setdefault(_text(pattern), f"${len(names)}")
    elif pattern.type == "pair_pattern":
        _bind(pattern.child_by_field_name("value"), names)
    elif pattern.type in ("object_assignment_pattern", "assignment_pattern"):
        _bind(pattern.child_by_field_name("left"), names)
    elif pattern.type in ("object_pattern", "array_pattern", "rest_pattern"):
        for c in pattern.named_children:
            _bind(c, names)


def _locals(node, names: dict[str, str]) -> dict[str, str]:
    """Every name a function declares, in source order: its parameters, then the variables, inner
    parameters, catch bindings and inner functions of its body."""
    stack = [node]
    while stack:
        n = stack.pop()
        t = n.type
        if t in ("required_parameter", "optional_parameter"):
            _bind(n.child_by_field_name("pattern"), names)
        elif t == "variable_declarator":
            _bind(n.child_by_field_name("name"), names)
        elif t == "arrow_function":
            _bind(n.child_by_field_name("parameter"), names)
        elif t == "catch_clause":
            _bind(n.child_by_field_name("parameter"), names)
        elif t == "for_in_statement" and n.child_by_field_name("kind") is not None:
            _bind(n.child_by_field_name("left"), names)
        elif t in ("function_declaration", "class_declaration") and n is not node:
            _bind(n.child_by_field_name("name"), names)
        if t not in _TYPES:
            stack.extend(reversed(n.named_children))
    return names


def _tokens(body: Node, names: dict[str, str], free: Optional[set[str]] = None) -> list[str]:
    """A function body's tokens from its syntax tree.

    Only what runs counts. Line breaks, spacing, comments, statement semicolons, trailing commas,
    types (`: T`, `as T`, `<T>`, `!`) and the braces of a one-statement body (`=> x` is
    `{ return x }`) do not; the text of a string, a template or a regex counts exactly (`"17 B"` is
    not `"17B"`), and code in `${...}` is code. Parameters and locals are renamed by position
    (`$0`, `$1`), so their names do not count either; a shorthand property keeps its key. Any other
    name the body reads goes into ``free``.
    """
    out: list[str] = []
    stack: list = [body]
    while stack:
        n = stack.pop()
        if isinstance(n, str):
            out.append(n)
            continue
        t = n.type
        if t == "comment" or t == ";" or t in _TYPES:
            continue
        if t == ",":
            after = n.next_sibling
            while after is not None and after.type == "comment":
                after = after.next_sibling
            if after is not None and after.type in _CLOSE:
                continue
        if t == "?" and n.parent is not None and n.parent.type == "optional_parameter":
            continue
        if t in _CASTS:
            stack.append(n.named_children[-1] if t == "type_assertion" else n.named_children[0])
            continue
        if t in _SHORTHAND and _text(n) in names:
            out += [_text(n), ":", names[_text(n)]]
            continue
        if t in _TEXT or n.child_count == 0:
            text = _text(n)
            if t == "identifier" or t == "shorthand_property_identifier":
                if text in names:
                    text = names[text]
                elif free is not None:
                    free.add(text)
            out.append(text.replace(" ", "\u2423") if t in _TEXT else text)
            continue
        if t == "arrow_function":
            stack.extend(reversed(_arrow(n)))
            continue
        kids: list = list(n.children)
        body_field = _BODIES.get(t)
        if body_field is not None or t == "else_clause":
            inner = n.child_by_field_name(body_field) if body_field else n.named_children[-1] if n.named_children else None
            if inner is not None and inner.type != "statement_block":
                at = kids.index(inner) if inner in kids else -1
                if at >= 0:
                    kids[at : at + 1] = ["{", inner, "}"]
        stack.extend(reversed(kids))
    return out


def _arrow(n) -> list:
    """An arrow's parts with `x =>` as `(x) =>` and `=> e` as `=> { return e }`."""
    parts: list = []
    for c in n.children:
        if c == n.child_by_field_name("parameter"):
            parts += ["(", c, ")"]
        elif c == n.child_by_field_name("body") and c.type != "statement_block":
            parts += ["{", "return", _unparen(c), "}"]
        else:
            parts.append(c)
    return parts


def _unparen(n):
    while n.type == "parenthesized_expression" and n.named_child_count == 1:
        n = n.named_children[0]
    return n


def _body(fn) -> tuple[str, set[str]]:
    """A function's body as tokens (an expression body reads as `{ return e }`), and the free names it reads."""
    names = _locals(fn, {})
    free: set[str] = set()
    body = fn.child_by_field_name("body")
    if body is not None and body.type != "statement_block":
        return " ".join(["{", "return", *_tokens(_unparen(body), names, free), "}"]), free
    return " ".join(_tokens(body, names, free)), free


@functools.lru_cache(maxsize=65536)
def _ratio(x: str, y: str) -> float:
    if x == y:
        return 1.0
    return difflib.SequenceMatcher(None, x.split(" "), y.split(" "), autojunk=False).ratio()


def _similarity(a: Helper, b: Helper) -> float:
    """difflib's ratio of the two bodies' tokens, once per pair: a big group compares each pair many times."""
    return _ratio(*sorted((a.body, b.body)))


def _typed_alike(a: Helper, b: Helper) -> bool:
    return all(_same_type(x, y) for x, y in zip(a.params, b.params))


def _compatible(a: Helper, b: Helper) -> bool:
    return _typed_alike(a, b) or _similarity(a, b) >= SIMILAR


def _same_job(copies: list[Helper]) -> list[Helper]:
    """The largest set of copies that can do one job; of two that large, the one whose types, then bodies, agree most."""
    best: tuple[int, int, float, list[Helper]] = (0, 0, 0.0, [])
    for seed in sorted(copies, key=lambda c: (c.path, c.line)):
        kept = [seed]
        for c in sorted(copies, key=lambda c: -_similarity(seed, c)):
            if c is not seed and all(_compatible(c, k) for k in kept):
                kept.append(c)
        typed = sum(_typed_alike(a, b) for i, a in enumerate(kept) for b in kept[i + 1 :])
        score = (len(kept), typed, sum(_similarity(seed, k) for k in kept) / len(kept), kept)
        if score[:3] > best[:3]:
            best = score
    # A copy with the same body as a kept copy is a copy, whatever the others look like.
    bodies = {c.body for c in best[3]}
    return sorted(best[3] + [c for c in copies if c not in best[3] and c.body in bodies], key=lambda c: (c.path, c.line))


def _where(c: Helper) -> str:
    return f"{c.path}:{c.line}"


def _files(copies: list[Helper]) -> int:
    return len({c.path for c in copies})


def _differing_reads(copies: list[Helper]) -> list[str]:
    """Names the copies read whose file-local definitions differ: one body, more than one job."""
    defs: dict[str, set[str]] = defaultdict(set)
    for c in copies:
        for n, d in c.reads:
            defs[n].add(d)
    return sorted(n for n, ds in defs.items() if len(ds) > 1)


def _names(names: list[str]) -> str:
    quoted = [f"`{n}`" for n in names]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


def _kept(name: str, copies: list[Helper]) -> list[Helper]:
    """The copies a finding is about, or none when the name is not a group."""
    if not _strong(name):
        # A role or one-word name is too common to group by: only a body copied into 3+ files counts.
        top = Counter(c.body for c in copies).most_common(1)[0][0]
        same = [c for c in copies if c.body == top]
        return same if _files(same) >= WEAK_FILES else []
    kept = _same_job(copies)
    files = _files(kept)
    # Two copies: a shared name, unless their bodies are alike. A name in only 2 files needs more alike
    # bodies than a pair left over from 3 or more files.
    need = ALIKE if _files(copies) == 2 else SIMILAR
    if files < 2 or (files == 2 and _similarity(kept[0], kept[-1]) < need):
        return []
    return kept


def groups(found: list[Helper], package_of) -> list[tuple[Helper, str]]:
    """(the copy to place the finding on, its message) for each group."""
    by_key: dict[tuple[str, str], list[Helper]] = defaultdict(list)
    for h in found:
        by_key[(package_of(h.path), h.name)].append(h)
    out = []
    for (pkg, name), copies in sorted(by_key.items()):
        if _files(copies) < 2:
            continue
        kept = _kept(name, copies)
        if not kept:
            continue
        # A role or one-word name's other copies are namesakes, not worth listing.
        left = sorted(set(copies) - set(kept), key=lambda c: (c.path, c.line)) if _strong(name) else []
        where = f" of {pkg}" if pkg else ""
        classes = Counter(c.body for c in kept).most_common()
        top, top_n = classes[0]
        if len(classes) == 1:
            at = kept[0]
            others = ", ".join(_where(c) for c in kept if c is not at)
            text = f"`{name}` is declared in {len(kept)} files{where} with the same body: here and {others}."
            reads = _differing_reads(kept)
            if reads:
                it, them = ("it", "a parameter") if len(reads) == 1 else ("them", "parameters")
                differ = "differs" if len(reads) == 1 else "differ"
                text += f" Same body, but {_names(reads)} {differ} per file: keep one that takes {it} as {them}, and pass {it} in."
            else:
                text += " Keep one and import it."
        elif top_n >= 2:
            odd = [c for c in kept if c.body != top]
            at = odd[0]
            same = ", ".join(_where(c) for c in kept if c.body == top)
            rest = "".join(f", {_where(c)}" for c in odd[1:])
            differ = f"this copy and {rest[2:]} differ" if rest else "this copy differs"
            text = (
                f"`{name}` is declared in {len(kept)} files{where}. {top_n} have the same body ({same}); "
                f"{differ}. Check which is right, then keep one and import it."
            )
            reads = sorted({n for body, k in classes if k >= 2 for n in _differing_reads([c for c in kept if c.body == body])})
            if reads:
                differ = "differs" if len(reads) == 1 else "differ"
                text += f" Copies with the same body read {_names(reads)}, which {differ} per file, so they may not agree either."
        else:
            at = kept[0]
            others = ", ".join(_where(c) for c in kept if c is not at)
            text = (
                f"`{name}` is declared in {len(kept)} files{where} and no two bodies match: here and {others}. "
                f"Compare them: callers in different files may get different answers for one input."
            )
        if left:
            text += f" Left out, as unlike some copies in both parameter types and body: {', '.join(_where(c) for c in left)}."
        out.append((at, text))
    return out


def check_files(root: Path, files: list[str], tool_id: str, deadline: float) -> tuple[list[Finding], list[str]]:
    found: list[Helper] = []
    checked: list[str] = []
    unread: list[str] = []
    packages: dict[str, str] = {}

    def package_of(rel: str) -> str:
        folder = str(Path(rel).parent)
        if folder not in packages:
            d = root / folder
            hit = next((p for p in (d, *d.parents) if any((p / f).is_file() for f in _PACKAGE_FILES)), root)
            packages[folder] = hit.relative_to(root).as_posix() if hit.is_relative_to(root) and hit != root else ""
        return packages[folder]

    for path in files:
        if time.monotonic() > deadline:
            raise ToolTimeout("while reading files")
        full = (root / path).resolve()
        if not full.is_relative_to(root):
            continue
        rel = full.relative_to(root).as_posix()
        if rel.endswith(".d.ts") or is_test_path(rel) or SAMPLES.search(rel):
            continue
        try:
            if full.stat().st_size > MAX_ANALYZED_FILE_BYTES:
                continue
            source = full.read_bytes()
        except OSError as exc:
            unread.append(f"{rel} ({exc.strerror or type(exc).__name__})")
            continue
        checked.append(str(full))
        found.extend(helpers(rel, source))
    findings = [
        Finding(str(root / at.path), at.line, at.line, 1, RULE, text, "warning", tool_id)
        for at, text in groups(found, package_of)
    ]
    if unread:
        more = f" and {len(unread) - 3} more" if len(unread) > 3 else ""
        raise ToolFailed(f"could not read {', '.join(unread[:3])}{more}", findings)
    return findings, checked


class DuplicateHelperTool(RepoTool):
    rules = (RULE,)

    def __init__(self, root: Path, files: Optional[list[str]] = None) -> None:
        super().__init__(
            id="srcly-dup-helpers",
            tool="srcly-dup-helpers",
            label="srcly duplicate helpers",
            source="srcly defaults",
            root=root,
            extensions=EXTENSIONS,
            timeout=timeout_for("srcly-dup-helpers"),
        )
        self._files = files

    def signature(self) -> str:
        # Given files are the whole input: the repo's other files do not count.
        return Tool.signature(self) if self._files is not None else super().signature()

    def check(self):
        deadline = time.monotonic() + self.timeout
        root = self.root.resolve()
        if self._files is not None:
            return check_files(root, self._files, self.id, deadline)
        from app.services.analysis import discover_files

        # A copy outside the scanned folder still counts: a folder scan lists what the repo scan lists.
        files = [f for f in discover_files(self.repo).files if f.endswith(EXTENSIONS)]
        findings, checked = check_files(self.repo, files, self.id, deadline)
        return [f for f in findings if self.inside(f.path)], [c for c in checked if self.inside(c)]
