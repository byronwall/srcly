"""
Python symbols and references, by name, from tree-sitter: the same contract as
the TypeScript extractor.

A class's methods see the class only through ``self``, ``cls``, ``super()``
or the class name (Python scoping), so a class scope resolves names only
while the walk is directly in the class body. Fields come from class-body
assignments and from ``self.<name> = …`` in any method, alone or unpacked
(``self.a, self.b = …``). A function-local import binds names for that function
alone. Module attribute chains (``pkg.sub.func``) descend to the deepest module
the index knows and take the next part as the member, through a package's
re-exports to the module that defines it.
"""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

from tree_sitter import Node, Parser

from app.services.deps.python_deps import _PY, PyFileInfo, PyModuleIndex, _is_type_checking, _text, parse_py_file
from app.services.symbols.model import HTTP_METHODS, OUTSIDE, ROUTER_CLASSES, FileSymbols, PendingMember, RefKind, Reference, Symbol, SymbolKind


@dataclass
class _Binding:
    """A local name bound by an import: a module (file id) or a symbol of a module."""

    file: Optional[str]  # repo-relative id of the target module; None for one outside the index (`import pytest`)
    symbol: Optional[str]  # declared name in it; None for the module itself
    dotted: str = ""  # the module's dotted name, for deeper chains


@dataclass
class _Scope:
    symbol: Optional[str]
    class_id: Optional[str]
    is_class: bool = False
    # What each parameter and local holds, as a path (`_path`), or None.
    locals: Dict[str, Optional[str]] = field(default_factory=dict)
    # The locals that also hold something else than `locals` says: the other paths, None for one that is not known.
    mixed: Dict[str, List[Optional[str]]] = field(default_factory=dict)
    named: Dict[str, str] = field(default_factory=dict)
    bindings: Dict[str, _Binding] = field(default_factory=dict)
    globals: Set[str] = field(default_factory=set)
    # In a method: the parameter that stands for the instance or the class.
    receiver_param: Optional[str] = None
    # Every name the function binds that `locals` can lack, known before its nested functions are read: they run after it.
    hides: Set[str] = field(default_factory=set)


class PyProgram:
    """Every Python file of a root parsed once, with module resolution and `__init__` passing."""

    def __init__(self, root: Path, files: List[Path]):
        self.root = root
        self.files = files
        self.index = PyModuleIndex(root, files)
        self.scripts: Dict[Path, "PyProgram"] = {}
        self.infos: Dict[Path, PyFileInfo] = {}
        for f in files:
            try:
                # A path with no dotted name (`my-scripts/run.py`): nothing can import it, but it can import.
                self.infos[f] = parse_py_file(f, self.index.name_of.get(f, ""))
            except Exception as e:  # pragma: no cover
                import sys

                print(f"[symbols] failed to parse {f}: {e}", file=sys.stderr)
        self.defined: Dict[Path, Set[str]] = {f: {d.name for d in i.declarations} for f, i in self.infos.items()}
        self.listed: Dict[Path, Optional[Set[str]]] = {}
        # Every dotted name that an import says is a module, for the modules outside the index.
        self.modules = {m.rsplit(".", i)[0] for m in {imp.module for info in self.infos.values() for imp in info.imports} for i in range(m.count(".") + 1)}
        # The names of the files and of the folders around them: an import of one of these can be the project's own.
        self.own_names = {name for f in self.infos for name in (*f.parts, f.stem)}
        self.rel_of: Dict[Path, str] = {}
        for f in self.infos:
            try:
                self.rel_of[f] = f.relative_to(root).as_posix()
            except ValueError:
                continue

    def seen_by(self, file: Path) -> "PyProgram":
        """The program as a file imports from it: a script with no module name also finds the modules beside it."""
        if file in self.index.name_of:
            return self
        if file.parent not in self.scripts:
            own = self.scripts[file.parent] = copy(self)
            own.index = self.index.beside(file.parent, self.files)
        return self.scripts[file.parent]

    def find_definer(self, file: Path, name: str, depth: int = 0) -> Tuple[Path, str]:
        """Pass a name through the modules that only import it, most often a package's `__init__`, to the one that defines it ("" = a submodule)."""
        info = self.infos.get(file)
        if info is None or depth > 10 or name in self.defined.get(file, set()):
            return file, name
        src = info.imported_names.get(name)
        if src is None:
            found = self._sources(file, name, {})
            return next(iter(found)) if len(found) == 1 else (file, name)
        return self.imported(*src, file, depth) or (file, name)

    def imported(self, module: str, name: str, importer: Optional[Path] = None, depth: int = 0) -> Optional[Tuple[Path, str]]:
        """
        What `from module import name` gives ("" = a submodule). `from .jsonify import jsonify` in a package's
        `__init__` makes the name the function: the submodule has it only when nothing in `__init__` binds it.
        """
        sub, base = self.index.resolve(f"{module}.{name}"), self.index.resolve(module)
        if base is None or base == importer:
            return (sub, "") if sub is not None else None
        found = self.find_definer(base, name, depth + 1)
        return found if sub is None or self._is_bound(found) else (sub, "")

    def _is_bound(self, place: Tuple[Path, str]) -> bool:
        return place[1] == "" or place[1] in self.defined.get(place[0], set())

    def _sources(self, file: Path, name: str, seen: Dict[Tuple[Path, str], Set[Tuple[Path, str]]]) -> Set[Tuple[Path, str]]:
        """
        Every place a module can have a name from, through its imports and star imports ("" = a submodule).
        One place is an answer. With more, which one wins depends on what runs, so there is none.
        """
        if name in self.defined.get(file, set()):
            return {(file, name)}
        if (file, name) in seen:  # a second path to a module, or a cycle
            return seen[file, name]
        found = seen[file, name] = set()
        info = self.infos.get(file)
        if info is None:
            return found
        if name in info.imported_names:
            mod, orig = info.imported_names[name]
            sub, target = self.index.resolve(f"{mod}.{orig}"), self.index.resolve(mod)
            again = (target, orig) in seen
            through = self._sources(target, orig, seen) if target is not None else set()
            if sub is not None:  # as in `imported`
                found |= {p for p in through if self._is_bound(p)} or {(sub, "")}
            elif target is None:
                found.add((Path(mod), orig))  # a library's
            else:
                found |= through or (set() if again else {(target, orig)})
            return found
        for imp in info.imports:
            if not imp.star:
                continue
            target = self.index.resolve(imp.module)
            if target is None:
                found.add((Path(imp.module), name))  # a library's star can hold any name
                continue
            listed = self._listed(target)
            hidden = name.startswith("_") if listed is None else bool(listed) and name not in listed
            through = set() if hidden else self._sources(target, name, seen)
            found |= through
            if through and listed == set():
                found.add((target, "__all__"))  # a computed `__all__` can leave the name out
        return found

    def _listed(self, file: Path) -> Optional[Set[str]]:
        """The names in a module's `__all__`: None without one, empty when it is not one plain list."""
        if file not in self.listed:
            root = self.infos[file].tree_root if file in self.infos else None
            lists = [n for n in root.named_children if b"__all__" in (n.text or b"")] if root is not None else []
            names: Optional[Set[str]] = set() if lists else None
            if len(lists) == 1 and (a := next(iter(lists[0].named_children), None)) is not None and a.type == "assignment":
                value = a.child_by_field_name("right")
                if _text(a.child_by_field_name("left")) == "__all__" and value is not None and value.type in ("list", "tuple"):
                    items = [_string_text(c) for c in value.named_children if c.type != "comment"]
                    names = {i for i in items if i} if all(items) else set()
            self.listed[file] = names
        return self.listed[file]

    def bind_from(self, module: str, name: str) -> Optional[_Binding]:
        """`from module import name`."""
        found = self.imported(module, name)
        if found is None:
            # `from sqlalchemy import orm` is a module when a file has `from sqlalchemy.orm import Session`;
            # `from flask import session` can be an object of a class in the index.
            return _Binding(None, None, f"{module}.{name}") if f"{module}.{name}" in self.modules else None
        f, sym = found
        if f not in self.rel_of:
            return None
        if sym == "":
            dotted = f"{module}.{name}"
            return _Binding(self.rel_of[f], None, dotted if self.index.resolve(dotted) == f else self.index.name_of.get(f, ""))
        return _Binding(self.rel_of[f], sym, self.index.name_of.get(f, ""))

    def bind_module(self, dotted: str) -> _Binding:
        """`import a.b.c` binds `a`; `import a.b.c as x` binds x to a.b.c."""
        f = self.index.resolve(dotted)
        return _Binding(self.rel_of.get(f) if f is not None else None, None, dotted)


class PyFileExtractor:
    def __init__(self, program: PyProgram, path: Path, rel: str, info: PyFileInfo):
        self.program = program
        self.path = path
        self.rel = rel
        self.info = info
        self.module = info.module
        self.package = info.module if info.is_package else info.module.rpartition(".")[0]
        self.out = FileSymbols(file=rel)
        self.top: Dict[str, str] = {}
        self.by_id: Dict[str, Symbol] = {}
        self.held: Dict[Tuple[str, str], Optional[str]] = {}  # (symbol id, what `_agree` sets) → the path so far
        self.annotated: Set[str] = set()  # the variables and fields whose annotation says what they hold
        self.scopes: List[_Scope] = [_Scope(symbol=rel, class_id=None)]

    # ---- scopes ----

    @property
    def scope(self) -> _Scope:
        return self.scopes[-1]

    def _push(self, symbol: Optional[str], class_id: Optional[str] = None, is_class: bool = False) -> _Scope:
        s = _Scope(
            symbol=symbol if symbol is not None else self.scope.symbol,
            class_id=class_id if class_id is not None else self.scope.class_id,
            is_class=is_class,
        )
        self.scopes.append(s)
        return s

    def _pop(self) -> None:
        self.scopes.pop()

    def _binding_id(self, b: _Binding) -> Optional[str]:
        return b.file if b.symbol is None or b.file is None else f"{b.file}#{b.symbol}"

    def _lookup(self, name: str) -> Tuple[Optional[str], Optional[str], Optional[_Binding]]:
        """(symbol id, the path of what a local holds, module binding) for a bare name."""
        innermost = True
        for s in reversed(self.scopes):
            if s.is_class and not innermost:
                continue  # a method does not see its class body's names
            innermost = False
            if name in s.globals:
                break
            if name in s.named:
                return s.named[name], None, None
            b = s.bindings.get(name)
            # `try: import yaml` / `except ImportError: yaml = None`: the name is this file's too.
            if b is not None and (b.file is not None or not (name in s.locals or (s is self.scopes[0] and name in self.top))):
                return self._binding_id(b), None, b
            if name in s.locals:
                return None, s.locals[name], None
        if name in self.top:
            return self.top[name], None, None
        b = self.scopes[0].bindings.get(name)
        if b is not None:
            return self._binding_id(b), None, b
        return None, None, None

    def _receiver_class(self, name: str) -> Optional[str]:
        """The class whose instance (or itself) ``name`` is: the first parameter of the method here, or of one around this function."""
        for s in reversed(self.scopes):
            if s.receiver_param == name:
                return s.class_id
            if s.is_class and s is not self.scope:
                continue  # a method does not see its class body's names
            if name in s.locals or name in s.named or name in s.hides:
                return None
        return None

    def resolve_name(self, name: str) -> Optional[str]:
        return self._lookup(name)[0]

    # ---- symbols ----

    def _add(self, name: str, kind: SymbolKind, node: Node, container: Optional[str], exported: bool) -> Symbol:
        sid = f"{self.rel}#{name}" if container is None or container == self.rel else f"{container}.{name}"
        existing = self.by_id.get(sid)
        if existing is not None:
            existing.end_line = max(existing.end_line, node.end_point[0] + 1)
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
            language="py",
        )
        self.by_id[sid] = sym
        self.out.symbols.append(sym)
        if container is not None and container != self.rel and container in self.by_id:
            self.by_id[container].members[name] = sid
        return sym

    def _declare(self, name: str, kind: SymbolKind, node: Node) -> Symbol:
        at_top = len(self.scopes) == 1
        container = None if at_top else self.scope.symbol
        exported = not name.startswith("_") if at_top else self._container_exported()
        sym = self._add(name, kind, node, container, exported)
        if at_top:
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

    def _member(self, receiver: Optional[str], member: str, kind: RefKind, node: Node, note: str = "", through: Tuple[str, ...] = ()) -> None:
        if not member:
            return
        self.out.pending.append(
            PendingMember(source=self.scope.symbol or self.rel, file=self.rel, line=node.start_point[0] + 1, kind=kind, member=member, receiver=receiver, receiver_note=note, through=through)
        )

    def _chain(self, n: Node) -> Optional[List[Node]]:
        """`a.b.c` as [a, b, c] when rooted at an identifier (or `self`, `super()`); None otherwise."""
        if n.type == "dotted_name":  # `case Status.OPEN:`
            return n.named_children
        parts: List[Node] = []
        cur = n
        while cur.type == "attribute":
            attr = cur.child_by_field_name("attribute")
            obj = cur.child_by_field_name("object")
            if attr is None or obj is None:
                return None
            parts.append(attr)
            cur = obj
        if cur.type == "identifier" or (cur.type == "call" and _is_super(cur)):
            parts.append(cur)
            return list(reversed(parts))
        return None

    def _on_attribute(self, n: Node, kind: RefKind) -> None:
        chain = self._chain(n)
        if chain is None:
            obj: Optional[Node] = n
            called: List[str] = []
            while obj is not None and obj.type == "attribute":
                called.insert(0, _text(obj.child_by_field_name("attribute")))
                obj = obj.child_by_field_name("object")
            if obj is not None:
                self.visit(obj)
            receiver = self._named(_path(obj))
            for i, name in enumerate(called):
                self._member(receiver, name, kind if i == len(called) - 1 else "read", n, "expression", tuple(called[:i]))
            return
        head, members = chain[0], chain[1:]
        if head.type == "call":  # super().x
            receiver, note = self.scope.class_id, "super"
            self._emit_chain(receiver, note, members, kind, n)
            return
        name = _text(head)
        cls = self._receiver_class(name)
        if cls is not None:
            self._emit_chain(cls, "this", members, kind, n)
            return
        sid, held, binding = self._lookup(name)
        if binding is not None and binding.symbol is None:
            file_id, names = self._in_module(binding, [_text(m) for m in members])
            if file_id is not None:
                self._emit_chain(file_id, "", members[len(members) - len(names) :], kind, n, names)
            return  # a name of a module outside the index is no member of a class in it
        if sid is not None:
            self._emit_chain(sid, "", members, kind, n)
            return
        if held:
            others = self._others(name)
            paths = [self._named(path) for path in (held, *others)]
            self._emit_chain("|".join(p for p in paths if p) if all(paths) else paths[0], "mixed" if others else "expression", members, kind, n)
            return
        self._emit_chain(None, "local", members, kind, n)

    def _in_module(self, module: _Binding, names: List[str]) -> Tuple[Optional[str], List[str]]:
        """
        The module that `names`, a dotted name in `module`, leads to (None: one outside the index) and the names
        left for it to resolve: the deepest submodule, then through a package's re-exports to the next one's module.
        """
        for i in range(len(names), 0, -1):
            dotted = ".".join([module.dotted, *names[:i]])
            hit = self.program.index.resolve(dotted)
            if hit is not None and hit in self.program.rel_of:
                found = self.program.bind_from(dotted.rpartition(".")[0], names[i - 1])
                if found is not None and found.symbol is not None:
                    continue  # the package binds the submodule's name to something else
                module, names = _Binding(self.program.rel_of[hit], None, dotted), names[i:]
                break
        found = self.program.bind_from(module.dotted, names[0]) if module.file is not None and names else None
        if found is None:
            return module.file, names
        if found.symbol is None:
            return self._in_module(found, names[1:])
        return found.file, [found.symbol, *names[1:]]

    def _emit_chain(self, receiver: Optional[str], note: str, members: List[Node], kind: RefKind, n: Node, names: Optional[List[str]] = None) -> None:
        """
        The first member is resolved on the receiver; anything deeper on the fields' annotations, else by name only.
        `names`: what the members are called where they are defined (`from .a import f as g` in a package).
        """
        if not members:
            if receiver is not None and note == "":
                self._ref(receiver, kind, n)
            return
        called = tuple(names or (_text(m) for m in members))
        for i, m in enumerate(members):
            self._member(receiver, called[i], kind if i == len(members) - 1 else "read", m, note, called[:i])

    # ---- the walk ----

    def run(self) -> FileSymbols:
        root = self.info.tree_root
        if root is None:
            return self.out
        module = Symbol(id=self.rel, name=self.path.name, kind="module", file=self.rel, line=1, end_line=root.end_point[0] + 1, exported=True, language="py")
        self.by_id[self.rel] = module
        self.out.symbols.append(module)
        self._predeclare(root, self.scopes[0])
        for stmt in root.named_children:
            self.visit(stmt)
        return self.out

    def _predeclare(self, block: Node, scope: _Scope) -> None:
        """Top-level declarations and imports first, so forward references resolve."""
        for stmt in _top_statements(block):
            if stmt.type in ("import_statement", "import_from_statement"):
                self._bind_import(stmt, scope)
                continue
            t = stmt
            if stmt.type == "decorated_definition":
                t = stmt.child_by_field_name("definition") or stmt
            if t.type == "function_definition":
                self._declare(_text(t.child_by_field_name("name")), "function", stmt)
            elif t.type == "class_definition":
                self._declare(_text(t.child_by_field_name("name")), "class", stmt)
            elif stmt.type == "expression_statement":
                for a in stmt.named_children:
                    if a.type == "assignment":
                        for name_node in _assignment_targets(a.child_by_field_name("left")):
                            self._declare(_text(name_node), "variable", a)

    def _named(self, path: Optional[str], seen: Tuple[str, ...] = ()) -> Optional[str]:
        """What a path of this file (`_path`) leads to, as a path from a symbol or module id: `item.parse.()` → `app/m.py#Item.().parse.()`."""
        if path is None:
            return None
        head, *rest = path.split(".")
        cls = self._receiver_class(head)
        if cls is not None:
            return ".".join([cls, *rest]) if head == "cls" or rest[:1] != ["()"] else None  # `self()` is no instance of the class
        sid, held, binding = self._lookup(head)
        if held is not None and head not in seen and not self._others(head):
            sid = self._named(held, (*seen, head))
        if sid is not None and rest and binding is not None and binding.symbol is None:
            sid, rest = self._in_module(binding, rest)
        if sid is None or not rest:
            return sid
        return f"{sid}{'.' if '#' in sid else '#'}{'.'.join(rest)}"

    def _is_library(self, dotted: str) -> bool:
        """
        Whether an annotation names a class that this file imports from outside the index. A type parameter, such as `T`,
        can be any class. So can a class of a module that is found only at run time, as pytest finds the files beside a test.
        """
        head, _, _ = dotted.partition(".")
        binding = self._lookup(head)[2]
        module = self.info.imported_names[head][0] if head in self.info.imported_names else binding.dotted if binding is not None else ""
        return module != "" and module.partition(".")[0] not in self.program.own_names and dotted.rpartition(".")[2] not in _ANY_CLASS

    def _others(self, name: str) -> List[Optional[str]]:
        return next((s.mixed.get(name, []) for s in reversed(self.scopes) if name in s.locals), [])

    def _agree(self, sym: Symbol, what: str, path: Optional[str]) -> None:
        """Set `typed_as`, `returns` or `awaited` of a symbol: the path that everything which says it agrees on."""
        if self.held.setdefault((sym.id, what), path) != path:
            path = self.held[sym.id, what] = None
        setattr(sym, what, path)

    def _note_held(self, target: Node, n: Node) -> None:
        """What the assignment `n` says that a module variable or a field holds: its annotation, else what every value of it agrees on."""
        sym: Optional[Symbol] = None
        if target.type == "identifier" and (len(self.scopes) == 1 or self.scope.is_class):
            sym = self.by_id.get((self.top if len(self.scopes) == 1 else self.scope.named).get(_text(target), ""))
        elif target.type == "attribute":
            cls = self.by_id.get(self._receiver_class(_text(target.child_by_field_name("object"))) or "")
            sym = self.by_id.get(cls.members.get(_text(target.child_by_field_name("attribute")), "")) if cls is not None else None
        if sym is None or sym.kind not in ("variable", "field"):
            return
        said, value = self._named(_annotated(n.child_by_field_name("type"))), n.child_by_field_name("right")
        if said is not None:
            self.annotated.add(sym.id)
            sym.typed_as = said
        elif sym.id not in self.annotated and value is not None and value.type != "none":
            self._agree(sym, "typed_as", self._named(_path(value)) if target == n.child_by_field_name("left") else None)

    def _bind_import(self, stmt: Node, scope: _Scope) -> None:
        if stmt.type == "import_statement":
            for c in stmt.children_by_field_name("name"):
                if c.type == "aliased_import":
                    dotted = _text(c.child_by_field_name("name"))
                    local = _text(c.child_by_field_name("alias"))
                else:
                    local = dotted = _text(c).split(".")[0]
                b = self.program.bind_module(dotted)
                if b.file is not None or local not in scope.bindings:
                    scope.bindings[local] = b
            return
        mod_node = stmt.child_by_field_name("module_name")
        if mod_node is None:
            return
        module = self._absolute(mod_node) if mod_node.type == "relative_import" else _text(mod_node)
        for c in stmt.children_by_field_name("name"):
            if c.type == "aliased_import":
                name = _text(c.child_by_field_name("name"))
                local = _text(c.child_by_field_name("alias"))
            else:
                name = local = _text(c)
            b = self.program.bind_from(module, name)
            if b is not None and (b.file is not None or local not in scope.bindings):
                scope.bindings[local] = b

    def _absolute(self, rel_node: Node) -> str:
        prefix = next((c for c in rel_node.children if c.type == "import_prefix"), None)
        dots = len(_text(prefix))
        rest = next((c for c in rel_node.children if c.type == "dotted_name"), None)
        base_parts = self.package.split(".") if self.package else []
        if dots > 1:
            base_parts = base_parts[: len(base_parts) - (dots - 1)] if dots - 1 <= len(base_parts) else []
        base = ".".join(base_parts)
        tail = _text(rest)
        return ".".join(p for p in (base, tail) if p)

    def visit(self, n: Node) -> None:
        t = n.type
        if t in ("import_statement", "import_from_statement"):
            if len(self.scopes) > 1:
                self._bind_import(n, self.scope)
            return
        if t == "comment":
            return
        if t == "decorated_definition":
            definition = n.child_by_field_name("definition")
            if definition is None:
                return
            self._visit_definition(definition, decorators=[c for c in n.named_children if c.type == "decorator"])
            return
        if t in ("function_definition", "class_definition"):
            self._visit_definition(n, decorators=[])
            return
        if t == "global_statement":
            for c in n.named_children:
                self.scope.globals.add(_text(c))
                self.scope.locals.pop(_text(c), None)
            return
        if t == "nonlocal_statement":
            for c in n.named_children:
                self.scope.locals.pop(_text(c), None)
            return
        if t == "attribute":
            self._on_attribute(n, "read")
            return
        if t == "dotted_name" and n.named_child_count > 1:
            self.visit(n.named_children[0])
            self._on_attribute(n, "read")
            return
        if t == "call":
            self._visit_call(n)
            return
        if t in ("assignment", "augmented_assignment"):
            self._visit_assignment(n)
            return
        if t == "keyword_argument":
            value = n.child_by_field_name("value")
            if value is not None:
                self.visit(value)
            return
        if t == "type":
            self._visit_type(n)
            return
        if t == "lambda":
            self._push(None)
            params = n.child_by_field_name("parameters")
            if params is not None:
                for name in _parameter_names(params):
                    self.scope.locals[name] = None
            body = n.child_by_field_name("body")
            if body is not None:
                self.scope.hides.update(_bound_names(body))
                self.visit(body)
            self._pop()
            return
        if t == "identifier":
            self._ref(self.resolve_name(_text(n)), "read", n)
            return
        for c in n.named_children:
            self.visit(c)

    def _visit_type(self, n: Node) -> None:
        """An annotation: every identifier in it names a type; a string annotation names one by its text."""
        stack = list(n.named_children)
        while stack:
            node = stack.pop()
            if node.type == "identifier":
                self._ref(self.resolve_name(_text(node)), "type", node)
            elif node.type == "attribute":
                self._on_attribute(node, "type")
            elif node.type == "string":
                text = _text(node).strip("\"'")
                if text.isidentifier():
                    self._ref(self.resolve_name(text), "type", node)
                elif "." in text and all(p.isidentifier() for p in text.split(".")):
                    head, *names = text.split(".")
                    sid, _t, binding = self._lookup(head)
                    if binding is not None and binding.symbol is None:
                        sid, names = self._in_module(binding, names)
                    if sid is not None and names:
                        self._member(sid, names[0], "type", node)
            else:
                stack.extend(node.named_children)

    def _visit_call(self, n: Node) -> None:
        if len(self.scopes) == 1:
            self._note_include(n)
        fn = n.child_by_field_name("function")
        if fn is not None:
            if fn.type == "identifier":
                sid = self.resolve_name(_text(fn))
                kind: RefKind = "instantiate" if sid is not None and self._is_class(sid) else "call"
                self._ref(sid, kind, fn)
            elif fn.type == "attribute":
                self._on_attribute(fn, "call")
            elif not _is_super(n):
                self.visit(fn)
        args = n.child_by_field_name("arguments")
        if args is not None:
            self.visit(args)

    def _is_class(self, sid: str) -> bool:
        s = self.by_id.get(sid)
        if s is not None:
            return s.kind == "class"
        # An imported class is not known yet: the index settles `instantiate` vs `call` later.
        return False

    def _visit_assignment(self, n: Node) -> None:
        left = n.child_by_field_name("left")
        right = n.child_by_field_name("right")
        type_node = n.child_by_field_name("type")
        if left is not None:
            self._visit_write_target(left)
            if n.type == "assignment":
                for target in _unpacked(left):
                    self._note_held(target, n)
        # A declaration's initializer belongs to the variable or field it declares.
        owner: Optional[str] = None
        if left is not None and left.type == "identifier" and n.type == "assignment":
            name = _text(left)
            if len(self.scopes) == 1:
                owner = self.top.get(name)
            elif self.scope.is_class:
                owner = self.scope.named.get(name)
        if owner is not None and len(self.scopes) == 1 and right is not None:
            self._note_router(owner, right)
        if owner is not None:
            self._push(owner)
        if type_node is not None:
            self._visit_type(type_node)
        if right is not None:
            self.visit(right)
        if owner is not None:
            self._pop()

    def _note_router(self, owner: str, value: Node) -> None:
        """`router = APIRouter(prefix="/api")`, `app = FastAPI()`, `bp = Blueprint("x", __name__, url_prefix="/x")`."""
        if value.type != "call":
            return
        fn = value.child_by_field_name("function")
        callee = _text(fn.child_by_field_name("attribute") if fn is not None and fn.type == "attribute" else fn)
        if callee not in ROUTER_CLASSES:
            return
        prefix = ""
        args = value.child_by_field_name("arguments")
        for kw in args.named_children if args is not None else []:
            if kw.type == "keyword_argument" and _text(kw.child_by_field_name("name")) in ("prefix", "url_prefix"):
                prefix = _string_text(kw.child_by_field_name("value")) or ""
        self.out.routers[owner] = prefix

    def _note_include(self, n: Node) -> None:
        """`app.include_router(router, prefix="/api")`, `app.register_blueprint(bp, url_prefix="/x")`: the child mounts under the parent."""
        fn = n.child_by_field_name("function")
        if fn is None or fn.type != "attribute" or _text(fn.child_by_field_name("attribute")) not in ("include_router", "register_blueprint"):
            return
        parent_node = fn.child_by_field_name("object")
        args = n.child_by_field_name("arguments")
        if parent_node is None or parent_node.type != "identifier" or args is None:
            return
        parent = self.resolve_name(_text(parent_node))
        child_node = next((a for a in args.named_children if a.type != "keyword_argument"), None)
        child = self._router_id(child_node) if child_node is not None else None
        prefix = ""
        for kw in args.named_children:
            if kw.type == "keyword_argument" and _text(kw.child_by_field_name("name")) in ("prefix", "url_prefix"):
                prefix = _string_text(kw.child_by_field_name("value")) or ""
        if parent and child:
            self.out.includes.append((parent, child, prefix))

    def _router_id(self, node: Node) -> Optional[str]:
        """A router named bare (`router`) or through a module (`items.router`), as a symbol id."""
        return self._named(_dotted_name(node))

    def _note_route(self, inner: Node) -> bool:
        """`@router.get("/items/{id}")`, `@app.route("/x", methods=["POST"])`: the decorated function is a handler."""
        if inner.type != "call":
            return False
        fn = inner.child_by_field_name("function")
        if fn is None or fn.type != "attribute":
            return False
        verb = _text(fn.child_by_field_name("attribute"))
        if verb not in HTTP_METHODS and verb != "route":
            return False
        owner = fn.child_by_field_name("object")
        if owner is None:
            return False
        router = self._router_id(owner)
        sym = self.by_id.get(self.scope.symbol or "")
        if sym is None or sym.kind not in ("function", "method"):
            return False
        args = inner.child_by_field_name("arguments")
        path = ""
        methods = [verb.upper()] if verb != "route" else []
        for a in args.named_children if args is not None else []:
            if a.type == "keyword_argument":
                key = _text(a.child_by_field_name("name"))
                value = a.child_by_field_name("value")
                if key in ("path", "rule"):
                    path = _string_text(value) or path
                elif key == "methods" and value is not None and value.type in ("list", "tuple", "set"):
                    methods = [m.upper() for m in (_string_text(c) for c in value.named_children) if m]
            elif not path:
                path = _string_text(a) or ""
        sym.http_methods = methods or ["GET"]
        sym.http_path = path
        sym.http_router = router
        return True

    def _visit_write_target(self, target: Node) -> None:
        t = target.type
        if t == "identifier":
            name = _text(target)
            at_top = len(self.scopes) == 1
            if at_top or self.scope.is_class:
                return  # a declaration (predeclared) or a class field
            if name in self.scope.globals:
                self._ref(self.top.get(name), "write", target)
            # else a local: declared, not a reference
        elif t == "attribute":
            self._on_attribute(target, "write")
        elif t in _UNPACKED:
            for c in _unpacked(target):
                self._visit_write_target(c)
        elif t == "subscript":
            value = target.child_by_field_name("value")
            if value is not None:
                if value.type == "identifier":
                    self._ref(self.resolve_name(_text(value)), "write", value)
                elif value.type == "attribute":
                    self._on_attribute(value, "write")
                else:
                    self.visit(value)
            for c in target.children_by_field_name("subscript"):
                self.visit(c)
        else:
            self.visit(target)

    def _visit_definition(self, n: Node, decorators: List[Node]) -> Optional[str]:
        name = _text(n.child_by_field_name("name"))
        if n.type == "class_definition":
            return self._visit_class(n, name, decorators)
        in_class = self.scope.is_class
        if len(self.scopes) == 1:
            sym = self.top.get(name)
            sym_obj = self.by_id[sym] if sym else self._declare(name, "function", n)
        else:
            sym_obj = self._declare(name, "method" if in_class else "function", n)
        self._note_returns(sym_obj, n, decorators)
        is_static = any(_decorator_name(d) == "staticmethod" for d in decorators)
        scope = self._push(sym_obj.id)
        params = n.child_by_field_name("parameters")
        param_names: List[str] = []
        if params is not None:
            for p in params.named_children:
                pname, ptype = _parameter(p)
                if pname:
                    param_names.append(pname)
                    scope.locals[pname] = ptype
        if in_class and not is_static and param_names:
            scope.receiver_param = param_names[0]
        for d in decorators:
            self._visit_decorator(d)
        if params is not None:
            for p in params.named_children:
                type_node = p.child_by_field_name("type")
                if type_node is not None:
                    self._visit_type(type_node)
                value = p.child_by_field_name("value")
                if value is not None:
                    self.visit(value)
        ret = n.child_by_field_name("return_type")
        if ret is not None:
            self._visit_type(ret)
        body = n.child_by_field_name("body")
        if body is not None:
            self._collect_locals(body, scope)
            scope.hides.update(_bound_names(body))
            self._predeclare_nested(body, scope)
            for c in body.named_children:
                self.visit(c)
        self._pop()
        return sym_obj.id

    def _note_returns(self, sym: Symbol, n: Node, decorators: List[Node]) -> None:
        """What a call of a function gives (for `async def`, an awaited one), or a read of a property: what every definition says, and unknown for another decorator."""
        names = {_decorator_name(d).rpartition(".")[2] for d in decorators}
        if names & {"setter", "deleter"}:
            return
        said = _annotated(n.child_by_field_name("return_type"))
        path = "Self" if said in ("Self.()", "typing.Self.()") else self._named(said)
        if path is None and said is not None and self._is_library(said.removesuffix(".()")):
            path = OUTSIDE.id
        what = "typed_as" if names & {"property", "cached_property"} else "awaited" if n.children[0].type == "async" else "returns"
        self._agree(sym, what, path if names <= {"cache", "lru_cache", "classmethod", "staticmethod", "property", "cached_property"} else None)

    def _predeclare_nested(self, body: Node, scope: _Scope) -> None:
        for stmt in _top_statements(body):
            t = stmt.child_by_field_name("definition") if stmt.type == "decorated_definition" else stmt
            if t is not None and t.type in ("function_definition", "class_definition"):
                scope.locals.pop(_text(t.child_by_field_name("name")), None)

    def _visit_decorator(self, d: Node) -> None:
        inner = next((c for c in d.named_children), None)
        if inner is None:
            return
        if self._note_route(inner):
            # The router is read by the decorator; the handler is called by the framework, not by the router.
            fn = inner.child_by_field_name("function")
            owner = fn.child_by_field_name("object") if fn is not None else None
            if owner is not None and owner.type == "identifier":
                self._ref(self.resolve_name(_text(owner)), "read", owner)
            args = inner.child_by_field_name("arguments")
            if args is not None:
                self.visit(args)
            return
        if inner.type == "identifier":
            self._ref(self.resolve_name(_text(inner)), "call", inner)
        elif inner.type == "attribute":
            chain = self._chain(inner)
            # `@total.setter` names the property itself; `@app.get(...)` is a call on app.
            if chain and len(chain) == 2 and _text(chain[1]) in ("setter", "getter", "deleter"):
                return
            self._on_attribute(inner, "call")
        else:
            self.visit(inner)

    def _visit_class(self, n: Node, name: str, decorators: List[Node]) -> str:
        if len(self.scopes) == 1:
            sid = self.top.get(name)
            sym = self.by_id[sid] if sid else self._declare(name, "class", n)
        else:
            sym = self._declare(name, "class", n)
        self._push(sym.id, sym.id)
        for d in decorators:
            self._visit_decorator(d)
        supers = n.child_by_field_name("superclasses")
        if supers is not None:
            for base in supers.named_children:
                while base.type == "subscript":  # `Base[T]`: the class is Base; its type arguments are read
                    for arg in base.children_by_field_name("subscript"):
                        self.visit(arg)
                    base = base.child_by_field_name("value")
                if base.type == "identifier":
                    bid = self.resolve_name(_text(base))
                    self._ref(bid, "extends", base)
                    if bid:
                        self.out.bases.setdefault(sym.id, []).append(bid)
                elif base.type == "attribute":
                    self._on_attribute(base, "extends")
                elif base.type == "keyword_argument":
                    v = base.child_by_field_name("value")
                    if v is not None:
                        self.visit(v)
                else:  # an expression that makes the class: `make_base(Key)`
                    self.visit(base)
        self._pop()
        body = n.child_by_field_name("body")
        if body is None:
            return sym.id
        scope = self._push(sym.id, sym.id, is_class=True)
        # Fields: class-body assignments, then `self.x = …` anywhere in a method.
        stubs: Dict[str, bool] = {}  # member id → whether every declaration of it is for the type checker only
        for stmt in _top_statements(body):
            checked_only = _for_type_checker(stmt)
            if stmt.type == "expression_statement":
                for a in stmt.named_children:
                    if a.type == "assignment":
                        for target in _assignment_targets(a.child_by_field_name("left")):
                            f = self._add(_text(target), "field", a, sym.id, sym.exported)
                            stubs[f.id] = checked_only and stubs.get(f.id, True)
                            scope.named[f.name] = f.id
            t = stmt.child_by_field_name("definition") if stmt.type == "decorated_definition" else stmt
            if t is not None and t.type in ("function_definition", "class_definition"):
                mname = _text(t.child_by_field_name("name"))
                kind: SymbolKind = "method" if t.type == "function_definition" else "class"
                m = self._add(mname, kind, stmt, sym.id, sym.exported)
                scope.named[mname] = m.id
                stubs[m.id] = checked_only and kind == "method" and stubs.get(m.id, True)
        # A field's own assignment declares it before an unpacked one.
        fields = [(assign.child_by_field_name("left") != attr.parent, assign, attr) for assign, attr in _self_assignments(body)]
        for unpacked, assign, attr in sorted(fields, key=lambda f: f[0]):
            if unpacked and _text(attr) not in sym.members:
                self.out.unpacked.append(f"{sym.id}.{_text(attr)}")
            f = self._add(_text(attr), "field", assign, sym.id, sym.exported)
            stubs[f.id] = False
        self.out.stubs.extend(sid for sid, stub in stubs.items() if stub)
        for c in body.named_children:
            self.visit(c)
        self._pop()
        return sym.id

    def _collect_locals(self, body: Node, scope: _Scope) -> None:
        """Names assigned anywhere in a function body outside nested defs and classes."""

        annotated: Set[str] = set()
        empty: Set[str] = set()

        def bind(name: str, held: Optional[str], whole: bool = True) -> None:
            if name in annotated:
                return
            if not whole or scope.locals.get(name, held) != held:
                scope.mixed.setdefault(name, []).append(held if whole else None)
            scope.locals.setdefault(name, held)

        stack = [body]
        while stack:
            node = stack.pop()
            t = node.type
            if t in ("function_definition", "class_definition", "lambda"):
                continue
            if t in ("assignment", "augmented_assignment"):
                left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
                said = _annotated(node.child_by_field_name("type"))
                for target in _assignment_targets(left):
                    name = _text(target)
                    if said is not None:  # the annotation holds for every assignment
                        annotated.add(name)
                        scope.mixed.pop(name, None)
                        scope.locals[name] = said
                    elif right is not None and right.type == "none":
                        empty.add(name)  # there is nothing to call a member of
                    else:
                        bind(name, _path(right), whole=target == left and t == "assignment")
            elif t in ("for_statement", "for_in_clause"):
                left = node.child_by_field_name("left")
                if left is not None:
                    for target in _assignment_targets(left):
                        bind(_text(target), None)
            elif t == "as_pattern":
                alias = node.child_by_field_name("alias")
                if alias is not None:
                    for name in {_text(target) for c in alias.named_children for target in _assignment_targets(c)} - annotated:
                        scope.mixed.setdefault(name, []).append(None)
            elif t == "named_expression":
                bind(_text(node.child_by_field_name("name")), _path(node.child_by_field_name("value")))
            elif t in ("import_statement", "import_from_statement"):
                continue
            stack.extend(node.named_children)
        for name in empty:
            scope.locals.setdefault(name, None)


def _string_text(node: Optional[Node]) -> Optional[str]:
    """A plain string literal's text, or None (an f-string with substitutions is not a route path)."""
    if node is None or node.type != "string":
        return None
    if any(c.type == "interpolation" for c in node.named_children):
        return None
    return "".join(_text(c) for c in node.named_children if c.type == "string_content")


def _is_super(call: Node) -> bool:
    fn = call.child_by_field_name("function")
    return fn is not None and fn.type == "identifier" and _text(fn) == "super"


def _top_statements(block: Node) -> Iterator[Node]:
    """Statements of a block, looking through module-level if/try/with blocks."""
    for stmt in block.named_children:
        if stmt.type in ("if_statement", "try_statement", "with_statement"):
            for c in stmt.named_children:
                if c.type == "block":
                    yield from _top_statements(c)
                elif c.type in ("elif_clause", "else_clause", "except_clause", "finally_clause"):
                    for b in c.named_children:
                        if b.type == "block":
                            yield from _top_statements(b)
        else:
            yield stmt


def _for_type_checker(stmt: Node) -> bool:
    """Whether a statement of a class body is in an ``if TYPE_CHECKING:`` block."""
    n = stmt
    while (p := n.parent) is not None and p.type != "class_definition":
        if p.type == "if_statement" and n == p.child_by_field_name("consequence") and _is_type_checking(p.child_by_field_name("condition")):
            return True
        n = p
    return False


_UNPACKED = ("pattern_list", "tuple_pattern", "list_pattern", "list", "tuple", "parenthesized_expression", "list_splat_pattern", "splat_pattern")


def _unpacked(left: Optional[Node]) -> Iterator[Node]:
    """Each target of an assignment's left side: `a, (b.c, *d) = …` → a, b.c, d."""
    if left is None:
        return
    if left.type in _UNPACKED:
        for c in left.named_children:
            yield from _unpacked(c)
    else:
        yield left


def _assignment_targets(left: Optional[Node]) -> Iterator[Node]:
    """The names among them."""
    return (t for t in _unpacked(left) if t.type == "identifier")


def _bound_names(body: Node) -> Iterator[str]:
    """Names a function or lambda binds by an import, a nested definition, a ``global`` or a comprehension, outside nested functions."""
    stack = [body]
    while stack:
        node = stack.pop()
        t = node.type
        if t in ("function_definition", "class_definition"):
            yield _text(node.child_by_field_name("name"))
        elif t in ("import_statement", "import_from_statement"):
            for name in node.children_by_field_name("name"):
                yield _text(name.child_by_field_name("alias")) if name.type == "aliased_import" else _text(name).partition(".")[0]
        elif t == "global_statement":
            yield from (_text(c) for c in node.named_children)
        elif t != "lambda":
            if t == "for_in_clause":
                yield from (_text(target) for target in _assignment_targets(node.child_by_field_name("left")))
            elif t == "named_expression":
                yield _text(node.child_by_field_name("name"))
            stack.extend(node.named_children)


def _self_assignments(body: Node) -> Iterator[Tuple[Node, Node]]:
    """Each `<first param>.name = …` in the class's methods (any depth inside them), alone or unpacked: the assignment and the name."""
    for stmt in _top_statements(body):
        t = stmt.child_by_field_name("definition") if stmt.type == "decorated_definition" else stmt
        if t is None or t.type != "function_definition":
            continue
        params = t.child_by_field_name("parameters")
        first = next((_parameter(p)[0] for p in params.named_children), None) if params is not None else None
        if not first:
            continue
        stack = [t.child_by_field_name("body")]
        while stack:
            node = stack.pop()
            if node is None:
                continue
            if node.type in ("function_definition", "class_definition", "lambda"):
                continue
            if node.type == "assignment":
                for target in _unpacked(node.child_by_field_name("left")):
                    obj, attr = target.child_by_field_name("object"), target.child_by_field_name("attribute")
                    if attr is not None and obj is not None and obj.type == "identifier" and _text(obj) == first:
                        yield node, attr
            stack.extend(node.named_children)


def _parameter(p: Node) -> Tuple[Optional[str], Optional[str]]:
    """(name, the path of what its annotation says) of one parameter node."""
    t = p.type
    if t == "identifier":
        return _text(p), None
    if t in ("typed_parameter", "typed_default_parameter"):
        name_node = p.child_by_field_name("name") or next((c for c in p.named_children if c.type == "identifier"), None)
        return (_text(name_node) if name_node else None), _annotated(p.child_by_field_name("type"))
    if t == "default_parameter":
        name_node = p.child_by_field_name("name")
        return (_text(name_node) if name_node else None), None
    if t in ("list_splat_pattern", "dictionary_splat_pattern"):
        inner = next((c for c in p.named_children if c.type == "identifier"), None)
        return (_text(inner) if inner else None), None
    return None, None


def _parameter_names(params: Node) -> Iterator[str]:
    for p in params.named_children:
        name, _ = _parameter(p)
        if name:
            yield name


_ANY_CLASS = {"Any", "Union", "Type"}  # names of `typing` that are no class


def _annotated(type_node: Optional[Node]) -> Optional[str]:
    """The path (`_path`) of what an annotation describes: `Item`, `"Item"`, `Optional[Item]` and `Item | None` → `Item.()`, what a call of Item gives."""
    node = type_node
    while node is not None:
        if node.type == "type":
            node = next(iter(node.named_children), None)
        elif node.type == "string":
            node = next(iter(Parser(_PY).parse((_string_text(node) or "").encode()).root_node.named_children), None)
            node = next(iter(node.named_children), None) if node is not None and node.type == "expression_statement" else None
        elif node.type == "binary_operator":
            sides = [c for c in node.named_children if c.type != "none"]
            node = sides[0] if len(sides) == 1 else None
        elif node.type in ("generic_type", "subscript"):
            name, inner = node.named_children[:2]
            if (_dotted_name(name) or "").rpartition(".")[2] not in ("Optional", "Annotated"):
                node = name  # `Repo[Item]` is a Repo
            else:
                node = next(iter(inner.named_children), None) if inner.type == "type_parameter" else inner
        else:
            name = _dotted_name(node)
            return f"{name}.()" if name else None
    return None


def _dotted_name(node: Optional[Node]) -> Optional[str]:
    """`a` or `a.b.c`; None for any other expression."""
    names: List[str] = []
    while node is not None and node.type == "attribute":
        names.append(_text(node.child_by_field_name("attribute")))
        node = node.child_by_field_name("object")
    return ".".join([_text(node), *reversed(names)]) if node is not None and node.type == "identifier" else None


def _path(value: Optional[Node]) -> Optional[str]:
    """How an expression reaches its value: `a.b` → "a.b", `make().x` → "make.().x", `await make()` → "make.await()"; None for one that is no such path."""
    if value is None:
        return None
    if value.type == "parenthesized_expression":
        return _path(next(iter(value.named_children), None))
    if value.type == "await":
        path = _path(next(iter(value.named_children), None)) or ""
        return f"{path.removesuffix('()')}await()" if path.endswith(".()") else None
    if value.type == "call":
        fn = _path(value.child_by_field_name("function"))
        return f"{fn}.()" if fn else None
    if value.type == "attribute":
        obj = _path(value.child_by_field_name("object"))
        return f"{obj}.{_text(value.child_by_field_name('attribute'))}" if obj else None
    return _text(value) if value.type == "identifier" else None


def _decorator_name(d: Node) -> str:
    inner = next((c for c in d.named_children), None)
    if inner is None:
        return ""
    if inner.type == "call":
        inner = inner.child_by_field_name("function") or inner
    return _text(inner)


def extract_py(root: Path, files: List[Path]) -> Tuple[List[FileSymbols], PyProgram]:
    """Symbols and references of every Python file under root, before cross-file member resolution."""
    program = PyProgram(root, files)
    out: List[FileSymbols] = []
    for f, info in program.infos.items():
        rel = program.rel_of.get(f)
        if rel is None:
            continue
        out.append(PyFileExtractor(program.seen_by(f), f, rel, info).run())
    return out, program
