"""
TypeScript / JavaScript symbols and references, by name, from tree-sitter.

One pass over each file keeps a scope stack: the symbol whose body we are in
(the reference's source), the nearest class (for ``this``), the local names
that shadow outer ones, and the nested symbols declared in that scope. A bare
name resolves innermost first: a nested symbol, a local (which ends the
search), a top-level declaration of the file, then an import binding passed
through barrels to the file that defines it.

``receiver.member`` is not resolved here. It is recorded as a pending member
reference with whatever the receiver resolved to (a class, a module, a typed
variable or parameter) and settled by the index once every file is known.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from tree_sitter import Node

from app.services.deps.common import ImportBinding
from app.services.deps.typescript_deps import TsFileInfo, TsProgram, _string_value, _text, pattern_names
from app.services.symbols.model import BUILTIN_MEMBERS, HTTP_METHODS, FileSymbols, HttpRequest, PendingMember, RefKind, Reference, Symbol, SymbolKind

# An anonymous function value: under `export default`, it is the declaration `default`.
_FUNCTION_EXPRESSIONS = frozenset({"arrow_function", "function_expression", "function", "generator_function"})


def _wraps_function(value: Node) -> bool:
    """A call that takes a function expression: `memo(() => …)`, `forwardRef(function (…) {…})`."""
    args = value.child_by_field_name("arguments") if value.type == "call_expression" else None
    return args is not None and any(a.type in _FUNCTION_EXPRESSIONS for a in args.named_children)


def _default_props(value: Node) -> Optional[Node]:
    """The `defaultProps` a call's options object holds: `withContext(Menu.Arrow, "arrow", { defaultProps: … })`."""
    args = value.child_by_field_name("arguments")
    for a in args.named_children if args is not None else []:
        for pair in a.named_children if a.type == "object" else []:
            if pair.type == "pair" and _text(pair.child_by_field_name("key")) == "defaultProps":
                return pair.child_by_field_name("value")
    return None


def _is_function(name: str, value: Optional[Node], at_top: bool) -> bool:
    """Whether `const name = value` declares a function: a function expression, or a component in a wrapper,
    `const Named = memo(forwardRef((p, ref) => <a />))`. A call that takes a function can also compute a value
    (`rows = xs.map((x) => <Row />)`), so a wrapped one counts only at the top level, under a component's name,
    when its function holds JSX and the call is not a built-in method. An options object with JSX is no component
    by itself (`createRoute({ component: () => <Home /> })`), but only a component has `defaultProps`."""
    if value is None:
        return False
    if value.type in _FUNCTION_LIKE:
        return True
    if not at_top or not name[:1].isupper():
        return False
    while value.type == "call_expression":
        callee, args = value.child_by_field_name("function"), value.child_by_field_name("arguments")
        if args is None or callee is None:
            return False
        if callee.type == "member_expression" and _text(callee.child_by_field_name("property")) in BUILTIN_MEMBERS:
            return False
        props = _default_props(value)
        if props is not None and _holds_jsx(props):
            return True
        if _wraps_function(value):
            return any(a.type in _FUNCTION_EXPRESSIONS and _holds_jsx(a) for a in args.named_children)
        inner = next((a for a in args.named_children if a.type == "call_expression"), None)
        if inner is None:
            return False
        value = inner
    return False


def _holds_jsx(node: Node) -> bool:
    stack = [node]
    while stack:
        n = stack.pop()
        if n.type in ("jsx_element", "jsx_self_closing_element"):
            return True
        stack.extend(n.named_children)
    return False


_FUNCTION_LIKE = {"function_declaration", "generator_function_declaration", "arrow_function", "function_expression", "function", "generator_function"}
_CLASS_LIKE = {"class_declaration", "abstract_class_declaration"}
_TYPE_DECLS: Dict[str, SymbolKind] = {"interface_declaration": "type", "type_alias_declaration": "type", "enum_declaration": "enum"}
_NAMED_CLASS_MEMBERS = {"method_definition", "abstract_method_signature", "method_signature", "public_field_definition", "property_signature"}
# The id suffix of a type-only declaration that shares its name with a value-only one in the same file
# (`export const A = B; export type A = B`). The value keeps `file#A`; the type is `file#A@type`.
TYPE_ID_SUFFIX = "@type"
# The members of the promise `import("./m")` is in code; any other `import("./m").X` is the type X.
_PROMISE_MEMBERS = {"then", "catch", "finally"}


@dataclass
class _Scope:
    symbol: Optional[str]
    class_id: Optional[str]
    # local name → the type name it was declared with (`x: Store`, or `new Store` for `new Store()`), or None
    locals: Dict[str, Optional[str]] = field(default_factory=dict)
    # nested symbols declared directly in this scope, by name
    named: Dict[str, str] = field(default_factory=dict)


class TsFileExtractor:
    def __init__(self, program: TsProgram, path: Path, rel: str, info: TsFileInfo, rel_of: Dict[Path, str]):
        self.program = program
        self.path = path
        self.rel = rel
        self.info = info
        self.rel_of = rel_of
        self.out = FileSymbols(file=rel)
        self.bindings: Dict[str, ImportBinding] = program.bindings_for(path)
        self.exported = set(info.local_exports.values())
        self.top: Dict[str, str] = {}  # top-level declaration name → id
        self.top_types: Dict[str, str] = {}  # the split type-only declarations (TYPE_ID_SUFFIX), by name
        self.split = program.type_split.get(path, set())
        self.by_id: Dict[str, Symbol] = {}
        self.scopes: List[_Scope] = [_Scope(symbol=rel, class_id=None)]
        self._lines: Optional[List[bytes]] = None

    # ---- scopes and names ----

    @property
    def scope(self) -> _Scope:
        return self.scopes[-1]

    def _push(self, symbol: Optional[str], class_id: Optional[str] = None) -> _Scope:
        s = _Scope(symbol=symbol if symbol is not None else self.scope.symbol, class_id=class_id if class_id is not None else self.scope.class_id)
        self.scopes.append(s)
        return s

    def _pop(self) -> None:
        self.scopes.pop()

    def _export_id(self, file: Path, name: Optional[str], type_ns: bool) -> Optional[str]:
        """The id of the top-level `name` of `file` (the module when None), in the type or the value namespace."""
        target = self.rel_of.get(file)
        if target is None:
            return None
        if name is None:
            return target
        if name in self.program.type_split.get(file, set()):
            # One side of a split name can be private: `export default function A` beside a `type A`.
            if not self.program.exported_as(file, name, type_ns):
                return None
            return f"{target}#{name}{TYPE_ID_SUFFIX if type_ns else ''}"
        return f"{target}#{name}"

    def _binding_id(self, b: ImportBinding, type_ns: bool = False) -> Optional[str]:
        return self._export_id(b.target_file, None if b.namespace else b.target_symbol, type_ns)

    def resolve_name(self, name: str) -> Tuple[Optional[str], Optional[str]]:
        """(symbol id, declared type name) for a bare name: the id when it names a symbol, the type when it is a typed local."""
        for s in reversed(self.scopes):
            if name in s.named:
                return s.named[name], None
            if name in s.locals:
                return None, s.locals[name]
        if name in self.top:
            return self.top[name], None
        b = self.bindings.get(name)
        if b is not None:
            return self._binding_id(b), None
        return None, None

    def resolve_type_name(self, name: str) -> Optional[str]:
        """The symbol a name in a type position names: a local variable never does, a split type does first."""
        for s in reversed(self.scopes):
            if name in s.named and self.by_id[s.named[name]].kind not in ("function", "variable"):
                return s.named[name]
        if name in self.top_types:
            return self.top_types[name]
        if name in self.top:
            return self.top[name]
        b = self.bindings.get(name)
        if b is not None:
            return self._binding_id(b, type_ns=True)
        return None

    def resolve_declared(self, declared: str) -> Optional[str]:
        """The class a `_declared_type` names: `new A` is the value A (the constructor), `A` the type A."""
        if declared.startswith(_NEW):
            return self.resolve_name(declared[len(_NEW) :])[0]
        return self.resolve_type_name(declared)

    # ---- symbols ----

    def _add(self, name: str, kind: SymbolKind, node: Node, container: Optional[str], exported: bool, suffix: str = "") -> Symbol:
        sid = f"{self.rel}#{name}{suffix}" if container is None or container == self.rel else f"{container}.{name}"
        existing = self.by_id.get(sid)
        at = self._position(_name_node(node, name))
        if existing is not None:
            existing.end_line = max(existing.end_line, node.end_point[0] + 1)
            if at not in existing.names:
                existing.names.append(at)
            return existing
        sym = Symbol(
            id=sid,
            name=name,
            kind=kind,
            file=self.rel,
            line=node.start_point[0] + 1,
            end_line=node.end_point[0] + 1,
            container=None if container == self.rel else container,
            exported=exported,
            names=[at],
        )
        self.by_id[sid] = sym
        self.out.symbols.append(sym)
        if container is not None and container != self.rel and container in self.by_id:
            self.by_id[container].members[name] = sid
        return sym

    def _position(self, node: Node) -> Tuple[int, int]:
        """A node's start as a 1-based line and 1-based UTF-16 column, the engine's and the client's unit."""
        if self._lines is None:
            self._lines = self.path.read_bytes().split(b"\n")
        row, byte_col = node.start_point
        prefix = self._lines[row][:byte_col] if row < len(self._lines) else b""
        return row + 1, len(prefix.decode("utf-8", errors="replace").encode("utf-16-le")) // 2 + 1

    def _declare(self, name: str, kind: SymbolKind, node: Node) -> Symbol:
        """A symbol in the current scope: top-level, or nested in the scope's symbol."""
        at_top = len(self.scopes) == 1
        container = None if at_top else self.scope.symbol
        split = at_top and kind == "type" and name in self.split
        if at_top and name in self.split and kind in ("type", "variable", "function"):
            exported = self.program.exported_as(self.path, name, kind == "type")
        else:
            exported = (name in self.exported) if at_top else self._container_exported()
        sym = self._add(name, kind, node, container, exported, TYPE_ID_SUFFIX if split else "")
        if split:
            self.top_types[name] = sym.id
        elif at_top:
            self.top[name] = sym.id
        else:
            self.scope.named[name] = sym.id
        return sym

    def _container_exported(self) -> bool:
        s = self.by_id.get(self.scope.symbol or "")
        return bool(s and s.exported)

    # ---- references ----

    def _ref(self, target: Optional[str], kind: RefKind, node: Node) -> None:
        if target is not None and target == self.scope.symbol and kind in ("call", "instantiate"):
            self.out.self_calls.append((target, node.start_point[0] + 1))
        if target is None or target == self.scope.symbol:
            return
        self.out.references.append(Reference(source=self.scope.symbol or self.rel, target=target, kind=kind, line=node.start_point[0] + 1))

    def _member(self, receiver: Optional[str], member: str, kind: RefKind, node: Node, note: str = "") -> None:
        if not member:
            return
        self.out.pending.append(
            PendingMember(
                source=self.scope.symbol or self.rel,
                file=self.rel,
                line=node.start_point[0] + 1,
                kind=kind,
                member=member,
                receiver=receiver,
                receiver_note=note,
            )
        )

    def _receiver(self, obj: Node) -> Tuple[Optional[str], str]:
        """What a member access's object stands for: a symbol id and a note (`this`, `super`, `typed`, `expression`)."""
        if obj.type == "this":
            return self.scope.class_id, "this"
        if obj.type == "super":
            return self.scope.class_id, "super"
        if obj.type == "identifier":
            sid, type_name = self.resolve_name(_text(obj))
            if sid is not None:
                return sid, ""
            if type_name:
                return self.resolve_declared(type_name), "typed"
            return None, "local"
        return None, "expression"

    def _on_member(self, node: Node, kind: RefKind) -> None:
        """`object.property` as a whole: resolve the property on the object, or walk into a deeper object."""
        obj = node.child_by_field_name("object")
        prop = node.child_by_field_name("property")
        if obj is None:
            return
        if obj.type == "call_expression" and _import_spec(obj) is not None and _text(prop) not in _PROMISE_MEMBERS:
            # `import("./m").Row`: the export Row of ./m, as a static `import type` would bind it. Only a type
            # can say this (tree-sitter often parses it as code or an error), and `typeof` makes it the value.
            self._ref(self._inline_import(obj, _text(prop), not _in_typeof(node)), "type", node)
            return
        if obj.type in ("identifier", "this", "super"):
            receiver, note = self._receiver(obj)
            if receiver is not None and note == "typed":
                self._member(receiver, _text(prop), kind, node, "typed")
            elif receiver is not None:
                self._member(receiver, _text(prop), kind, node, note)
            else:
                self._member(None, _text(prop), kind, node, note)
            return
        if obj.type == "member_expression":
            # `a.b.c`: `a.b` is a read of b on a; c is resolved by name only.
            self._on_member(obj, "read")
            self._member(None, _text(prop), kind, node, "expression")
            return
        # `f().x`, `(a ?? b).x`: the object is an expression of its own.
        self.visit(obj)
        self._member(None, _text(prop), kind, node, "expression")

    def _inline_import(self, call: Node, name: str, type_ns: bool) -> Optional[str]:
        spec = _import_spec(call)
        target = self.program.resolve(spec, self.path) if spec else None
        if target is None or not name:
            return None
        d_file, d_name = self.program.find_definer(target, name)
        exports = self.program.infos[d_file].local_exports if d_file in self.program.infos else {}
        # Only a public name: `import("./m").A` of a file whose A is private (or only its default) names nothing.
        if (name not in exports) if d_file == target else (d_name not in exports.values()):
            return None
        return self._export_id(d_file, d_name, type_ns)

    # ---- the walk ----

    def run(self) -> FileSymbols:
        root = self.info.tree_root
        if root is None:
            return self.out
        module = Symbol(id=self.rel, name=self.path.name, kind="module", file=self.rel, line=1, end_line=root.end_point[0] + 1, exported=True)
        self.by_id[self.rel] = module
        self.out.symbols.append(module)
        # Declarations first, so forward references inside the file resolve.
        for stmt in root.named_children:
            self._predeclare(stmt)
        for stmt in root.named_children:
            self.visit(stmt)
        return self.out

    def _predeclare(self, stmt: Node) -> None:
        decl = stmt
        if stmt.type == "export_statement":
            if stmt.child_by_field_name("source") is not None:
                return
            decl = stmt.child_by_field_name("declaration")
            if decl is None:
                if any(c.type == "default" for c in stmt.children):
                    value = stmt.child_by_field_name("value")
                    if value is not None and (value.type in _FUNCTION_EXPRESSIONS or _wraps_function(value)):
                        # `export default () => 1`, and `export default memo(() => …)`: the function is `file#default`.
                        self._declare("default", "function", value)
                    elif value is not None and value.type == "class":
                        # `export default class extends Base {}` is a class expression with no name.
                        self._declare("default", "class", value)
                    elif value is not None and value.type not in _FUNCTION_LIKE and value.type not in _CLASS_LIKE:
                        self._declare("default", "variable", value)
                return
        for name, kind, node in self._declared_names(decl):
            self._declare(name, kind, node)

    def _declared_names(self, decl: Node) -> Iterator[Tuple[str, SymbolKind, Node]]:
        t = decl.type
        if t in _FUNCTION_LIKE or t in _CLASS_LIKE or t in _TYPE_DECLS:
            name = _text(decl.child_by_field_name("name")) or "default"
            kind: SymbolKind = "function" if t in _FUNCTION_LIKE else "class" if t in _CLASS_LIKE else _TYPE_DECLS[t]
            yield name, kind, decl
        elif t in ("lexical_declaration", "variable_declaration"):
            for d in decl.named_children:
                if d.type != "variable_declarator":
                    continue
                name_node = d.child_by_field_name("name")
                if name_node is None:
                    continue
                if name_node.type != "identifier":
                    # `const [kind, setKind] = createSignal()`: a function above it can use both names.
                    for name in pattern_names(name_node):
                        yield name, "variable", d
                    continue
                name = _text(name_node)
                yield name, "function" if _is_function(name, d.child_by_field_name("value"), True) else "variable", d

    def visit(self, n: Node) -> None:
        t = n.type
        if t in ("import_statement", "comment", "string", "number", "regex"):
            return  # not a template string: the code in its `${…}` parts names things too
        if t == "export_statement":
            self._visit_export(n)
            return
        if t in _FUNCTION_LIKE:
            self._visit_function(n)
            return
        if t in _CLASS_LIKE or t == "class":
            self._visit_class(n)
            return
        if t in _TYPE_DECLS:
            self._visit_type_decl(n)
            return
        if t in ("lexical_declaration", "variable_declaration"):
            self._visit_variables(n)
            return
        if t == "member_expression":
            self._on_member(n, "read")
            return
        if t == "nested_type_identifier":
            module = n.child_by_field_name("module")
            name = n.child_by_field_name("name")
            if module is not None and module.type == "identifier":
                receiver, note = self._receiver(module)
                if receiver is not None:
                    self._member(receiver, _text(name), "type", n, note)
            return
        if t == "call_expression":
            self._visit_call(n, "call")
            return
        if t == "new_expression":
            self._visit_call(n, "instantiate")
            return
        if t in ("assignment_expression", "augmented_assignment_expression"):
            left = n.child_by_field_name("left")
            if left is not None:
                self._visit_write(left)
            right = n.child_by_field_name("right")
            if right is not None:
                self.visit(right)
            return
        if t == "update_expression":
            arg = n.child_by_field_name("argument")
            if arg is not None:
                self._visit_write(arg)
            return
        if t in ("jsx_opening_element", "jsx_self_closing_element"):
            name = n.child_by_field_name("name")
            if name is not None:
                if name.type == "identifier":
                    self._ref(self.resolve_name(_text(name))[0], "call", name)
                elif name.type == "member_expression":
                    self._on_member(name, "call")
            for c in n.children_by_field_name("attribute"):
                self.visit(c)
            return
        if t == "jsx_element":
            open_tag = n.child_by_field_name("open_tag")
            if open_tag is not None:
                self.visit(open_tag)
            for c in n.named_children:
                if not _same(c, open_tag) and c.type != "jsx_closing_element":
                    self.visit(c)
            return
        if t == "jsx_closing_element":
            return
        if t == "decorator":
            inner = next((c for c in n.named_children), None)
            if inner is not None and inner.type == "identifier":
                self._ref(self.resolve_name(_text(inner))[0], "call", inner)
            elif inner is not None:
                self.visit(inner)
            return
        if t == "type_identifier":
            if not _type_parameter_bound(n):
                self._ref(self.resolve_type_name(_text(n)), self._type_ref_kind(n), n)
            return
        if t in ("identifier", "shorthand_property_identifier"):
            self._ref(self.resolve_name(_text(n))[0], "read", n)
            return
        if t == "catch_clause":
            param = n.child_by_field_name("parameter")
            self._push(None)
            if param is not None:
                for name in pattern_names(param):
                    self.scope.locals[name] = None
            body = n.child_by_field_name("body")
            if body is not None:
                self.visit(body)
            self._pop()
            return
        for c in n.named_children:
            self.visit(c)

    @staticmethod
    def _type_ref_kind(n: Node) -> RefKind:
        p = n.parent
        while p is not None and p.type in ("generic_type", "type_arguments", "array_type", "union_type", "intersection_type", "parenthesized_type"):
            p = p.parent
        if p is not None:
            if p.type == "implements_clause":
                return "implements"
            if p.type in ("extends_clause", "extends_type_clause"):
                return "extends"
        return "type"

    def _visit_export(self, n: Node) -> None:
        if n.child_by_field_name("source") is not None:
            return
        decl = n.child_by_field_name("declaration")
        decorators = n.children_by_field_name("decorator")
        if decl is not None:
            self.visit(decl)
            owner = next((self.top.get(name) for name, _k, _n in self._declared_names(decl)), None)
            if decorators:
                # `@tag() export class K {}`: the decorators are part of K's declaration.
                if owner in self.by_id:
                    self.by_id[owner].line = min(self.by_id[owner].line, decorators[0].start_point[0] + 1)
                self._push(owner)
                for d in decorators:
                    self.visit(d)
                self._pop()
            return
        value = n.child_by_field_name("value")
        if value is not None:
            if value.type in _FUNCTION_EXPRESSIONS:
                self._push(self.top.get("default"))
                self.visit(value)
                self._pop()
            elif value.type in _FUNCTION_LIKE or value.type in _CLASS_LIKE:
                self.visit(value)
            else:
                self._push(self.top.get("default"))
                self.visit(value)
                self._pop()
        # `export { a, b }` names nothing new and references nothing.

    def _visit_function(self, n: Node) -> None:
        name_node = n.child_by_field_name("name")
        name = _text(name_node) if name_node is not None else None
        sym: Optional[Symbol] = None
        if n.type in ("function_declaration", "generator_function_declaration"):
            sym = self._declare(name or "default", "function", n)
        elif name and n.type in ("function_expression", "function", "generator_function"):
            pass  # a named function expression's name is local to itself
        scope = self._push(sym.id if sym else None)
        if name and sym is None:
            scope.locals[name] = None
        self._bind_parameters(n, scope)
        self._collect_locals(n.child_by_field_name("body"), scope)
        for c in n.named_children:
            if not _same(c, name_node) and c.type != "formal_parameters":
                self.visit(c)
        params = n.child_by_field_name("parameters")
        if params is not None:
            self._visit_parameter_types(params)
        self._pop()

    def _bind_parameters(self, fn: Node, scope: _Scope) -> None:
        params = fn.child_by_field_name("parameters")
        if params is None:
            # `x => x + 1`: a single bare parameter
            p = fn.child_by_field_name("parameter")
            if p is not None:
                scope.locals[_text(p)] = None
            return
        for p in params.named_children:
            pattern = p.child_by_field_name("pattern") or p
            type_node = p.child_by_field_name("type")
            type_name = _annotation_name(type_node)
            if pattern.type == "identifier":
                scope.locals[_text(pattern)] = type_name
            elif pattern.type == "this":
                continue
            else:
                for name in pattern_names(pattern):
                    scope.locals[name] = None

    def _visit_parameter_types(self, params: Node) -> None:
        for p in params.named_children:
            type_node = p.child_by_field_name("type")
            if type_node is not None:
                self.visit(type_node)
            value = p.child_by_field_name("value")
            if value is not None:
                self.visit(value)
            pattern = p.child_by_field_name("pattern")
            if pattern is not None and pattern.type not in ("identifier", "this"):
                self._visit_pattern_defaults(pattern)

    def _visit_pattern_defaults(self, pattern: Node) -> None:
        for c in pattern.named_children:
            if c.type in ("pair_pattern",):
                v = c.child_by_field_name("value")
                if v is not None:
                    self._visit_pattern_defaults(v)
            elif c.type in ("object_assignment_pattern", "assignment_pattern"):
                r = c.child_by_field_name("right")
                if r is not None:
                    self.visit(r)
            elif c.type in ("object_pattern", "array_pattern", "rest_pattern"):
                self._visit_pattern_defaults(c)

    def _collect_locals(self, body: Optional[Node], scope: _Scope) -> None:
        """Names declared anywhere in a body outside nested functions and classes: they shadow outer names."""
        if body is None:
            return
        stack = [body]
        while stack:
            node = stack.pop()
            t = node.type
            if t in _FUNCTION_LIKE or t in _CLASS_LIKE or t == "class":
                continue
            if t == "variable_declarator":
                name_node = node.child_by_field_name("name")
                if name_node is not None:
                    value = node.child_by_field_name("value")
                    if name_node.type == "identifier":
                        # Nested function values become symbols when visited; keep them resolvable.
                        if value is None or value.type not in _FUNCTION_LIKE:
                            scope.locals.setdefault(_text(name_node), _declared_type(node))
                    else:
                        for name in pattern_names(name_node):
                            scope.locals.setdefault(name, None)
            elif t == "function_declaration":
                continue
            stack.extend(node.named_children)

    def _visit_variables(self, n: Node) -> None:
        at_top = len(self.scopes) == 1
        for d in n.named_children:
            if d.type != "variable_declarator":
                continue
            name_node = d.child_by_field_name("name")
            value = d.child_by_field_name("value")
            type_node = d.child_by_field_name("type")
            if name_node is None:
                continue
            sym: Optional[Symbol] = None
            if name_node.type == "identifier":
                name = _text(name_node)
                is_fn = _is_function(name, value, at_top)
                if at_top or is_fn:
                    sym = self._declare(name, "function" if is_fn else "variable", d)
                    if not is_fn:
                        type_name = _declared_type(d)
                        if type_name:
                            sym.typed_as = self.resolve_declared(type_name)
                else:
                    self.scope.locals[name] = _declared_type(d)
            else:
                for name in pattern_names(name_node):
                    if not at_top:
                        self.scope.locals[name] = None
                    else:
                        self._declare(name, "variable", d)
            owner = sym.id if sym is not None else None
            if type_node is not None:
                self._push(owner)
                self.visit(type_node)
                self._pop()
            if value is None:
                continue
            if value.type in _FUNCTION_LIKE and sym is not None:
                self._push(sym.id)
                scope = self.scope
                self._bind_parameters(value, scope)
                self._collect_locals(value.child_by_field_name("body"), scope)
                for c in value.named_children:
                    if c.type != "formal_parameters":
                        self.visit(c)
                params = value.child_by_field_name("parameters")
                if params is not None:
                    self._visit_parameter_types(params)
                self._pop()
            elif value.type == "object" and sym is not None:
                self._visit_object_members(value, sym)
            else:
                self._push(owner)
                self.visit(value)
                self._pop()

    def _visit_object_members(self, obj: Node, owner: Symbol) -> None:
        """`const api = { get() {}, post: () => {} }`: each function-valued key is a member of the variable."""
        self._push(owner.id)
        for c in obj.named_children:
            if c.type == "method_definition":
                name = _text(c.child_by_field_name("name"))
                member = self._add(name, "method", c, owner.id, owner.exported) if name else None
                self._visit_method(c, member.id if member else owner.id, self.scope.class_id)
            elif c.type == "pair":
                key = c.child_by_field_name("key")
                value = c.child_by_field_name("value")
                if value is not None and value.type in _FUNCTION_LIKE and key is not None and key.type == "property_identifier":
                    member = self._add(_text(key), "method", c, owner.id, owner.exported)
                    self._push(member.id)
                    self._visit_function_body(value)
                    self._pop()
                elif value is not None:
                    self.visit(value)
            else:
                self.visit(c)
        self._pop()

    def _visit_function_body(self, fn: Node) -> None:
        scope = self.scope
        self._bind_parameters(fn, scope)
        self._collect_locals(fn.child_by_field_name("body"), scope)
        for c in fn.named_children:
            if c.type != "formal_parameters":
                self.visit(c)
        params = fn.child_by_field_name("parameters")
        if params is not None:
            self._visit_parameter_types(params)

    def _visit_class(self, n: Node) -> None:
        name_node = n.child_by_field_name("name")
        name = _text(name_node) if name_node is not None else ""
        if n.type in _CLASS_LIKE:
            sym = self._declare(name or "default", "class", n)
        else:
            # `const A = class {}`: the class expression belongs to its variable.
            owner = self.scope.symbol
            sym = self.by_id.get(owner or "") or self._declare(name or "default", "class", n)
        self._push(sym.id, sym.id)
        heritage = next((c for c in n.named_children if c.type == "class_heritage"), None)
        if heritage is not None:
            for clause in heritage.named_children:
                if clause.type == "extends_clause":
                    value = clause.child_by_field_name("value")
                    if value is not None and value.type == "identifier":
                        base = self.resolve_name(_text(value))[0]
                        self._ref(base, "extends", value)
                        if base:
                            self.out.bases.setdefault(sym.id, []).append(base)
                    elif value is not None and value.type == "member_expression":
                        self._on_member(value, "extends")
                    elif value is not None:
                        self.visit(value)
                    for ta in clause.children_by_field_name("type_arguments"):
                        self.visit(ta)
                else:
                    self.visit(clause)
        for d in n.children_by_field_name("decorator"):
            self.visit(d)
        body = n.child_by_field_name("body")
        if body is not None:
            for m in body.named_children:
                self._visit_class_member(m, sym)
        self._pop()

    def _visit_class_member(self, m: Node, cls: Symbol) -> None:
        t = m.type
        if t in ("method_definition", "abstract_method_signature", "method_signature"):
            name_node = m.child_by_field_name("name")
            name = _text(name_node) if name_node is not None and name_node.type != "computed_property_name" else ""
            member = self._add(name, "method", m, cls.id, cls.exported) if name else None
            if member:
                member.static = _is_static(m)
            self._visit_method(m, member.id if member else cls.id, cls.id)
        elif t in ("public_field_definition", "property_signature"):
            name_node = m.child_by_field_name("name")
            name = _text(name_node) if name_node is not None and name_node.type != "computed_property_name" else ""
            value = m.child_by_field_name("value")
            # `handle = () => load()` is a function to call, like a method; any other field is data.
            kind: SymbolKind = "method" if value is not None and value.type in _FUNCTION_LIKE else "field"
            member = self._add(name, kind, m, cls.id, cls.exported) if name else None
            if member:
                member.static = _is_static(m)
            self._push(member.id if member else cls.id)
            type_node = m.child_by_field_name("type")
            if type_node is not None:
                self.visit(type_node)
            if value is not None:
                if value.type in _FUNCTION_LIKE:
                    self._visit_function_body(value)
                else:
                    self.visit(value)
            for d in m.children_by_field_name("decorator"):
                self.visit(d)
            if member and type_node is not None:
                type_name = _annotation_name(type_node)
                if type_name:
                    member.typed_as = self.resolve_type_name(type_name)
            if member and value is not None and value.type == "new_expression":
                ctor = value.child_by_field_name("constructor")
                if ctor is not None and ctor.type == "identifier":
                    member.typed_as = self.resolve_name(_text(ctor))[0]
            self._pop()
        elif t == "class_static_block":
            self._push(cls.id)
            self.visit(m)
            self._pop()
        else:
            self.visit(m)

    def _visit_method(self, m: Node, owner: str, class_id: Optional[str]) -> None:
        self._push(owner, class_id)
        for d in m.children_by_field_name("decorator"):
            self.visit(d)
        self._visit_function_body(m)
        self._pop()

    def _visit_type_decl(self, n: Node) -> None:
        name_node = n.child_by_field_name("name")
        sym = self._declare(_text(name_node), _TYPE_DECLS[n.type], n)
        if n.type == "type_alias_declaration":
            sym.typed_as = self._instance_of(n.child_by_field_name("value"))
        self._push(sym.id)
        for c in n.named_children:
            if not _same(c, name_node):
                self.visit(c)
        self._pop()

    def _instance_of(self, value: Optional[Node]) -> Optional[str]:
        """The class an alias's instances are: `type A = B` is B, `type A = InstanceType<typeof A>` the value A."""
        if value is None:
            return None
        if value.type == "type_identifier":
            return self.resolve_type_name(_text(value))
        if value.type == "generic_type" and _text(value.child_by_field_name("name")) == "InstanceType":
            args = next((c for c in value.named_children if c.type == "type_arguments"), None)
            query = next((c for c in args.named_children), None) if args is not None else None
            target = next((c for c in query.named_children), None) if query is not None and query.type == "type_query" else None
            if target is not None and target.type == "identifier":
                return self.resolve_name(_text(target))[0]
        return None

    def _note_request(self, n: Node, kind: RefKind) -> None:
        """`fetch("/api/x", {method})`, `x.fetch(...)`, `new URL("/api/x", base)`, `api.post("/x")`: a same-origin request."""
        fn = n.child_by_field_name("function") if kind == "call" else n.child_by_field_name("constructor")
        args = n.child_by_field_name("arguments")
        if fn is None or args is None:
            return
        first = next((a for a in args.named_children), None)
        name = _text(fn) if fn.type == "identifier" else _text(fn.child_by_field_name("property")) if fn.type == "member_expression" else ""
        method: Optional[str] = None
        if kind == "instantiate":
            if name != "URL":
                return
        elif name == "fetch":
            second = args.named_children[1] if len(args.named_children) > 1 else None
            method = _literal_method(second)
        elif fn.type == "member_expression" and name in HTTP_METHODS:
            method = name.upper()
        else:
            return
        path = _path_text(first)
        if path is None and method is None:
            return
        if path is None and name != "fetch":
            return
        self.out.requests.append(HttpRequest(source=self.scope.symbol or self.rel, line=n.start_point[0] + 1, method=method, path=path))

    def _visit_call(self, n: Node, kind: RefKind) -> None:
        self._note_request(n, kind)
        fn = n.child_by_field_name("function") if kind == "call" else n.child_by_field_name("constructor")
        if fn is not None:
            if fn.type == "identifier":
                self._ref(self.resolve_name(_text(fn))[0], kind, fn)
            elif fn.type == "member_expression":
                self._on_member(fn, kind)
            elif fn.type == "super":
                # `super(…)` constructs the base class.
                base = next(iter(self.out.bases.get(self.scope.class_id or "", [])), None)
                self._ref(base, "instantiate", fn)
            else:
                self.visit(fn)
        for c in n.named_children:
            if not _same(c, fn):
                self.visit(c)

    def _visit_write(self, left: Node) -> None:
        if left.type == "identifier":
            sid, _ = self.resolve_name(_text(left))
            self._ref(sid, "write", left)
        elif left.type == "member_expression":
            self._on_member(left, "write")
        elif left.type == "subscript_expression":
            obj = left.child_by_field_name("object")
            if obj is not None:
                self._visit_write(obj) if obj.type in ("identifier", "member_expression") else self.visit(obj)
            idx = left.child_by_field_name("index")
            if idx is not None:
                self.visit(idx)
        else:
            self.visit(left)


def _is_static(member: Node) -> bool:
    return any(c.type == "static" for c in member.children)


def _import_spec(call: Node) -> Optional[str]:
    """The module of `import("./m")`; None for any other call."""
    fn = call.child_by_field_name("function")
    args = call.child_by_field_name("arguments")
    if fn is None or fn.type != "import" or args is None:
        return None
    return _string_value(next((a for a in args.named_children), None))


def _in_typeof(n: Node) -> bool:
    p = n.parent
    while p is not None and p.type not in ("program", "statement_block", "type_annotation", "type_arguments"):
        if p.type == "type_query":
            return True
        p = p.parent
    return False


def _type_parameter_bound(n: Node) -> bool:
    """A type name that a generic parameter (`<Row>`) declares or binds: not a reference to an outer type."""
    name = _text(n)
    if n.parent is not None and n.parent.type == "type_parameter" and _same(n.parent.child_by_field_name("name"), n):
        return True
    p = n.parent
    while p is not None:
        params = p.child_by_field_name("type_parameters")
        if params is not None and any(_text(tp.child_by_field_name("name")) == name for tp in params.named_children):
            return True
        if p.type == "statement_block" and any(
            c.type in _TYPE_DECLS and _text(c.child_by_field_name("name")) == name for c in p.named_children
        ):
            return False  # a nearer `type A` in this block binds the name before any outer generic
        p = p.parent
    return False


_NAME_NODES = frozenset({"identifier", "property_identifier", "type_identifier", "private_property_identifier", "shorthand_property_identifier_pattern"})


def _name_node(node: Node, name: str) -> Node:
    """A declaration's name: its `name` or `key` field, else the first identifier spelled `name` in it, else the declaration."""
    for field_name in ("name", "key"):
        named = node.child_by_field_name(field_name)
        if named is not None and _text(named) == name:
            return named
    stack = [node]
    while stack:
        n = stack.pop(0)
        if n.type in _NAME_NODES and _text(n) == name:
            return n
        stack.extend(n.named_children)
    return node


def _same(a: Optional[Node], b: Optional[Node]) -> bool:
    """tree-sitter hands out a new Node object on every access, so identity is by node id."""
    return a is not None and b is not None and a.id == b.id


def _path_text(node: Optional[Node]) -> Optional[str]:
    """A same-origin request path from a string or template literal, `${…}` as `*`; None otherwise."""
    if node is None:
        return None
    if node.type == "string":
        raw = _text(node)
        text = raw[1:-1] if len(raw) >= 2 else ""
    elif node.type == "template_string":
        parts: List[str] = []
        for c in node.children:
            if c.type == "string_fragment":
                parts.append(_text(c))
            elif c.type == "template_substitution":
                parts.append("*")
        text = "".join(parts)
    else:
        return None
    if not text.startswith("/") or text.startswith("//"):
        return None
    return text.split("?", 1)[0].split("#", 1)[0]


def _literal_method(options: Optional[Node]) -> Optional[str]:
    """The `method: "POST"` of a fetch options object literal, upper case; None when absent or not literal."""
    if options is None or options.type != "object":
        return None
    for prop in options.named_children:
        if prop.type == "pair" and _text(prop.child_by_field_name("key")).strip("\"'") == "method":
            value = prop.child_by_field_name("value")
            if value is not None and value.type in ("string", "template_string") and "${" not in _text(value):
                return _text(value)[1:-1].upper()
            return None
    return None


def _annotation_name(type_node: Optional[Node]) -> Optional[str]:
    """`: Store` → "Store"; anything else (unions, generics, object types) is not an instance type."""
    if type_node is None:
        return None
    inner = next((c for c in type_node.named_children), None) if type_node.type == "type_annotation" else type_node
    if inner is not None and inner.type == "type_identifier":
        return _text(inner)
    return None


_NEW = "new "  # a `_declared_type` from a `new` initializer: the constructor, a value


def _declared_type(declarator: Node) -> Optional[str]:
    """A variable's class, from `x: Store` or `x = new Store()`."""
    name = _annotation_name(declarator.child_by_field_name("type"))
    if name:
        return name
    value = declarator.child_by_field_name("value")
    if value is not None and value.type == "new_expression":
        ctor = value.child_by_field_name("constructor")
        if ctor is not None and ctor.type == "identifier":
            return _NEW + _text(ctor)
    return None


def extract_ts(root: Path, files: List[Path]) -> Tuple[List[FileSymbols], TsProgram]:
    """Symbols and references of every TS/JS file under root, before cross-file member resolution."""
    program = TsProgram(root, files)
    rel_of: Dict[Path, str] = {}
    for f in program.infos:
        try:
            rel_of[f] = f.relative_to(root).as_posix()
        except ValueError:
            continue
    out: List[FileSymbols] = []
    for f, info in program.infos.items():
        rel = rel_of.get(f)
        if rel is None:
            continue
        out.append(TsFileExtractor(program, f, rel, info, rel_of).run())
    return out, program
