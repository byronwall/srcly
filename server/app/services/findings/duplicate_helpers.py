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
- any other name (``plural``, ``isInside``) has the same body in 3 or more files; each such body is
  its own group. Such names are too common to group by name alone.

A same-body group whose copies read a top-level name that each file defines differently
(``readCollapsed`` and its file's ``COLLAPSED_KEY``) does more than one job: the finding says to pass
that name in, not to import one copy. A top-level name counts with everything it reads from its own
file, in turn (a `noise` that calls its file's `random`). An imported name counts as its definition
when a relative import resolves, through re-exports, else as where it comes from. ``import.meta.url``
and ``__filename`` count as the file, ``import.meta.dirname``, ``__dirname`` and a URL made from a
relative path count as its folder, and ``import.meta.env`` is the same everywhere. When the body
assigns a top-level name (a seed), or reads one of its file's functions that does, each file needs
its own state even when the start values match, and the finding says so.

A group whose bodies differ (a drift) carries ``bug`` stakes with ``low`` confidence, so it ranks
above a plain copy: its callers in different files may get different answers for one input, but a
person must check, since some drifts only read differently (on Visual Notes, 8 of 13 gave different
answers).

A function its file assigns again (``let notify = () => {}`` with a setter that installs the host's
callback) is a slot, not a helper: an importer cannot assign an imported name, so it is left out.

Parameters and bodies are compared token by token, and only what runs counts: line breaks, spacing
outside strings, semicolons, comments, trailing commas, types (`: T`, `as T`, `<T>`, `x!`), the
braces of a one-statement body (`=> x` is `{ return x }`), parentheses that change nothing and the
names of parameters and locals (renamed by position within their scope) do not; a parameter's
default does. On srcly,
explorEDA, draftably and Visual Notes (TASK-0136), 53 of 63 name groups were real copies; this rule
keeps all 53 and drops 5 of the 10 name-only groups.
"""

from __future__ import annotations

import difflib
import functools
import hashlib
import posixpath
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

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
DRIFT_WHY = (
    "The copies' bodies differ, but srcly cannot run them to tell whether they give different answers: "
    "check which copy is right."
)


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
    """(name, its definition's tokens) for each name the body reads that its file declares at the top level;
    `import.meta`, `__dirname` and `__filename` read as the file's folder or path."""
    imports: tuple[tuple[str, str, str], ...] = ()
    """(name, module specifier, exported name) for each name the body reads that its file imports."""
    writes: tuple[str, ...] = ()
    """Names declared outside the function that the body assigns (`state = ...`)."""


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


def _imports(root) -> dict[str, tuple[str, str]]:
    """{local name: (module specifier, exported name)}; a default import is `default`, a namespace `*`."""
    out: dict[str, tuple[str, str]] = {}
    for top in root.named_children:
        source = top.child_by_field_name("source") if top.type == "import_statement" else None
        if source is None:
            continue
        spec = _text(source)[1:-1]
        for clause in (c for c in top.named_children if c.type == "import_clause"):
            for part in clause.named_children:
                if part.type == "identifier":
                    out[_text(part)] = (spec, "default")
                elif part.type == "namespace_import":
                    out[_text(part.named_children[-1])] = (spec, "*")
                elif part.type == "named_imports":
                    for sp in (c for c in part.named_children if c.type == "import_specifier"):
                        name, alias = sp.child_by_field_name("name"), sp.child_by_field_name("alias")
                        out[_text(alias or name)] = (spec, _text(name))
    return out


_META = re.compile(r"\bimport \. meta(?: \. (\w+))?")
# `new URL("./x.json", import.meta.url)` names a file by its folder.
_SIBLING = re.compile(r"new URL \( (['\"`]) \S+ \1 , import \. meta \. url \)")
STATE = "<state "


def _here(tokens: str, free: set[str], path: str) -> dict[str, str]:
    """Module-relative values the tokens read: the same text reads another file or folder in another file.
    ``import.meta.env`` is the build's, the same in every file; ``import.meta.dirname`` and a URL made
    from a relative path and ``import.meta.url`` read the folder."""
    folder = posixpath.dirname(path)
    out = {}
    props = set(_META.findall(_SIBLING.sub("import . meta . dirname", tokens))) - {"env"}
    if props:
        out["import.meta"] = f"<{folder}>" if props == {"dirname"} else f"<{path}>"
    if "__dirname" in free:
        out["__dirname"] = f"<{folder}>"
    if "__filename" in free:
        out["__filename"] = f"<{path}>"
    return out


def _mark(path: str, spec: str, name: str) -> str:
    """Where an imported name comes from, for when its definition is not read."""
    if spec.startswith("."):
        return f"<import {_EXT.sub('', posixpath.normpath(posixpath.join(posixpath.dirname(path), spec)))} {name}>"
    return f"<import {spec.removeprefix('node:')} {'*' if name == 'default' else name}>"


@dataclass
class _Module:
    root: Node
    defs: dict[str, str]
    """Each top-level name's tokens (``_short``), followed by what it reads from its file, in turn: another of its
    names, an import (where it comes from), ``import.meta``, and ``<state path>`` when it assigns a
    top-level name (each file keeps its own)."""
    fns: list[tuple[str, Node, _Body]]
    imports: dict[str, tuple[str, str]]
    named: dict[str, tuple[str, str]]
    """Re-exports: {exported name: (module specifier, name there)}."""
    star: list[str]
    """``export * from`` specifiers."""


def _short(text: str) -> str:
    """A definition as it is compared: whole when small, else its hash. Each definition holds the ones it reads,
    in turn, so whole texts grow to many times the size of the file. ``STATE`` stays readable."""
    if len(text) <= 80:
        return text
    return f"{STATE if STATE in text else '<'}{hashlib.blake2b(text.encode(), digest_size=16).hexdigest()}>"


def _module(path: str, source: bytes) -> _Module:
    root = _parser(path).parse(source).root_node
    own: dict[str, tuple[str, set[str], set[str]]] = {}
    fns = []
    for name, node in _top(root):
        if node.type in _FUNCTIONS:
            body = _body(node)
            own[name] = (body.tokens, body.free, body.writes)
            fns.append((name, node, body))
        else:
            free: set[str] = set()
            own[name] = (" ".join(_tokens(node, {}, free)), free, set())
    imports = _imports(root)
    full: dict[str, str] = {}

    def closure(name: str, stack: frozenset[str]) -> str:
        if name in full:
            return full[name]
        if name in stack:
            return f"<again {name}>"
        tokens, free, writes = own[name]
        parts = [tokens, *(f"{n} = {v}" for n, v in sorted(_here(tokens, free, path).items()))]
        if writes & own.keys():
            parts.append(f"{STATE}{path}>")
        inner = stack | {name}
        parts += [f"{d} = {closure(d, inner)}" for d in sorted(free & own.keys() - {name})]
        parts += [f"{d} = {_mark(path, *imports[d])}" for d in sorted(free & imports.keys() - own.keys())]
        full[name] = _short(" | ".join(parts))
        return full[name]

    defs = {name: closure(name, frozenset()) for name in own}
    named: dict[str, tuple[str, str]] = {}
    star: list[str] = []
    for top in (t for t in root.named_children if t.type == "export_statement"):
        source_node = top.child_by_field_name("source")
        spec = _text(source_node)[1:-1] if source_node is not None else None
        clause = next((c for c in top.named_children if c.type == "export_clause"), None)
        if clause is None:
            if spec is not None and not any(c.type == "namespace_export" for c in top.named_children):
                star.append(spec)
            continue
        for sp in (c for c in clause.named_children if c.type == "export_specifier"):
            name, alias = sp.child_by_field_name("name"), sp.child_by_field_name("alias")
            there, out = _text(name), _text(alias or name)
            if spec is not None:
                named[out] = (spec, there)
            elif there in own:
                defs.setdefault(out, defs[there])
            elif there in imports:
                named[out] = imports[there]
    return _Module(root, defs, fns, imports, named, star)


_ASSIGNS = {"assignment_expression": "left", "augmented_assignment_expression": "left", "update_expression": "argument"}


def _assigned(root) -> set[str]:
    """Every name the file assigns after its declaration, alone or in a pattern (`[notify] = hooks`)."""
    out: set[str] = set()
    stack = [root]
    while stack:
        n = stack.pop()
        stack.extend(n.named_children)
        target = n.child_by_field_name(_ASSIGNS[n.type]) if n.type in _ASSIGNS else None
        if n.type == "for_in_statement" and n.child_by_field_name("kind") is None:
            target = n.child_by_field_name("left")
        if target is None or target.type == "member_expression":
            continue
        parts = [target]
        while parts:
            p = parts.pop()
            if p.type in ("identifier", "shorthand_property_identifier_pattern"):
                out.add(_text(p))
            elif p.type != "member_expression":
                parts.extend(p.named_children)
    return out


def _constant(fn) -> bool:
    """``const f = () => ...``: an assignment to that name elsewhere is to another binding."""
    holder = fn.parent.parent if fn.parent is not None and fn.parent.type == "variable_declarator" else None
    return holder is not None and _text(holder.child_by_field_name("kind")) == "const"


def _names_of(path: str, source: bytes) -> set[str]:
    """The names of the file's top-level functions that a helper can have. It costs little more than the parse."""
    root = _parser(path).parse(source).root_node
    return {name for name, node in _top(root) if node.type in _FUNCTIONS and HELPER.match(name)}


def helpers(path: str, source: bytes) -> list[Helper]:
    m = _module(path, source)
    out = []
    assigned = _assigned(m.root) if m.fns else set()
    for name, node, body in m.fns:
        if not HELPER.match(name) or (name in assigned and not _constant(node)):
            continue
        params = _params(node.child_by_field_name("parameters") or node.child_by_field_name("parameter"))
        reads = {n: m.defs[n] for n in body.free if n in m.defs and n != name} | _here(body.tokens, body.free, path)
        out.append(Helper(
            name, path, node.start_point.row + 1, body.tokens, tuple(t for _n, t in params),
            tuple(sorted(reads.items())),
            tuple(sorted((n, *m.imports[n]) for n in body.free if n in m.imports and n not in m.defs)),
            tuple(sorted(n for n in body.writes if n in m.defs)),
        ))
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
# Parentheses around these never change what runs (`(s.trim() as string).x` is `s.trim().x`), unless `?.` is inside.
_PRIMARY = frozenset({
    "identifier", "member_expression", "subscript_expression", "call_expression", "parenthesized_expression",
    "this", "string", "number", "template_string", "true", "false", "null", "undefined", "array",
})
# Where bindings live: a function holds its parameters and `var`s; a block, a loop head, a catch
# or a switch body holds its `let`, `const`, `class` and inner `function` declarations.
_FUNCTION_SCOPES = _FUNCTIONS | {"method_definition", "generator_function", "generator_function_declaration"}
_BLOCK_SCOPES = frozenset({"statement_block", "for_statement", "for_in_statement", "catch_clause", "switch_body", "class_body"})
_WRITES = {"assignment_expression": "left", "augmented_assignment_expression": "left", "update_expression": "argument"}

Chain = tuple  # ((scope node id, is a function), ...), innermost last


def _enter(n, chain: Chain) -> Chain:
    if n.type in _FUNCTION_SCOPES:
        return (*chain, (n.id, True))
    if n.type in _BLOCK_SCOPES:
        return (*chain, (n.id, False))
    return chain


def _patterns(pattern):
    """The binding identifiers of a pattern (`x`, `{ a, b: c }`, `[d, ...e = 1]`), in source order."""
    if pattern is None:
        return
    if pattern.type in ("identifier", "shorthand_property_identifier_pattern"):
        yield pattern
    elif pattern.type == "pair_pattern":
        yield from _patterns(pattern.child_by_field_name("value"))
    elif pattern.type in ("object_assignment_pattern", "assignment_pattern"):
        yield from _patterns(pattern.child_by_field_name("left"))
    elif pattern.type in ("object_pattern", "array_pattern", "rest_pattern"):
        for c in pattern.named_children:
            yield from _patterns(c)


def _scopes(fn) -> dict[tuple[int, str], str]:
    """Each binding in a function, keyed by (the scope that holds it, its name), named by position (`$0`, `$1`).

    A name means the innermost binding whose scope encloses it, so an inner `g` and an outer `g`
    are two names, and renaming one of them alone changes nothing.
    """
    names: dict[tuple[int, str], str] = {}

    def bind(pattern, scope) -> None:
        for p in _patterns(pattern):
            names.setdefault((scope, _text(p)), f"${len(names)}")

    def fn_of(chain: Chain) -> int:
        return next(sid for sid, is_fn in reversed(chain) if is_fn)

    stack: list = [(fn, ())]
    while stack:
        n, outer = stack.pop()
        t = n.type
        if t in _TYPES:
            continue
        chain = _enter(n, outer)
        if t in ("required_parameter", "optional_parameter"):
            bind(n.child_by_field_name("pattern"), fn_of(chain))
        elif t == "arrow_function":
            bind(n.child_by_field_name("parameter"), n.id)
        elif t == "variable_declarator":
            var = n.parent is not None and n.parent.type == "variable_declaration"
            bind(n.child_by_field_name("name"), fn_of(chain) if var else chain[-1][0])
        elif t == "catch_clause":
            bind(n.child_by_field_name("parameter"), n.id)
        elif t == "for_in_statement" and n.child_by_field_name("kind") is not None:
            var = _text(n.child_by_field_name("kind")) == "var"
            bind(n.child_by_field_name("left"), fn_of(chain) if var else n.id)
        elif t in ("function_declaration", "generator_function_declaration", "class_declaration") and n is not fn:
            bind(n.child_by_field_name("name"), outer[-1][0])
        elif t in ("function_expression", "function", "generator_function") and n is not fn:
            bind(n.child_by_field_name("name"), n.id)
        stack.extend((c, chain) for c in reversed(n.named_children))
    return names


def _resolve(name: str, chain: Chain, names: dict[tuple[int, str], str]) -> Optional[str]:
    for sid, _is_fn in reversed(chain):
        hit = names.get((sid, name))
        if hit is not None:
            return hit
    return None


def _uncast(n):
    while n.type in _CASTS:
        n = n.named_children[-1] if n.type == "type_assertion" else n.named_children[0]
    return n


def _tokens(body: Node, names: dict[tuple[int, str], str], free: Optional[set[str]] = None,
            writes: Optional[set[str]] = None, chain: Chain = ()) -> list[str]:
    """A function body's tokens from its syntax tree.

    Only what runs counts. Line breaks, spacing, comments, statement semicolons, trailing commas,
    types (`: T`, `as T`, `<T>`, `!`), the braces of a one-statement body (`=> x` is
    `{ return x }`) and parentheses that change nothing do not; the text of a string, a template
    or a regex counts exactly (`"17 B"` is not `"17B"`), and code in `${...}` is code. Bindings
    are renamed by position in their scope (`$0`, `$1`), so their names do not count either; a
    shorthand property keeps its key. Any other name the body reads goes into ``free``, and into
    ``writes`` when the body assigns it.
    """
    out: list[str] = []
    stack: list = [(body, chain)]
    while stack:
        n, outer = stack.pop()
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
            stack.append((_uncast(n), outer))
            continue
        if t == "parenthesized_expression" and n.named_child_count == 1:
            inner = _uncast(n.named_children[0])
            keep = n.parent is not None and n.parent.type == "new_expression"
            if inner.type in _PRIMARY and "?." not in _text(inner) and not keep:
                stack.append((inner, outer))
                continue
        chain = _enter(n, outer)
        if t in _TEXT or n.child_count == 0 or t in _SHORTHAND:
            text = _text(n)
            if t == "identifier" or t in _SHORTHAND:
                hit = _resolve(text, chain, names)
                if hit is not None:
                    out += [text, ":", hit] if t in _SHORTHAND else [hit]
                    continue
                if free is not None:
                    free.add(text)
                if writes is not None and n.parent is not None and n.parent.type in _WRITES and n.parent.child_by_field_name(_WRITES[n.parent.type]) == n:
                    writes.add(text)
            out.append(text.replace(" ", "␣") if t in _TEXT else text)
            continue
        if t == "arrow_function":
            stack.extend((p, chain) for p in reversed(_arrow(n)))
            continue
        kids: list = list(n.children)
        body_field = _BODIES.get(t)
        if body_field is not None or t == "else_clause":
            inner = n.child_by_field_name(body_field) if body_field else n.named_children[-1] if n.named_children else None
            if inner is not None and inner.type != "statement_block":
                at = kids.index(inner) if inner in kids else -1
                if at >= 0:
                    kids[at : at + 1] = ["{", inner, "}"]
        stack.extend((k, chain) for k in reversed(kids))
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


@dataclass
class _Body:
    tokens: str
    free: set[str]
    writes: set[str]


def _body(fn) -> _Body:
    """A function's parameters and body as tokens (an expression body reads as `{ return e }`; a
    parameter's default and shape count, its name and type do not), and the free names it reads and writes."""
    names = _scopes(fn)
    free: set[str] = set()
    writes: set[str] = set()
    chain = _enter(fn, ())
    params = fn.child_by_field_name("parameters")
    single = fn.child_by_field_name("parameter")
    head = (["(", *_tokens(single, names, free, writes, chain), ")"] if single is not None
            else _tokens(params, names, free, writes, chain) if params is not None else [])
    body = fn.child_by_field_name("body")
    if body is not None and body.type != "statement_block":
        tail = ["{", "return", *_tokens(_unparen(body), names, free, writes, chain), "}"]
    else:
        tail = _tokens(body, names, free, writes, chain) if body is not None else []
    return _Body(" ".join(head + tail), free, writes)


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


_EXT = re.compile(r"[.](m|c)?(t|j)sx?$")
Resolve = Callable[[str, str, str], Optional[str]]


def _source(c: Helper, spec: str, name: str, resolve: Optional[Resolve]) -> str:
    """What an imported name is: its definition's tokens when ``resolve`` finds it, else where it comes from."""
    found = resolve(c.path, spec, name) if resolve is not None else None
    return found if found is not None else _mark(c.path, spec, name)


def _read_values(copies: list[Helper], resolve: Optional[Resolve]) -> dict[str, set[str]]:
    seen: dict[str, set[str]] = defaultdict(set)
    for c in copies:
        for n, d in c.reads:
            seen[n].add(d)
        for n, spec, name in c.imports:
            seen[n].add(_source(c, spec, name, resolve))
    return seen


def _differing_reads(copies: list[Helper], resolve: Optional[Resolve]) -> list[str]:
    """Names the copies read whose definitions differ between files: one body, more than one job.

    A name one file defines and another imports from elsewhere differs too, unless the import
    resolves to the same definition (``resolve``)."""
    return sorted(n for n, ds in _read_values(copies, resolve).items() if len(ds) > 1)


_NUMBER = re.compile(r"^\.?\d[\w.]*$")


def _numbers_apart(kept: list[Helper]) -> Optional[list[str]]:
    """When the copies' bodies differ only in number literals (`value / 60` and `value / 3600000`), the
    numbers each body has where they differ, one string per body; else None."""
    seen: list[list[str]] = []
    for c in kept:
        tokens = c.body.split(" ")
        if tokens not in seen:
            seen.append(tokens)
    if len(seen) < 2 or len({len(t) for t in seen}) > 1:
        return None
    at = [i for i in range(len(seen[0])) if len({t[i] for t in seen}) > 1]
    if not at or not all(_NUMBER.match(t[i]) for t in seen for i in at):
        return None
    return [", ".join(f"`{n}`" for n in dict.fromkeys(t[i] for i in at)) for t in seen]


def _units(kept: list[Helper]) -> str:
    numbers = _numbers_apart(kept)
    if numbers is None:
        return ""
    return (
        f" They differ only in their numbers ({' against '.join(numbers)}): if those are units, the copies do different jobs, "
        "so give them names that say the unit instead of keeping one."
    )


def _names(names: list[str]) -> str:
    quoted = [f"`{n}`" for n in names]
    return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} and {quoted[-1]}"


def _kept(name: str, copies: list[Helper]) -> list[list[Helper]]:
    """The copies each finding for one name is about: none when the name is not a group."""
    if not _strong(name):
        # A role or one-word name is too common to group by: only a body copied into 3+ files counts.
        by_body: dict[str, list[Helper]] = defaultdict(list)
        for c in copies:
            by_body[c.body].append(c)
        return [same for same in by_body.values() if _files(same) >= WEAK_FILES]
    kept = _same_job(copies)
    files = _files(kept)
    # Two copies: a shared name, unless their bodies are alike. A name in only 2 files needs more alike
    # bodies than a pair left over from 3 or more files.
    need = ALIKE if _files(copies) == 2 else SIMILAR
    if files < 2 or (files == 2 and _similarity(kept[0], kept[-1]) < need):
        return []
    return [kept]


@dataclass(frozen=True)
class Group:
    at: Helper
    """The copy the finding sits on: the one that differs, else the first."""
    text: str
    drift: bool
    """Whether the copies' bodies differ, so callers in different files may get different answers."""
    copies: tuple[Helper, ...] = ()
    """Every copy the finding is about, ``at`` included (not the ones it leaves out)."""


def _same_body(name: str, kept: list[Helper], where: str, resolve: Optional[Resolve]) -> str:
    at = kept[0]
    others = ", ".join(_where(c) for c in kept if c is not at)
    text = f"`{name}` is declared in {len(kept)} files{where} with the same body: {_where(at)}, {others}."
    values = _read_values(kept, resolve)
    reads = sorted(n for n, ds in values.items() if len(ds) > 1)
    # A top-level name the body assigns is each file's own, even with one initial value; so is a
    # read that assigns one in its own file (a `random` with its own seed).
    state = sorted({n for c in kept for n in c.writes} | {n for n in reads if any(STATE in d for d in values[n])})
    if state:
        # A value parameter would drop the update: each file needs its own state.
        return text + (
            f" Same body, but each file keeps its own state in {_names(state)}: "
            f"keep one that makes the state and the function together, and have each file make its own."
        )
    if not reads:
        return text + " Keep one and import it."
    it, them = ("it", "a parameter") if len(reads) == 1 else ("them", "parameters")
    differ = "differs" if len(reads) == 1 else "differ"
    return text + f" Same body, but {_names(reads)} {differ} per file: keep one that takes {it} as {them}, and pass {it} in."


def groups(found: list[Helper], package_of, resolve: Optional[Resolve] = None) -> list[Group]:
    """One finding per group. ``resolve(path, specifier, name)`` gives an imported name's definition tokens, or None."""
    by_key: dict[tuple[str, str], list[Helper]] = defaultdict(list)
    for h in found:
        by_key[(package_of(h.path), h.name)].append(h)
    out = []
    for (pkg, name), copies in sorted(by_key.items()):
        if _files(copies) < 2:
            continue
        for kept in _kept(name, copies):
            # A role or one-word name's other copies are namesakes, not worth listing.
            left = sorted(set(copies) - set(kept), key=lambda c: (c.path, c.line)) if _strong(name) else []
            where = f" of {pkg}" if pkg else ""
            classes = Counter(c.body for c in kept).most_common()
            top, top_n = classes[0]
            if len(classes) == 1:
                at = kept[0]
                text = _same_body(name, kept, where, resolve)
            elif top_n >= 2:
                odd = [c for c in kept if c.body != top]
                at = odd[0]
                same = ", ".join(_where(c) for c in kept if c.body == top)
                rest = "".join(f", {_where(c)}" for c in odd[1:])
                # By name, not "this copy": the finding also shows on each copy it names.
                differ = f"{_where(at)} and {rest[2:]} differ" if rest else f"{_where(at)} differs"
                text = (
                    f"`{name}` is declared in {len(kept)} files{where}. {top_n} have the same body ({same}); "
                    f"{differ}. Check which is right, then keep one and import it."
                ) + _units(kept)
                reads = sorted({n for body, k in classes if k >= 2 for n in _differing_reads([c for c in kept if c.body == body], resolve)})
                if reads:
                    differ = "differs" if len(reads) == 1 else "differ"
                    text += f" Copies with the same body read {_names(reads)}, which {differ} per file, so they may not agree either."
            else:
                at = kept[0]
                others = ", ".join(_where(c) for c in kept if c is not at)
                text = (
                    f"`{name}` is declared in {len(kept)} files{where} and no two bodies match: {_where(at)}, {others}. "
                    f"Compare them: callers in different files may get different answers for one input."
                ) + _units(kept)
            if left:
                text += f" Left out, as unlike some copies in both parameter types and body: {', '.join(_where(c) for c in left)}."
            out.append(Group(at, text, len(classes) > 1, tuple(kept)))
    return out


def check_files(root: Path, files: list[str], tool_id: str, deadline: float) -> tuple[list[Finding], list[str]]:
    sources: list[tuple[str, bytes, set[str]]] = []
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
        sources.append((rel, source, _names_of(rel, source)))

    # (package, function name) → files. Counted after the reads, so that all folders get their package at one moment.
    declared = Counter((package_of(rel), name) for rel, _source, names in sources for name in names)
    # Most names are in one file, and no group holds them: only a file with a shared name is read in full.
    found: list[Helper] = []
    for rel, source, names in sources:
        if time.monotonic() > deadline:
            raise ToolTimeout("while comparing functions")
        if any(declared[package_of(rel), name] >= (2 if _strong(name) else WEAK_FILES) for name in names):
            found.extend(helpers(rel, source))

    mods: dict[str, Optional[_Module]] = {}

    def resolve(importer: str, spec: str, name: str, depth: int = 0) -> Optional[str]:
        """The tokens of what a relative import names, read from the file it points to, through re-exports."""
        if not spec.startswith(".") or depth > 5:
            return None
        base = _EXT.sub("", posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec)))
        for rel in (base + e for e in (*EXTENSIONS, *(f"/index{x}" for x in EXTENSIONS))):
            if rel not in mods:
                full = (root / rel).resolve()
                try:
                    ok = full.is_relative_to(root) and full.is_file() and full.stat().st_size <= MAX_ANALYZED_FILE_BYTES
                    mods[rel] = _module(rel, full.read_bytes()) if ok else None
                except OSError:
                    mods[rel] = None
            m = mods[rel]
            if m is None:
                continue
            if name in m.defs:
                return m.defs[name]
            if name in m.named:
                return resolve(rel, *m.named[name], depth + 1)
            return next((hit for s in m.star if (hit := resolve(rel, s, name, depth + 1)) is not None), None)
        return None

    # A drift (copies that differ) can give callers different answers: it ranks with bugs, a plain copy
    # with style. Its confidence is low: on Visual Notes 8 of 13 drifts gave different answers, the rest
    # only read differently, and srcly cannot run them to tell which.
    findings = [
        Finding(
            str(root / g.at.path), g.at.line, g.at.line, 1, RULE, g.text, "warning", tool_id,
            sites=[{"path": str(root / c.path), "line": c.line} for c in g.copies if c is not g.at],
            **({"stakes": "bug", "confidence": "low", "why": DRIFT_WHY} if g.drift else {}),
        )
        for g in groups(found, package_of, resolve)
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
        return self.keep(findings), [c for c in checked if self.inside(c)]
