"""
The edits of a change, for ``srcly mutate --undo``: what each one changes at run time, and which ones depend on each other.

An edit is one ``git diff -U0`` hunk of a code file. Undoing it writes its old text into the file as it is now.

- ``read`` walks a file's syntax tree once: its run-time tokens (no comment, docstring, type, log call or sentence for a
  person; no comma, parenthesis or line break that only formats), and each name with where it is declared or used.
- An edit is *inert* when the file with only that edit undone has the same run-time tokens: no test could notice it.
- An edit *needs* others undone with it (``Change.unit``): when it adds a name, every edit that uses the name; when its
  old text uses a name the change removed, the edit that removed it. The rule follows names, so it can link too much
  (a larger group, still a true statement) or too little (the run fails on a missing name, and ``undo.py`` adds to it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from app.services.mutate import caller
from app.services.mutate import mutants as gen

CONTEXT = 3  # lines around an edit that place it again for --replay
PATTERNS = frozenset({
    "pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern", "dictionary_splat_pattern", "typed_parameter",
    "object_pattern", "array_pattern", "rest_pattern", "pair_pattern", "object_assignment_pattern", "assignment_pattern",
    "dotted_name",
})
# (parent type, field) of a name that the parent declares, once patterns are climbed.
DECLARES = {
    ("assignment", "left"), ("for_statement", "left"), ("for_in_clause", "left"), ("named_expression", "name"),
    ("default_parameter", "name"), ("typed_default_parameter", "name"), ("variable_declarator", "name"),
    ("required_parameter", "pattern"), ("optional_parameter", "pattern"), ("public_field_definition", "name"),
    ("enum_declaration", "name"), ("for_in_statement", "left"), ("arrow_function", "parameter"),
}
WHOLE = frozenset({"parameters", "lambda_parameters", "as_pattern_target", "formal_parameters"})  # every child is declared
TS_TYPES = (gen.TYPE_NODES - {"satisfies_expression", "type_identifier"}) | {
    "implements_clause", "accessibility_modifier", "override_modifier", "ambient_declaration", "function_signature",
    "abstract_method_signature", "optional_type", "array_type", "function_type", "object_type",
}
MOVED = 20  # the least characters of code that count as moved, not as two equal short lines
FORMAT = frozenset({",", ";", ":", "(", ")", "?", "->"})  # punctuation whose meaning the tree's node types already carry
SAME = {"optional_parameter": "required_parameter", "typed_default_parameter": "default_parameter"}  # one but for its type
UNWRAP = frozenset({"as_expression", "satisfies_expression", "non_null_expression"})
USES = frozenset({"use", "member", "kwarg", "source"})  # every ``Name.how`` that does not bind the name
INERT = "comments, types, formatting, styles, a version number, log or message text"
VERSION = re.compile(r"(?:^|_|[a-z])(?:VERSION|SCHEMA|REVISION|FORMAT|Version|Revision)$")
VERSION_TEXT = re.compile(r"""["']?v?\d+(?:[.-]\w+)*["']?""")  # 7, "v2", "1.4.0", and not "%Y-%m-%d" or SQL
LOOKS = frozenset({"class", "className", "classList"})  # a JSX attribute that only styles


@dataclass(frozen=True)
class Name:
    text: str
    line: int
    scope: tuple[str, ...]  # "f:name" for each function around it, "c:name" for each class
    # use, member (``a.x``, a key, a JSX attribute), kwarg, source (what an import or re-export takes), declare, import or
    # attr (``self.x = ...``)
    how: str

    @property
    def binds(self) -> bool:
        """
        It declares a module's or a function's own name, which code cannot load or run without. A class's member is left to
        the run: a missing one often changes only a value, and one the code needs fails by name (``undo.verdict``).
        """
        return self.how in ("declare", "import") and not (self.scope and self.scope[-1].startswith("c:"))


class Params(NamedTuple):
    """What a call can pass: a Python function's parameters, or a class's (its ``__init__``'s, else its typed fields)."""
    lines: tuple[int, int]
    text: str
    names: frozenset[str]
    required: frozenset[str]


@dataclass
class Facts:
    tokens: list[str] = field(default_factory=list)
    names: list[Name] = field(default_factory=list)
    params: dict[tuple, Params] = field(default_factory=dict)  # (scope, name) of a Python function or class
    calls: list[tuple[str, str, int, int]] = field(default_factory=list)  # Python: the callee's last name, arguments, lines

    def declared(self) -> set[tuple]:
        return {(n.scope, n.text) for n in self.names if n.how in ("declare", "import", "attr")}


def _field(parent, node) -> str | None:
    for i, c in enumerate(parent.children):
        if gen._same(c, node):
            return parent.field_name_for_child(i)
    return None


def _how(n) -> str:
    """How an identifier's place in the tree uses its name."""
    p = n.parent
    if p is None:
        return "use"
    if p.type == "attribute" and _field(p, n) == "attribute":
        return "attr" if p.parent is not None and p.parent.type == "assignment" and _field(p.parent, p) == "left" else "member"
    if p.type == "member_expression" and _field(p, n) == "property":
        return "attr" if p.parent is not None and p.parent.type == "assignment_expression" and _field(p.parent, p) == "left" else "member"
    if p.type == "jsx_attribute" or p.type == "pair" and n.type == "property_identifier":
        return "member"
    if p.type == "keyword_argument":
        return "kwarg" if _field(p, n) == "name" else "use"
    if (p.type in gen.FN or p.type in gen.CONTAINERS) and _field(p, n) == "name":
        return "declare"
    c = n
    while p is not None and p.type in PATTERNS:
        if p.type in ("object_assignment_pattern", "assignment_pattern") and _field(p, c) == "right":
            return "use"
        if p.type == "pair_pattern" and _field(p, c) == "key":
            return "use"
        c, p = p, p.parent
    if p is None:
        return "use"
    if p.type in ("import_statement", "import_from_statement"):
        return "import" if _field(p, c) == "name" else "source"
    if p.type in ("aliased_import", "import_specifier"):
        alias = p.child_by_field_name("alias")
        return "import" if alias is None or gen._same(alias, c) else "source"
    if p.type == "export_specifier" and p.parent.parent.child_by_field_name("source") is not None:
        return "source"
    if p.type in ("import_clause", "namespace_import"):
        return "import"
    return "declare" if p.type in WHOLE or (p.type, _field(p, c)) in DECLARES else "use"


def _erased(n, py: bool) -> bool:
    """A node that has no effect when the code runs: a type, or a log or telemetry call on its own."""
    t = n.type
    if t == "expression_statement" and n.named_child_count == 1:
        e = n.named_children[0]
        e = e.named_children[0] if e.type in ("await", "await_expression") and e.named_children else e
        if e.type not in ("call", "call_expression"):
            return False
        receiver, name = gen._callee_parts(e)
        # A command's own output counts, where a mutant of it would be noise: what it prints can be the change.
        printed = name == "print" or name == "log" and receiver == "console" or receiver.endswith("stdout")
        return not printed and gen._is_quiet_call(e)
    if not py:
        if t in ("import_statement", "export_statement", "import_specifier", "export_specifier"):
            inner = n.child_by_field_name("declaration")
            return any(c.type == "type" for c in n.children) or (inner is not None and inner.type in TS_TYPES)
        if t in ("accessibility_modifier", "readonly") and n.parent.type in ("required_parameter", "optional_parameter"):
            return False  # ``constructor(private x)`` sets this.x
        return t in TS_TYPES or t in ("readonly", "abstract")
    p = n.parent
    if t == "type" and p is not None:
        # A framework reads the types of a decorated function and of a class's fields (FastAPI, Pydantic, dataclasses).
        if p.type == "assignment":
            block = p.parent.parent if p.parent is not None else None
            return not (block is not None and block.parent is not None and block.parent.type == "class_definition")
        fn = p if p.type == "function_definition" else p.parent.parent if p.parent is not None else None
        return not (fn is not None and fn.parent is not None and fn.parent.type == "decorated_definition")
    if t == "if_statement":
        c = n.child_by_field_name("condition")
        return c is not None and gen._text(c) in ("TYPE_CHECKING", "typing.TYPE_CHECKING")
    return False


def _version_value(n) -> bool:
    """The literal of ``CACHE_VERSION = 7``: a bump, which only clears a cache."""
    p = n.parent
    if p is None or p.type not in ("assignment", "variable_declarator") or n.type not in ("integer", "number", "string"):
        return False
    name = p.child_by_field_name("left") or p.child_by_field_name("name")
    return name is not None and bool(VERSION.search(gen._text(name)) and VERSION_TEXT.fullmatch(gen._text(n)))


def _message(text: str) -> bool:
    """A sentence for a person, not a program, a pattern or a query in a string."""
    return gen._is_prose(text) and text.count("\n") < 3 and not re.search(r"[{};=<>\\]", text)


def _code(text: str) -> str:
    """``text`` with no comment line and no space, so a formatter's line breaks do not hide a move."""
    code = "".join(ln for ln in text.splitlines() if not ln.strip().startswith(("#", "//", "/*", "*")))
    return re.sub(r"\s|,(?=\s*[)\]}])", "", code)


def _params(node, scope: tuple[str, ...]) -> tuple[tuple, Params] | None:
    """What a call of the Python function or class ``node`` can pass, under its (scope, name)."""
    name, body, made = gen._own_name(node), node.child_by_field_name("body"), node
    if node.type == "class_definition":
        inner = [c.child_by_field_name("definition") or c for c in body.named_children] if body is not None else []
        made = next((c for c in inner if c.type == "function_definition" and gen._own_name(c) == "__init__"), None)
        if made is None:  # a dataclass or a model: its typed fields
            rows = [c.named_children[0] for c in inner if c.type == "expression_statement" and c.named_child_count]
            rows = [a for a in rows if a.type == "assignment" and a.child_by_field_name("type") is not None
                    and not re.search(r"\binit=False|:\s*(?:\w+\.)?ClassVar\b", gen._text(a))]
            if not rows:
                return None
            names = {a: gen._text(a.child_by_field_name("left")) for a in rows}
            need = {names[a] for a in rows if (v := a.child_by_field_name("right")) is None
                    or re.match(r"(?:\w+\.)?[Ff]ield\((?:\.\.\.|\w+=|\))", gen._text(v)) and "default" not in gen._text(v)}
            return (scope, name), Params((rows[0].start_point.row + 1, rows[-1].end_point.row + 1),
                                         " ".join(gen._text(a) for a in rows), frozenset(names.values()), frozenset(need))
    params = made.child_by_field_name("parameters")
    if params is None:
        return None
    first = {p: gen._text(next(_leaves(p))) for p in params.named_children if p.type != "comment"}
    need = {x for p, x in first.items() if p.type in ("identifier", "typed_parameter")}
    return (scope, name), Params((params.start_point.row + 1, params.end_point.row + 1), " ".join(gen._text(params).split()),
                                 frozenset(first.values()), frozenset(need))


def _leaves(n):
    if n.child_count == 0:
        yield n
    for c in n.children:
        yield from _leaves(c)


def read(path: Path, src: bytes) -> Facts:
    """The run-time tokens of ``src`` and every name in it. An import that only a type uses counts as a type."""
    lang = gen.language(path)
    py = lang == "python"
    out = Facts()
    raw: list = []  # a token, or an import: (module, [(names it binds, its text)])
    alive: set[str] = set()  # names used by code that runs
    typed: set[str] = set()  # names used by types
    stack: list[tuple] = [(gen._parse(path, src, lang), (), True)]
    while stack:
        n, scope, live = stack.pop()
        if n is None:
            raw.append(")")
            continue
        t = n.type
        if t in ("comment", "html_comment", "hash_bang_line"):
            continue
        if py and t == "expression_statement" and n.named_child_count == 1 and n.named_children[0].type == "string":
            continue  # a docstring
        live = live and not _erased(n, py)
        if live and _version_value(n):
            raw.append("<version>")
            continue
        if live and t == "jsx_attribute" and n.children and gen._text(n.children[0]) in LOOKS:
            live = False
        if t in ("parenthesized_expression", *UNWRAP) and n.named_children:
            for c in reversed(n.named_children):
                stack.append((c, scope, live and (t == "parenthesized_expression" or gen._same(c, n.named_children[0]))))
            continue
        if t in ("string", "template_string") and n.child_count >= 2:
            holes = [c for c in n.children if c.type in ("interpolation", "template_substitution")]
            text = "\0".join(gen._text(c) for c in n.children[1:-1] if c.type not in ("interpolation", "template_substitution"))
            if live:
                prefix = re.sub(r"[\"'`fF]", "", gen._text(n.children[0])).lower()
                raw.append(f"{prefix}{'<text>' if _message(text) else repr(text)}")
            stack.extend((c, scope, live) for c in reversed(holes))
            continue
        if t == "jsx_text":
            text = " ".join(gen._text(n).split())
            if live and text:
                raw.append("<text>" if _message(text) else text)
            continue
        if n.child_count == 0:
            text = gen._text(n)
            if t.endswith("identifier") or t in ("shorthand_property_identifier_pattern",):
                how = _how(n)
                out.names.append(Name(text, n.start_point.row + 1, scope, how))
                if how != "import":
                    (alive if live else typed).add(text)
            if live and (text not in FORMAT or n.is_named or n.parent.type == "slice"):
                raw.append(text)
            continue
        if t in ("import_statement", "import_from_statement"):
            bound = []
            for c in _leaves(n):
                if c.type.endswith("identifier"):
                    how = _how(c)
                    out.names.append(Name(gen._text(c), c.start_point.row + 1, scope, how))
                    if how == "import" and live:
                        spec = c.parent if c.parent.type in ("dotted_name", "aliased_import", "import_specifier") else c
                        spec = spec.parent if spec.parent.type == "aliased_import" else spec
                        if not _erased(spec, py):
                            bound.append((gen._text(c), " ".join(gen._text(spec).split())))
            source = n.child_by_field_name("module_name") or n.child_by_field_name("source")
            if live:
                raw.append((gen._text(source).strip("'\"") if source is not None else "", bound))
            continue
        if py and t == "call" and (args := n.child_by_field_name("arguments")) is not None:
            text = " ".join(gen._text(args).split())
            out.calls.append((gen._callee_parts(n)[1], text, n.start_point.row + 1, n.end_point.row + 1))
        if py and t in ("function_definition", "class_definition") and (params := _params(n, scope)):
            out.params[params[0]] = params[1]
        if t == "format_specifier" and live:
            raw.append(gen._text(n))  # ``:.2f`` has no node of its own
        inner = scope
        if t in gen.FN or t in gen.CONTAINERS:
            inner = (*scope, f"{'c' if t in gen.CONTAINERS else 'f'}:{gen._own_name(n) or ''}")
        if live and n.is_named and not (t == "typed_parameter" and _erased(n.child_by_field_name("type"), py)):
            raw.append("(" + SAME.get(t, t))
            stack.append((None, None, None))
        name = n.child_by_field_name("name") if inner is not scope else None
        for c in reversed(n.children):
            stack.append((c, scope if name is not None and gen._same(c, name) else inner, live))
    for tok in raw:
        if isinstance(tok, str):
            out.tokens.append(tok)
            continue
        module, bound = tok
        # An unused import may be there for its side effects: only one that a type alone uses is left out. ``typing`` has none.
        kept = sorted({spec for name, spec in bound if name in alive or name not in typed and module != "typing"})
        if kept or not bound:
            out.tokens.append(f"import {module}: {', '.join(kept)}")
    return out


@dataclass(eq=False)
class CodeFile:
    rel: str  # Git-root-relative
    path: Path
    old: bytes | None  # None: the change added the file
    new: bytes
    edits: list[UndoEdit] = field(default_factory=list)
    old_facts: Facts = field(default_factory=Facts)
    new_facts: Facts = field(default_factory=Facts)

    def undone(self, edits) -> bytes | None:
        """The file with ``edits`` (its own ones among them) put back; None: the file is gone."""
        mine = [e for e in edits if e.file is self]
        if not mine:
            return self.new
        if self.old is None:
            return None
        return caller.CallerMutant("undo", "", tuple(e.at for e in mine), self.rel).apply(self.new)


@dataclass(eq=False)
class UndoEdit:
    n: int
    file: CodeFile
    old_lines: tuple[int, int]  # first and last line in the old file; last < first when it has none
    new_lines: tuple[int, int]
    at: caller.Edit | None  # new text → old text, in the file as it is; None for an added file
    around: tuple[int, int] = (0, 0)  # the bytes of context before and after in ``at.find``
    old: list[Name] = field(default_factory=list)
    new: list[Name] = field(default_factory=list)
    inert: str = ""  # why no test could notice it

    @property
    def line(self) -> int:
        return max(1, self.new_lines[0])

    def words(self) -> set[str]:
        return {n.text for n in self.old} | {n.text for n in self.new}

    def key(self) -> list:
        return [self.file.rel, list(self.at.key) if self.at else "added"]


def module_name(path: Path) -> str:
    """What an import calls the file: its stem, or its folder for an ``__init__.py`` or an ``index.ts``."""
    return path.parent.name if path.stem in ("__init__", "index") else path.stem


def lines_of(src: bytes) -> list[bytes]:
    """Lines as Git counts them: only ``\\n`` ends one."""
    return re.findall(rb"[^\n]*\n|[^\n]+", src)


def place(src: bytes, find: bytes, put: bytes, at_line: int, around: tuple[int, int], what: str) -> caller.Edit:
    """
    ``caller.locate``, with the changed bytes at exactly ``find`` less ``around`` (the bytes of context before and after):
    its own shorter form can slide over an equal line into the next edit, and edits are undone together.
    """
    at = caller.locate(src, find, put, at_line, what)
    start = sum(map(len, lines_of(src)[: at.at_line - 1])) + around[0]
    end = start - around[0] + len(find) - around[1]
    return replace(at, start=start, end=end, old=find[around[0] : len(find) - around[1]].decode(),
                   new=put[around[0] : len(put) - around[1]].decode())


def _parts(f: CodeFile, lines: list[bytes], a: int, b: int) -> list[tuple[int, int, bool]]:
    """
    The new lines ``a`` to ``b`` (0-based, half open) of one hunk, cut so that each function, class, constant or import that
    the change adds whole is a part of its own: ``-U0`` puts a changed line and the function added after it in one hunk.
    """
    had, names = f.old_facts.declared(), f.new_facts.names
    found = []

    def look(node, scope):
        for n in node.named_children:
            x, y = n.start_point.row, n.end_point.row + 1
            if y <= a or x >= b or n.type == "comment":
                continue
            if x >= a and y <= b:
                own = [m for m in names if x < m.line <= y and m.scope == scope and m.how in ("declare", "import")]
                if own and all((m.scope, m.text) not in had for m in own):
                    found.append((x, y))
                continue
            inner = n.child_by_field_name("declaration") or n.child_by_field_name("definition") or n
            if inner.type in gen.CONTAINERS and (body := inner.child_by_field_name("body")) is not None:
                look(body, (*scope, f"c:{gen._own_name(inner) or ''}"))

    look(gen._parse(f.path, f.new, gen.language(f.path)), ())
    # A declaration starts where the code before it ends, so its comments and decorators go with it.
    out: list[tuple[int, int, bool]] = []
    at = a
    for x, y in sorted(found):
        if x < at:
            continue  # two on one line
        while x > at and (not lines[x - 1].strip() or lines[x - 1].lstrip()[:1] in (b"#", b"/", b"*", b"@")):
            x -= 1
        if x > at:
            out.append((at, x, False))
        out.append((x, y, True))
        at = y
    if at < b:
        if out and not b"".join(lines[at:b]).strip():
            out[-1] = (out[-1][0], b, out[-1][2])
        else:
            out.append((at, b, False))
    return out


def build_file(rel: str, path: Path, old: bytes | None, new: bytes, hunks: list[tuple[int, int, int, int]]) -> CodeFile:
    """A changed file from its two texts and ``git diff -U0``'s ``(old start, count, new start, count)``."""
    f = CodeFile(rel, path, old, new, new_facts=read(path, new))
    if old is None:
        f.edits.append(UndoEdit(0, f, (1, 0), (1, len(lines_of(new))), None))
    else:
        f.old_facts = read(path, old)
        a, b = lines_of(old), lines_of(new)
        for os_, on, ns, nn in hunks:
            i = os_ - 1 if on else os_  # with no line, the header names the line before
            j = ns - 1 if nn else ns
            parts = _parts(f, b, j, j + nn) if nn else [(j, j, False)]
            # The old text belongs to the first part that is not a new declaration of its own.
            home = next((k for k, x in enumerate(parts) if not x[2]), 0)
            for k, (x, y, _) in enumerate(parts):
                was = (i, i + on) if k == home else (i, i)
                pre, post = b[max(0, x - CONTEXT) : x], b[y : y + CONTEXT]
                near = (len(b"".join(pre)), len(b"".join(post)))
                at = place(new, b"".join([*pre, *b[x:y], *post]), b"".join([*pre, *a[was[0] : was[1]], *post]), x - len(pre) + 1,
                           near, f"--undo {rel}:{x + 1}")
                f.edits.append(UndoEdit(0, f, (was[0] + 1, was[1]), (x + 1, y), at, near))
        if f.undone(f.edits) != old:
            raise SystemExit(f"srcly mutate: --undo: putting back every edit of {rel} does not give its old text, so srcly "
                             "cannot undo them one at a time (a Git filter or line-ending conversion?)")
    for e in f.edits:
        e.old = [n for n in f.old_facts.names if e.old_lines[0] <= n.line <= e.old_lines[1]]
        e.new = [n for n in f.new_facts.names if e.new_lines[0] <= n.line <= e.new_lines[1]]
    return f


def _calls_new(sig: UndoEdit, call: UndoEdit) -> list[tuple[Params, Params]]:
    """The parameter lists, old and new, that ``sig`` changed and that a call which ``call`` changed passes arguments to."""
    def hits(lines, a: int, b: int) -> bool:
        return lines[0] <= b and a <= lines[1]

    was, now = sig.file.old_facts.params, sig.file.new_facts.params
    names = {k[1]: (was[k], p) for k, p in now.items() if k in was and was[k].text != p.text and hits(sig.new_lines, *p.lines)}
    before = {c[:2] for c in call.file.old_facts.calls}
    return [names[c[0]] for c in call.file.new_facts.calls if c[0] in names and c[:2] not in before and hits(call.new_lines, *c[2:])]


class Change:
    """The code files of one change, their edits numbered in file order, and the groups they must be undone in."""

    def __init__(self, files: list[CodeFile]):
        self.files = files
        self.edits = [e for f in files for e in f.edits]
        for n, e in enumerate(self.edits, 1):
            e.n = n
        for e in self.edits:
            if e.at is not None and read(e.file.path, e.file.undone([e])).tokens == e.file.new_facts.tokens:
                e.inert = INERT
        self.needs = {e: self._needs(e) for e in self.edits}
        for e in self.edits:
            if not e.inert and self._restores_unused(e):
                e.inert = "code the change removed and nothing uses"
        self._moves()

    @property
    def live(self) -> list[UndoEdit]:
        return [e for e in self.edits if not e.inert]

    def _uses(self, d: UndoEdit, decl: Name, home: CodeFile, old: bool) -> bool:
        """``d``'s names use what ``decl`` declares in ``home``: a plain name in reach of it, or a name ``d``'s file imports."""
        facts, names = (d.file.old_facts, d.old) if old else (d.file.new_facts, d.new)
        inner = [m.scope for m in facts.names if m.text == decl.text and m.how == "declare" and len(m.scope) > len(decl.scope)
                 and not m.scope[-1].startswith("c:")]  # a function's own name of the same text hides it
        same = [n for n in names if n.text == decl.text and not any(n.scope[: len(s)] == s for s in inner)]
        if d.file is home:
            return any(n.how == "use" and n.scope[: len(decl.scope)] == decl.scope for n in same)
        if decl.scope or not same:
            return False
        imported = {n.text for n in facts.names if n.how == "import"}
        # An import statement and a re-export name it and are no ``use`` of an imported name.
        return any(n.how == "import" or n.how == "source" or n.how == "use" and decl.text in imported
                   or n.how == "member" and module_name(home.path) in imported for n in same)

    def _needs(self, e: UndoEdit) -> set[UndoEdit]:
        out: set[UndoEdit] = set()
        was = e.file.old_facts.declared()
        added = {n for n in e.new if n.binds and (n.scope, n.text) not in was}
        for d in self.edits:
            if d is e:
                continue
            if any(self._uses(d, n, e.file, old=False) for n in added):
                out.add(d)  # undoing e takes away a name d uses
                continue
            dwas, dnow = d.file.old_facts.declared(), d.file.new_facts.declared()
            gone = {n for n in d.old if n.binds and (n.scope, n.text) in dwas - dnow}
            if any(self._uses(e, n, d.file, old=True) for n in gone):
                out.add(d)  # e's old text uses a name d removed
            elif _calls_new(e, d) or any(new.required - old.required or old.names - new.names for old, new in _calls_new(d, e)):
                out.add(d)  # a call and the parameters it passes: one without the other is a TypeError, which a route can hide
        return out

    def _moves(self) -> None:
        """Code cut from one place and added in another as it was: undoing one half says nothing, so it goes with the other."""
        text = {e: (_code(e.at.new) if e.at else "", _code(e.at.old if e.at else e.file.new.decode())) for e in self.edits}
        for cut in self.edits:
            old, new = text[cut]
            if new or len(old) < MOVED:
                continue
            for e in self.edits:
                if e is not cut and old in text[e][1] and old not in text[e][0]:
                    self.needs[e].add(cut)
                    cut.inert = cut.inert or "moved code"
                    if text[e] == ("", old):
                        e.inert = e.inert or "moved code"

    def _restores_unused(self, e: UndoEdit) -> bool:
        """Undoing ``e`` only brings back module-level declarations that nothing names now: it changes no behavior."""
        if e.new or e.at is None or not e.old or e.at.new == "":
            return False
        gone = {n.text for n in e.old if n.how in ("declare", "import") and not n.scope}
        imports = all(n.how != "declare" for n in e.old)  # an import serves its own file alone
        used = {n.text for f in ([e.file] if imports else self.files) for n in f.new_facts.names}
        if not gone or gone & used:
            return False
        root = gen._parse(e.file.path, e.file.old, gen.language(e.file.path))
        nodes = [n for n in root.named_children if n.type != "comment"
                 and n.start_point.row + 1 <= e.old_lines[1] and n.end_point.row + 1 >= e.old_lines[0]]
        plain = ("function_definition", "class_definition", "import_statement", "import_from_statement", "function_declaration",
                 "class_declaration", "lexical_declaration", "export_statement", "interface_declaration", "type_alias_declaration")
        return all(n.type in plain and e.old_lines[0] <= n.start_point.row + 1 and n.end_point.row + 1 <= e.old_lines[1]
                   for n in nodes)

    def related(self, units: list[frozenset[UndoEdit]]) -> list[list[frozenset[UndoEdit]]]:
        """
        Groups the units that one missing test most likely explains: they share an edit, one names what another adds (a
        class's members too), or no edit of their file is noticed.
        """
        seen = {e for u in units for e in u}
        whole = {f for f in self.files if all(e in seen for e in f.edits if not e.inert)}

        def adds(u) -> set[str]:
            return {n.text for e in u for n in e.new if n.how not in USES
                    and (n.scope, n.text) not in e.file.old_facts.declared() and (n.how != "declare" or not n.scope or n.scope[-1].startswith("c:"))}

        def linked(u, v) -> bool:
            return bool(u & v) or bool({e.file for e in u} & {e.file for e in v} & whole) or any(
                n.text in adds(a) for a, b in ((u, v), (v, u)) for e in b for n in e.new)

        groups: list[list[frozenset[UndoEdit]]] = []
        for u in units:
            near = [g for g in groups if any(linked(u, v) for v in g)]
            groups = [g for g in groups if g not in near] + [[*(v for g in near for v in g), u]]
        first = lambda u: min(e.n for e in u)  # noqa: E731
        return sorted((sorted(g, key=first) for g in groups), key=lambda g: first(g[0]))

    def unit(self, start) -> frozenset[UndoEdit]:
        """The edits to undo with ``start``: what they need, and the nearest edits until each file parses again."""
        unit = set(start)
        while True:
            todo = list(unit)
            while todo:
                for d in self.needs[todo.pop()] - unit:
                    unit.add(d)
                    todo.append(d)
            for f in self.files:
                mine = [e for e in f.edits if e in unit]
                text = f.undone(unit)
                if not mine or text is None or gen.still_parses(f.path, f.new, text) is None:
                    continue
                rest = [e for e in f.edits if e not in unit]
                if rest:
                    unit.add(min(rest, key=lambda e: min(abs(e.line - m.line) for m in mine)))
                    break
            else:
                return frozenset(unit)
