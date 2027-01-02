"""
Find property-test shapes in Python source, without importing the project: ``untested-property-target``'s
Python half (the TypeScript half is the engine's ``propertyTargets`` op).

Shapes come from annotations and names, so a function with none is not looked at (``Found.unannotated``
counts them). A shaped function is a target only when ``_Project.impure`` finds no effect in it or in the
project functions it calls. That check is conservative: a call it cannot follow counts as an effect.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property
from importlib.util import resolve_name
from pathlib import Path
from typing import Literal

from app.services.dataflow.models import PropertyCaller, PropertyPlace, PropertyTarget
from app.services.deps.python_deps import PyModuleIndex

Shape = Literal["round-trip", "comparator", "sort-key", "idempotent", "parser"]


class Target(PropertyTarget):
    """The engine's target, with the sort key that only this analyzer finds."""

    shape: Shape


@dataclass
class Found:
    targets: list[Target]
    files: list[str]
    """The parsed files, relative to the scan root."""
    unread: dict[str, str]
    """Absolute path → why it was not parsed."""
    unannotated: int
    """Functions whose result or first parameter has no annotation: no shape can be read from them."""


_INVERSES = {
    "parse": ("format", "serialize", "stringify"),
    "deserialize": ("serialize",),
    "decode": ("encode",),
    "from": ("to",),
    "unpack": ("pack",),
    "unescape": ("escape",),
    "decompress": ("compress",),
    "decrypt": ("encrypt",),
    "unwrap": ("wrap",),
}
_CLEANUP = frozenset(
    "normalize normalise sanitize sanitise canonicalize canonicalise canonical clean dedupe dedup unique uniq sort "
    "clamp collapse strip trim slugify squash compact tidy".split()
)
_SORTS = frozenset({"sort", "sorted", "min", "max", "nsmallest", "nlargest"})

# What a call may do and leave the function pure.
_BUILTINS = frozenset(
    "abs aiter all anext any ascii bin bool bytearray bytes callable chr classmethod complex dict divmod enumerate filter "
    "float format frozenset getattr hasattr hash hex id int isinstance issubclass iter len list map max memoryview min next "
    "object oct ord pow property range repr reversed round set slice sorted staticmethod str sum super tuple type zip".split()
) | {name for name, value in vars(builtins).items() if isinstance(value, type) and issubclass(value, BaseException)}
_EFFECT_BUILTINS = frozenset("__import__ breakpoint delattr eval exec exit globals input locals open print quit setattr vars".split())
_PURE_MODULES = frozenset(
    "base64 binascii bisect colorsys collections dataclasses decimal difflib enum fnmatch fractions functools hashlib heapq "
    "html itertools math operator re shlex statistics string textwrap typing unicodedata urllib.parse zlib".split()
)
_PURE_NAMES = frozenset(
    "ast.NodeVisitor ast.dump ast.get_docstring ast.iter_child_nodes ast.iter_fields ast.literal_eval ast.parse ast.unparse ast.walk "
    "copy.copy copy.deepcopy "
    "datetime.date datetime.date.fromisoformat datetime.datetime datetime.datetime.fromisoformat datetime.datetime.strptime "
    "datetime.time datetime.timedelta datetime.timezone json.JSONDecodeError json.dumps json.loads "
    "os.fsdecode os.fsencode os.fspath os.path.basename os.path.commonpath os.path.commonprefix os.path.dirname os.path.isabs "
    "os.path.join os.path.normcase os.path.normpath os.path.split os.path.splitext "
    "pathlib.Path pathlib.PurePath pathlib.PurePosixPath pathlib.PureWindowsPath "
    "posixpath.basename posixpath.commonpath posixpath.dirname posixpath.isabs posixpath.join posixpath.normpath posixpath.split "
    "posixpath.splitext tomllib.loads uuid.UUID uuid.uuid5".split()
)
_STATE_ATTRIBUTES = frozenset({"os.environ", "sys.argv", "sys.modules", "sys.path", "sys.stderr", "sys.stdin", "sys.stdout"})
# Names only text, bytes and the like have: safe on any value.
_TEXT_METHODS = frozenset(
    "capitalize casefold center decode encode endswith expandtabs format format_map isalnum isalpha isascii isdecimal isdigit "
    "isidentifier islower isnumeric isprintable isspace istitle isupper join ljust lower lstrip partition removeprefix "
    "removesuffix rjust rpartition rsplit rstrip split splitlines startswith strip swapcase title translate upper zfill".split()
)
# Reads on a plain value (``_Function.plain``): the same names on a client or a session may do I/O.
_READ_METHODS = frozenset(
    "as_posix copy count difference end find findall finditer fullmatch get group groupdict groups hexdigest index "
    "intersection is_relative_to isdisjoint isoformat issubset issuperset items joinpath keys match most_common relative_to "
    "replace rfind rindex search span start strftime sub subn symmetric_difference timestamp total_seconds union values "
    "with_name with_stem with_suffix".split()
)
# Writes to the receiver: allowed on a value the function made.
_MUTATORS = frozenset("add append appendleft clear discard extend extendleft insert pop popitem popleft remove reverse rotate setdefault sort subtract update".split())
_ARGUMENT_MUTATORS = frozenset(
    "bisect.insort bisect.insort_left bisect.insort_right heapq.heapify heapq.heappop heapq.heappush heapq.heappushpop heapq.heapreplace "
    "operator.delitem operator.iadd operator.iand operator.iconcat operator.imul operator.ior operator.isub operator.ixor operator.setitem".split()
)
# Calls that run a function handed to them, by the name as written.
_RUNS_ARGUMENT = frozenset(
    "accumulate dropwhile filter filterfalse groupby iter map max merge min nlargest nsmallest partial partialmethod reduce sort "
    "sorted starmap sub subn takewhile".split()
)
_PURE_DECORATORS = frozenset({"classmethod", "functools.cache", "functools.lru_cache", "staticmethod"})
_IMMUTABLE_TYPES = frozenset("bool bytes float frozenset int str tuple".split())
_PLAIN_TYPES = _IMMUTABLE_TYPES | frozenset(
    "None Counter DefaultDict Deque Dict FrozenSet Iterable Iterator List Mapping Match MutableMapping MutableSequence "
    "OrderedDict Path Pattern PurePath PurePosixPath Sequence Set Tuple bytearray date datetime defaultdict deque dict list set "
    "timedelta".split()
)
_SPLITS = frozenset({"partition", "rpartition", "rsplit", "split", "splitlines"})
_CUTS = _TEXT_METHODS - {"encode", "join", "format", "format_map"} | {"replace"}
"""String methods whose result is still a piece or a cleaned copy of the receiver."""
_REGEX = {"findall": 1, "finditer": 1, "fullmatch": 1, "match": 1, "search": 1, "split": 1, "sub": 2, "subn": 2}
"""``re`` function → the position of the text it reads; a compiled pattern's method reads one position earlier."""
_DECODERS = frozenset(
    "int float json.loads shlex.split tomllib.loads ast.parse ast.literal_eval urllib.parse.urlsplit urllib.parse.urlparse "
    "urllib.parse.parse_qs urllib.parse.parse_qsl datetime.date.fromisoformat datetime.datetime.fromisoformat datetime.datetime.strptime".split()
)


_CONSTRUCTORS = frozenset({"__init__", "__new__", "__post_init__"})
_DEPTH = 8
"""How many names deep a value is followed back before it counts as unknown."""


def _name(node: ast.AST) -> str:
    """``a.b.c`` for a chain of names, else empty."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _name(node.value)
        return f"{head}.{node.attr}" if head else ""
    return ""


def _stdlib_pure(qualified: str) -> bool:
    head = qualified.rsplit(".", 1)[0]
    return qualified in _PURE_NAMES or qualified in _PURE_MODULES or head in _PURE_MODULES or head.split(".")[0] in _PURE_MODULES - {"urllib"}


def _verb(name: str) -> tuple[str, str]:
    """``parse_shelf_mark`` and ``parseShelfMark`` → (``parse``, ``shelfmark``)."""
    words = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name)
    return (words[0].lower(), "".join(words[1:]).lower()) if words else ("", "")


def _type(node: ast.expr | None) -> str:
    """The annotation as one spelling: quotes and ``typing.`` removed, ``List`` as ``list``, ``Optional[X]`` as ``X | None``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value, mode="eval").body
        except SyntaxError:
            return ""
    if node is None:
        return ""
    if isinstance(node, ast.Subscript) and _name(node.value).split(".")[-1] == "Optional":
        return f"{_type(node.slice)} | None"
    text = ast.unparse(node).replace("typing.", "")
    return re.sub(r"\b(List|Dict|Set|Tuple|FrozenSet)\b", lambda m: m[0].lower(), text)


def _options(type_: str) -> list[str]:
    """The members of ``A | B[C | D]`` → ``["A", "B[C | D]"]``."""
    parts, depth, start = [], 0, 0
    for i, char in enumerate(type_):
        depth += {"[": 1, "]": -1}.get(char, 0)
        if char == "|" and depth == 0:
            parts.append(type_[start:i].strip())
            start = i + 1
    return [*parts, type_[start:].strip()]


def _present(type_: str) -> str:
    """``X | None`` → ``X``."""
    return " | ".join(part for part in _options(type_) if part != "None")


def _base(type_: str) -> str:
    return type_.split("[")[0].split(".")[-1]


def _known(type_: str) -> bool:
    return bool(type_) and type_ not in {"Any", "None", "NoReturn", "Never", "object"}


def _arguments(args: ast.arguments) -> list[ast.arg]:
    return [*args.posonlyargs, *args.args, *args.kwonlyargs, *(a for a in (args.vararg, args.kwarg) if a)]


def _bindings(body: list[ast.stmt]) -> dict[str, list[ast.AST | None]]:
    """
    Every name the statements bind → the expressions it is bound to (a loop or unpacking target gets the whole
    iterable: its parts are as fresh as it is); ``None`` for a parameter or anything else.
    """
    values: dict[str, list[ast.AST | None]] = defaultdict(list)

    def bind(target: ast.AST, value: ast.AST | None) -> None:
        if isinstance(target, ast.Name):
            values[target.id].append(value)
        elif isinstance(target, ast.Starred):
            bind(target.value, value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            paired = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts)
            for i, part in enumerate(target.elts):
                bind(part, value.elts[i] if paired else value)  # type: ignore[union-attr]

    for node in (n for stmt in body for n in ast.walk(stmt)):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                bind(target, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            bind(node.target, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            bind(node.target, node.iter)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    bind(item.optional_vars, None)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if not isinstance(node, ast.Lambda):
                values[node.name].append(node)
            for arg in _arguments(node.args):
                values[arg.arg].append(None)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            values[node.name].append(ast.Constant(None))
    return values


def _imports(body: list[ast.AST], package: str) -> dict[str, str]:
    """Local name → the dotted name it is."""
    imports = {}
    for stmt in body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                head = alias.name.split(".")[0]
                imports[alias.asname or head] = alias.name if alias.asname else head
        elif isinstance(stmt, ast.ImportFrom):
            try:
                source = resolve_name("." * stmt.level + (stmt.module or ""), package)
            except ImportError:
                continue
            imports.update({alias.asname or alias.name: f"{source}.{alias.name}" for alias in stmt.names})
    return imports


def _module_level(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """The statements that run on import, ``if`` and ``try`` blocks included."""
    for stmt in body:
        yield stmt
        if isinstance(stmt, (ast.If, ast.Try)):
            yield from _module_level([*stmt.body, *stmt.orelse, *getattr(stmt, "finalbody", [])])
            for handler in getattr(stmt, "handlers", []):
                yield from _module_level(handler.body)


@dataclass(eq=False)
class _Module:
    path: Path
    rel: str
    tree: ast.Module
    package: str
    imports: dict[str, str] = field(default_factory=dict)
    functions: dict[str, "_Function"] = field(default_factory=dict)
    classes: dict[str, ast.ClassDef] = field(default_factory=dict)
    constants: dict[str, list[ast.AST | None]] = field(default_factory=dict)
    written: set[str] = field(default_factory=set)
    """Module names some function rebinds or changes: state, not constants."""

    def qualified(self, node: ast.AST) -> str:
        head, dot, tail = _name(node).partition(".")
        return self.imports.get(head, head) + dot + tail

    def field_is_data(self, owner: str, attr: str) -> bool:
        """Whether the class declares ``self.attr`` as plain data: by its annotation, or by what ``__init__`` puts there."""
        cls = self.classes[owner]
        declared = [s.annotation for s in cls.body if isinstance(s, ast.AnnAssign) and _name(s.target) == attr]
        values: list[ast.expr] = [s.value for s in cls.body if isinstance(s, ast.Assign) and any(_name(t) == attr for t in s.targets)]
        init = self.methods[owner].get("__init__") or self.methods[owner].get("__post_init__")
        for node in init.nodes if init else ():
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if not any(_name(t) == f"{init.receiver}.{attr}" for t in targets):
                continue
            if isinstance(node, ast.AnnAssign):
                declared.append(node.annotation)
            elif isinstance(node.value, ast.Name) and (param := init.param(node.value.id)) is not None:
                declared.append(param.annotation or ast.Constant(""))
            else:
                values.append(node.value)
        if declared:
            return all(all(_base(part) in _PLAIN_TYPES for part in _options(_type(a))) for a in declared)
        data = (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
        return bool(values) and all(isinstance(v, data) for v in values)

    def data(self, name: str) -> bool:
        """
        Whether a module constant holds plain data. A call is data only when it is a builtin container or a pure
        library function (``re.compile``): ``requests.Session()`` is a handle on the network.
        """
        def value(node: ast.AST | None) -> bool:
            if isinstance(node, ast.Call):
                qualified = self.qualified(node.func)
                return qualified in {"dict", "frozenset", "list", "set", "sorted", "tuple"} or _stdlib_pure(qualified)
            return isinstance(node, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp, ast.BinOp))

        values = self.constants.get(name)
        return bool(values) and all(value(v) for v in values)

    def __post_init__(self) -> None:
        top = list(_module_level(self.tree.body))
        self.imports = _imports(top, self.package)
        self.classes = {s.name: s for s in top if isinstance(s, ast.ClassDef)}
        self.functions = {s.name: _Function(self, s) for s in top if isinstance(s, ast.FunctionDef)}
        self.methods = {
            name: {m.name: _Function(self, m, owner=name) for m in cls.body if isinstance(m, ast.FunctionDef) and not m.name.startswith("__") or isinstance(m, ast.FunctionDef) and m.name in _CONSTRUCTORS}
            for name, cls in self.classes.items()
        }
        values = _bindings([s for s in self.tree.body if isinstance(s, (ast.Assign, ast.AnnAssign))])
        self.constants = dict(values)
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Global):
                self.written.update(node.names)
        for scope in ast.walk(self.tree):
            if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            local = _bindings(scope.body).keys() | {a.arg for a in _arguments(scope.args)}
            for node in ast.walk(scope):
                target = None
                if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
                    target = node.value
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _MUTATORS:
                    target = node.func.value
                while isinstance(target, (ast.Attribute, ast.Subscript)):
                    target = target.value
                if isinstance(target, ast.Name) and target.id not in local:
                    self.written.add(target.id)


@dataclass(eq=False)
class _Function:
    module: _Module
    node: ast.FunctionDef
    owner: str = ""
    """The class of a method."""
    receiver: str = field(init=False)
    """``self`` or ``cls``: the first parameter of a method that is not static."""
    params: list[ast.arg] = field(init=False)
    required: int = field(init=False)
    returns: str = field(init=False)
    nodes: list[ast.AST] = field(init=False)

    def __post_init__(self) -> None:
        args = self.node.args
        positional = [*args.posonlyargs, *args.args]
        required = len(positional) - len(args.defaults)
        static = any(_name(d) == "staticmethod" for d in self.node.decorator_list)
        self.receiver = positional[0].arg if self.owner and positional and not static else ""
        if self.receiver:
            positional, required = positional[1:], required - 1
        self.params = [*positional, *args.kwonlyargs]
        self.required = required + args.kw_defaults.count(None)
        self.returns = _type(self.node.returns)
        self.nodes = [node for stmt in self.node.body for node in ast.walk(stmt)]

    @property
    def name(self) -> str:
        return self.node.name

    @cached_property
    def bindings(self) -> dict[str, list[ast.AST | None]]:
        bound = _bindings(self.node.body)
        for arg in _arguments(self.node.args):
            bound[arg.arg].append(None)
        return bound

    @cached_property
    def callback_params(self) -> set[str]:
        """The parameters of the lambdas and functions inside this one."""
        return {a.arg for n in self.nodes if isinstance(n, (ast.Lambda, ast.FunctionDef)) for a in _arguments(n.args)}

    @cached_property
    def imports(self) -> dict[str, str]:
        return {**self.module.imports, **_imports(self.nodes, self.module.package)}

    def qualified(self, node: ast.AST) -> str:
        head, dot, tail = _name(node).partition(".")
        return self.imports.get(head, head) + dot + tail

    def param(self, name: str) -> ast.arg | None:
        return next((p for p in _arguments(self.node.args) if p.arg == name), None)

    def annotated(self) -> bool:
        """Whether a shape can be read: the result and the first parameter have annotations."""
        return bool(self.returns) and (not self.params or self.params[0].annotation is not None)

    def accepts_one(self) -> bool:
        args = self.node.args
        return len(args.posonlyargs) + len(args.args) > bool(self.receiver) and self.required <= 1 and None not in args.kw_defaults

    @property
    def label(self) -> str:
        return f"{self.owner}.{self.name}" if self.owner else self.name

    def place(self) -> PropertyPlace:
        return PropertyPlace(name=self.label, file=self.module.rel, line=self.node.lineno, endLine=self.node.end_lineno or self.node.lineno)

    def body_after_docstring(self) -> list[ast.stmt]:
        return self.node.body[1:] if ast.get_docstring(self.node) is not None else self.node.body

    def own(self, node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
        """A value this function made (or cannot change), so writing to it changes nothing a caller holds."""
        if isinstance(node, (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp, ast.Compare, ast.Lambda, ast.FunctionDef)):
            return True
        if isinstance(node, ast.Tuple):
            return all(self.own(e, seen) for e in node.elts)
        if isinstance(node, (ast.BinOp, ast.UnaryOp)):
            return True
        if isinstance(node, ast.BoolOp):
            return all(self.own(v, seen) for v in node.values)
        if isinstance(node, ast.IfExp):
            return self.own(node.body, seen) and self.own(node.orelse, seen)
        if isinstance(node, (ast.Subscript, ast.Starred, ast.Attribute)):
            return self.own(node.value, seen)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr in {"get", "setdefault", "pop", "values", "items", "keys"}:
                    return self.own(node.func.value, seen)
                if attr in _CUTS or attr == "copy":
                    return True
            name = self.qualified(node.func)
            if name in {"bytearray", "dict", "frozenset", "list", "set", "sorted", "str", "tuple", "int", "float", "bool", "enumerate", "zip", "reversed", "range"}:
                return True
            # A project class's instance is new; a stdlib container too, and ``dict.fromkeys``.
            return name.split(".")[0] in {"collections", "dict", "str", "bytes"} or name.startswith("copy.") or name.split(".")[-1][:1].isupper()
        if isinstance(node, ast.Name):
            if node.id in seen or len(seen) > _DEPTH:
                return node.id in seen
            values = self.bindings.get(node.id)
            if values is None:
                return False
            param = self.param(node.id)
            if param is not None and _base(_type(param.annotation)) not in _IMMUTABLE_TYPES:
                return False
            return all(value is None and param is not None or value is not None and self.own(value, seen | {node.id}) for value in values)
        return False

    def plain(self, node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
        """Data, not a handle on the outside world: a read method on it (``get``, ``find``) does no I/O."""
        if isinstance(node, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp, ast.Compare, ast.BinOp, ast.UnaryOp)):
            return True
        if isinstance(node, ast.BoolOp):
            return all(self.plain(v, seen) for v in node.values)
        if isinstance(node, ast.IfExp):
            return self.plain(node.body, seen) and self.plain(node.orelse, seen)
        # The call itself is checked where the function's calls are; what it returns is data.
        if isinstance(node, ast.Call):
            return True
        if isinstance(node, (ast.Subscript, ast.Attribute, ast.Starred)):
            value, first = node.value, node
            while isinstance(value, (ast.Subscript, ast.Attribute)):
                value, first = value.value, value
            if isinstance(value, ast.Name) and value.id == self.receiver:
                return isinstance(first, ast.Attribute) and self.module.field_is_data(self.owner, first.attr)
            return isinstance(value, ast.Name) and self.param(value.id) is not None or self.plain(node.value, seen)
        if isinstance(node, ast.Name):
            if node.id in seen or node.id in self.callback_params:
                return True
            if len(seen) > _DEPTH:
                return False
            if node.id not in self.bindings:
                return self.module.data(node.id)
            if node.id == self.receiver:
                return False
            param = self.param(node.id)
            if param is not None and not all(_base(part) in _PLAIN_TYPES for part in _options(_type(param.annotation))):
                return False
            return all(value is None and param is not None or value is not None and self.plain(value, seen | {node.id}) for value in self.bindings[node.id])
        return False


class _Project:
    def __init__(self, root: Path, trees: dict[Path, ast.Module]) -> None:
        self.index = PyModuleIndex(root, list(trees))
        self.modules: dict[Path, _Module] = {}
        for path, tree in trees.items():
            name = self.index.name_of.get(path, "")
            package = name if path.name == "__init__.py" else name.rpartition(".")[0]
            self.modules[path] = _Module(path, path.relative_to(root).as_posix(), tree, package)
        self._effects: dict[_Function, tuple[str, list[_Function]]] = {}
        self.callers: dict[_Function, list[PropertyCaller]] = {}
        self.orders: dict[_Function, tuple[str, PropertyCaller]] = {}
        """The functions a sort orders by: ``comparator`` or ``sort-key``, and where."""

    def lookup(self, dotted: str, depth: int = 0) -> tuple[str, _Module, str] | None:
        """``("function" | "class" | "constant" | "module", module, name)`` for a project's dotted name."""
        if path := self.index.resolve(dotted):
            return "module", self.modules[path], ""
        head, _, name = dotted.rpartition(".")
        if not head or depth > 5:
            return None
        if path := self.index.resolve(head):
            module = self.modules[path]
            if name in module.functions:
                return "function", module, name
            if name in module.classes:
                return "class", module, name
            if name in module.constants:
                return "constant", module, name
            if name in module.imports and module.imports[name] != dotted:
                return self.lookup(module.imports[name], depth + 1)
        return None

    def in_project(self, dotted: str) -> bool:
        parts = dotted.split(".")
        return any(self.index.resolve(".".join(parts[:i])) for i in range(1, len(parts) + 1))

    def compiled(self, fn: _Function, name: str) -> bool:
        """Whether ``name`` in ``fn`` is a pattern ``re.compile`` made, here or in the project module it comes from."""
        module = fn.module
        if name in fn.imports and (hit := self.lookup(fn.imports[name])) and hit[0] == "constant":
            module, name = hit[1], hit[2]
        return any(isinstance(v, ast.Call) and module.qualified(v.func) == "re.compile" for v in module.constants.get(name, []))

    def lineage(self, module: _Module, name: str, seen: frozenset[str] = frozenset()) -> Iterator[tuple[_Module, str]]:
        """A project class and its project bases."""
        yield module, name
        for base in module.classes[name].bases:
            dotted = module.imports.get(_name(base), _name(base))
            hit = ("class", module, dotted) if dotted in module.classes else self.lookup(dotted)
            if hit and hit[0] == "class" and f"{hit[1].rel}:{hit[2]}" not in seen:
                yield from self.lineage(hit[1], hit[2], seen | {f"{module.rel}:{name}"})

    def constructors(self, module: _Module, name: str) -> list[_Function]:
        """The code that making an instance runs."""
        return [fn for owner, cls in self.lineage(module, name) for attr, fn in owner.methods[cls].items() if attr in _CONSTRUCTORS]

    def find_method(self, module: _Module, name: str, attr: str) -> _Function | None:
        return next((owner.methods[cls][attr] for owner, cls in self.lineage(module, name) if attr in owner.methods[cls]), None)

    def class_of(self, fn: _Function, node: ast.AST) -> tuple[_Module, str] | None:
        """The project class that ``node`` is an instance of, or is: ``self``, an annotated parameter, a class name."""
        dotted = _name(node)
        if not dotted:
            return None
        if fn.owner and dotted == fn.receiver:
            return fn.module, fn.owner
        param = fn.param(dotted)
        if param is not None:
            dotted = _present(_type(param.annotation))
            node = ast.Name(dotted)
        elif dotted.split(".")[0] in fn.bindings:
            return None
        if dotted in fn.module.classes:
            return fn.module, dotted
        head, dot, tail = dotted.partition(".")
        hit = self.lookup(fn.imports[head] + dot + tail) if head in fn.imports else None
        return (hit[1], hit[2]) if hit and hit[0] == "class" else None

    def handle(self, fn: _Function, node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
        """A field of a parameter that nothing declares as data: ``stock.session.get`` may go over the network."""
        first, field_name, indexed = node, "", False
        while isinstance(first, (ast.Attribute, ast.Subscript)):
            if isinstance(first, ast.Attribute):
                field_name, indexed = first.attr, False
            else:
                indexed = True
            first = first.value
        if not isinstance(first, ast.Name) or first.id == fn.receiver or first.id in seen:
            return False
        param = fn.param(first.id)
        if param is None:
            # A local name for the field.
            return any(v is not None and self.handle(fn, v, seen | {first.id}) for v in fn.bindings.get(first.id, ()))
        if not field_name:
            return False
        if indexed:
            return True  # an element of a container: which class it is, the annotation is not read for
        if all(_base(part) in _PLAIN_TYPES for part in _options(_type(param.annotation))):
            return False
        owner = self.class_of(fn, first)
        return owner is None or not owner[0].field_is_data(owner[1], field_name)

    def impure(self, fn: _Function) -> str:
        """The first effect in ``fn`` or a project function it reaches, or empty."""
        queue, seen = [fn], {fn}
        while queue:
            current = queue.pop()
            if current not in self._effects:
                self._effects[current] = self.direct(current)
            reason, callees = self._effects[current]
            if reason:
                return reason
            queue += [c for c in callees if c not in seen]
            seen.update(callees)
        return ""

    def direct(self, fn: _Function) -> tuple[str, list[_Function]]:
        """The effect in ``fn``'s own body (empty when none), and the project functions it calls."""
        module, callees = fn.module, []
        for decorator in fn.node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if fn.qualified(target) not in _PURE_DECORATORS and fn.name not in _CONSTRUCTORS:
                return f"decorator at line {decorator.lineno}", []
        constructing = fn.name in _CONSTRUCTORS
        local = fn.bindings

        def made(node: ast.AST) -> bool:
            while constructing and isinstance(node, (ast.Attribute, ast.Subscript)):
                node = node.value
            return constructing and isinstance(node, ast.Name) and node.id == "self" or fn.own(node)

        def held(node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
            """Whether the module or an import holds the value, also under another name given here."""
            while isinstance(node, (ast.Attribute, ast.Subscript)):
                node = node.value
            if not isinstance(node, ast.Name) or node.id in seen:
                return False
            if node.id in local:
                return any(isinstance(v, (ast.Name, ast.Attribute, ast.Subscript)) and held(v, seen | {node.id}) for v in local[node.id])
            return node.id not in module.functions and node.id not in module.classes and not hasattr(builtins, node.id)

        def follow(hit: tuple[str, _Module, str]) -> None:
            kind, owner, name = hit
            if kind == "function":
                callees.append(owner.functions[name])
            elif kind == "class":
                callees.extend(self.constructors(owner, name))

        def called(call: ast.Call) -> bool:
            """Whether the call can be ruled out as an effect."""
            func = call.func
            if isinstance(func, ast.Name):
                name = func.id
                if fn.receiver and name == fn.receiver:
                    # ``cls(...)`` in a class method.
                    callees.extend(self.constructors(module, fn.owner))
                    return True
                if name in local and name not in fn.imports:
                    return all(made_here(v) for v in local[name])
                if name in module.functions or name in module.classes:
                    follow(("function" if name in module.functions else "class", module, name))
                    return True
                if name in fn.imports:
                    return imported(fn.imports[name], call)
                # ``next`` moves its iterator on: the next caller of a module's iterator gets another value.
                if name == "next" and call.args and held(call.args[0]):
                    return False
                return name in _BUILTINS
            if not isinstance(func, ast.Attribute):
                return False
            if owner := self.class_of(fn, func.value):
                if method := self.find_method(*owner, func.attr):
                    callees.append(method)
                    return True
                # A method the class does not write: ``self.handler(x)``, or one from a library base.
                if fn.owner and _name(func.value) == fn.receiver:
                    return False
            head = _name(func).split(".")[0]
            if head and head in fn.imports and head not in local:
                dotted = fn.qualified(func)
                hit = self.lookup(dotted)
                if hit or not self.lookup(dotted.rpartition(".")[0]):
                    return imported(dotted, call)
            if head in _BUILTINS and head not in local and head not in fn.imports:
                return True
            if super_call(func.value):
                return True
            if func.attr in _MUTATORS:
                return made(func.value)
            if func.attr in _TEXT_METHODS:
                return True
            # ``Path.replace(target)`` renames a file; ``str.replace`` takes two arguments, ``datetime.replace`` none.
            if func.attr == "replace" and (len(call.args) == 1 or any(k.arg == "target" for k in call.keywords)):
                return False
            if func.attr not in _READ_METHODS:
                return False
            return fn.plain(func.value) and not self.handle(fn, func.value) or imported_data(func.value)

        def imported_data(node: ast.AST) -> bool:
            hit = self.lookup(fn.qualified(node)) if _name(node).split(".")[0] in fn.imports else None
            return bool(hit) and hit[0] == "constant" and hit[2] not in hit[1].written and hit[1].data(hit[2])

        def made_here(value: ast.AST | None) -> bool:
            """A function written in this body, whose own calls are checked with the rest."""
            if isinstance(value, ast.IfExp):
                return made_here(value.body) and made_here(value.orelse)
            return isinstance(value, (ast.Lambda, ast.FunctionDef))

        def super_call(node: ast.AST) -> bool:
            return constructing and isinstance(node, ast.Call) and _name(node.func) == "super"

        def imported(dotted: str, call: ast.Call) -> bool:
            if hit := self.lookup(dotted):
                follow(hit)
                return hit[0] != "constant" and hit[0] != "module"
            if self.in_project(dotted):
                return False
            if dotted in _ARGUMENT_MUTATORS:
                return bool(call.args) and made(call.args[0])
            exception = dotted.split(".")[0] in sys.stdlib_module_names and dotted.endswith(("Error", "Exception", "Warning"))
            return exception or _stdlib_pure(dotted)

        def handed(node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
            """Whether ``node`` names a library function that may have an effect when the callee runs it."""
            if isinstance(node, ast.IfExp):
                return handed(node.body, seen) or handed(node.orelse, seen)
            head = _name(node).split(".")[0]
            if not head or head in seen:
                return False
            if head in local and head not in fn.imports:
                return any(handed(v, seen | {head}) for v in local[head] if v is not None)
            if head in fn.imports:
                dotted = fn.qualified(node)
                return not self.lookup(dotted) and not self.in_project(dotted) and not _stdlib_pure(dotted)
            return (
                head not in module.functions and head not in module.classes and head not in module.written
                and hasattr(builtins, head) and head not in _BUILTINS and not isinstance(getattr(builtins, head), type)
            )

        callee_nodes: set[int] = set()
        inner: set[int] = set()
        for node in fn.nodes:
            if isinstance(node, ast.Call):
                callee_nodes.add(id(node.func))
            if isinstance(node, ast.Attribute):
                inner.add(id(node.value))
        for node in fn.nodes:
            line = getattr(node, "lineno", fn.node.lineno)
            if isinstance(node, (ast.Global, ast.Await, ast.AsyncFor, ast.AsyncWith, ast.Yield, ast.YieldFrom, ast.ClassDef)):
                return f"{type(node).__name__.lower()} at line {line}", []
            if isinstance(node, ast.With):
                if any(not (isinstance(i.context_expr, ast.Call) and fn.qualified(i.context_expr.func) == "contextlib.suppress") for i in node.items):
                    return f"with block at line {line}", []
            elif isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
                if not made(node.value):
                    return f"writes into a value it did not make at line {line}", []
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and not isinstance(node.value, ast.Constant) and not fn.own(node.target):
                return f"changes `{node.target.id}` in place at line {line}", []
            elif isinstance(node, ast.Call):
                suppress = fn.qualified(node.func) == "contextlib.suppress"
                if _name(node.func).rpartition(".")[2] in _RUNS_ARGUMENT:
                    for value in (*node.args, *(k.value for k in node.keywords if k.arg in ("key", "func", "function", "repl"))):
                        if handed(value):
                            return f"hands `{_name(value) or '?'}` to a call that may run it at line {line}", []
                if not suppress and not called(node):
                    return f"calls `{_name(node.func) or ast.unparse(node.func)[:40]}` at line {line}", []
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and id(node) not in callee_nodes:
                name = node.id
                if name in local:
                    continue
                if name in module.written:
                    return f"reads module state `{name}` at line {line}", []
                if name in module.functions:
                    callees.append(module.functions[name])
                elif name in fn.imports:
                    if hit := self.lookup(fn.imports[name]):
                        if hit[0] == "function":
                            follow(hit)
                        elif hit[0] == "constant" and hit[2] in hit[1].written:
                            return f"reads module state `{name}` at line {line}", []
                    elif id(node) not in inner and not self.in_project(fn.imports[name]) and fn.imports[name] in _STATE_ATTRIBUTES:
                        return f"reads `{fn.imports[name]}` at line {line}", []
                elif name in _EFFECT_BUILTINS:
                    return f"uses `{name}` at line {line}", []
                elif not (name in module.classes or name in module.constants or hasattr(builtins, name) or name in {"__name__", "__file__", "__doc__"}):
                    return f"reads `{name}`, which is not defined here, at line {line}", []
            elif isinstance(node, ast.Attribute) and id(node) not in callee_nodes and fn.qualified(node) in _STATE_ATTRIBUTES:
                return f"reads `{fn.qualified(node)}` at line {line}", []
        return "", callees

    # ---- who uses a function ------------------------------------------------

    def resolve_use(self, module: _Module, imports: dict[str, str], node: ast.AST) -> _Function | None:
        """The project function that a name or ``module.name`` means."""
        dotted = _name(node)
        if not dotted:
            return None
        head, _, attr = dotted.rpartition(".")
        if head in module.classes and attr in module.methods[head]:
            return module.methods[head][attr]
        if dotted in module.functions:
            return module.functions[dotted]
        head, dot, tail = dotted.partition(".")
        if head not in imports:
            return None
        hit = self.lookup(imports[head] + dot + tail)
        return hit[1].functions[hit[2]] if hit and hit[0] == "function" else None

    def read_uses(self) -> None:
        """Fill ``callers`` (one hop) and ``orders``."""
        callers: dict[_Function, dict[tuple[str, str], PropertyCaller]] = defaultdict(dict)
        orders: dict[_Function, tuple[str, PropertyCaller]] = {}
        for module in self.modules.values():
            for stmt in module.tree.body:
                holder = stmt.name if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else "(module code)"
                imports = {**module.imports, **_imports(list(ast.walk(stmt)), module.package)}
                for node in ast.walk(stmt):
                    if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
                        used = self.resolve_use(module, imports, node)
                        if used and not (used.module is module and used.name == holder):
                            callers[used].setdefault((module.rel, holder), PropertyCaller(name=holder, file=module.rel, line=node.lineno, depth=1))
                    if not isinstance(node, ast.Call) or _name(node.func).rsplit(".", 1)[-1] not in _SORTS:
                        continue
                    at = PropertyCaller(name=holder, file=module.rel, line=node.lineno, depth=1)
                    for kw in node.keywords:
                        if kw.arg != "key":
                            continue
                        value = kw.value
                        head = _name(value.func).partition(".")[0] if isinstance(value, ast.Call) else ""
                        if isinstance(value, ast.Call) and len(value.args) == 1 and imports.get(head, head) + _name(value.func)[len(head):] == "functools.cmp_to_key":
                            if used := self.resolve_use(module, imports, value.args[0]):
                                orders[used] = ("comparator", at)
                            continue
                        parts = [c.func for c in ast.walk(value.body) if isinstance(c, ast.Call)] if isinstance(value, ast.Lambda) else [value]
                        for part in parts:
                            if used := self.resolve_use(module, imports, part):
                                orders.setdefault(used, ("sort-key", at))
        self.callers = {fn: list(found.values()) for fn, found in callers.items()}
        self.orders = orders


# ---- shapes -------------------------------------------------------------


def _from(fn: _Function, param: str, node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
    """``node`` is the parameter, or a piece, an item or a cleaned copy of it."""
    if isinstance(node, ast.Subscript):
        return _from(fn, param, node.value, seen)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _CUTS:
        return _from(fn, param, node.func.value, seen)
    if isinstance(node, ast.BoolOp):
        return any(_from(fn, param, v, seen) for v in node.values)
    if isinstance(node, ast.Name):
        if node.id == param:
            return True
        values = [v for v in fn.bindings.get(node.id, ()) if v is not None]
        return node.id not in seen and bool(values) and any(_from(fn, param, v, seen | {node.id}) for v in values)
    return False


def _position(fn: _Function) -> str:
    """
    A scanner from a position, ``(text: str, i: int) -> int``: it reads ``text`` at ``i`` and says where it stopped.
    The position must start a slice or be an index, so a cut to a length (``text[:width]``) is not one.
    """
    if len(fn.params) != 2 or fn.required != 2 or fn.returns != "int" and not re.fullmatch(r"tuple\[.*\bint\]", fn.returns):
        return ""
    text, at = (p.arg for p in fn.params)
    if _type(fn.params[0].annotation) not in {"str", "bytes"} or _type(fn.params[1].annotation) != "int":
        return ""

    def positions(node: ast.AST | None, seen: frozenset[str] = frozenset()) -> bool:
        if node is None:
            return False
        for part in ast.walk(node):
            if isinstance(part, ast.Name) and part.id == at:
                return True
            if isinstance(part, ast.Name) and part.id not in seen and any(positions(v, seen | {part.id}) for v in fn.bindings.get(part.id, ()) if v is not None):
                return True
        return False

    for node in fn.nodes:
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == text:
            index = node.slice.lower if isinstance(node.slice, ast.Slice) else node.slice
            if positions(index):
                return f"reads `{text}` from position `{at}` at line {node.lineno}"
    return ""


def _lookup(fn: _Function) -> bool:
    """
    A method that only fetches from its own tables: every result is ``None`` or an entry of ``self.x``.
    It splits a dotted name to find a key, and "never raises" says nothing about it.
    """
    def fetched(node: ast.expr | None) -> bool:
        if node is None or isinstance(node, ast.Constant) and node.value is None:
            return True
        if isinstance(node, ast.IfExp):
            return fetched(node.body) and fetched(node.orelse)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            node = node.func.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            return False
        return isinstance(node, ast.Attribute) and _name(node.value) == fn.receiver

    returns = [node.value for node in fn.nodes if isinstance(node, ast.Return)]
    return bool(fn.receiver) and bool(returns) and all(fetched(value) for value in returns)


def _parser(fn: _Function, project: _Project) -> str:
    """
    How ``fn`` splits, matches, decodes or scans its first parameter (``str``, ``bytes`` or lines of text), or empty.
    Text to text is a transform, and counts only when it walks the input character by character.
    """
    if not fn.params or not fn.accepts_one() or _lookup(fn):
        return ""
    text_in = _present(_type(fn.params[0].annotation))
    if text_in not in {"str", "bytes", "list[str]"}:
        return ""
    if not _known(fn.returns) or fn.returns == "bool" or fn.returns.startswith(("Literal[", "TypeGuard[", "TypeIs[")):
        return ""
    param = fn.params[0].arg
    transform = fn.returns == text_in

    def from_text(node: ast.AST) -> bool:
        return _from(fn, param, node)

    for node in () if transform else fn.nodes:
        if not isinstance(node, ast.Call):
            continue
        func, name = node.func, fn.qualified(node.func)
        read = f"on `{param}` at line {node.lineno}"
        if isinstance(func, ast.Attribute) and func.attr in _SPLITS and from_text(func.value):
            return f"`.{func.attr}` {read}"
        if name.startswith("re.") and (at := _REGEX.get(name[3:])) is not None and len(node.args) > at and from_text(node.args[at]):
            return f"`{name}` {read}"
        if isinstance(func, ast.Attribute) and func.attr in _REGEX and isinstance(func.value, ast.Name):
            at = _REGEX[func.attr] - 1
            if project.compiled(fn, func.value.id) and len(node.args) > at and from_text(node.args[at]):
                return f"`{func.value.id}.{func.attr}` {read}"
        if name in _DECODERS and node.args and from_text(node.args[0]):
            return f"`{name}` {read}"
    if text_in == "list[str]" or _base(fn.returns) in {"int", "float"}:
        return ""

    def indexed(node: ast.AST, seen: frozenset[str] = frozenset()) -> bool:
        if isinstance(node, ast.Subscript):
            return any(isinstance(part, ast.Name) for part in ast.walk(node.slice)) and from_text(node.value)
        if isinstance(node, ast.Name) and node.id not in seen:
            values = [v for v in fn.bindings.get(node.id, ()) if v is not None]
            return bool(values) and all(indexed(v, seen | {node.id}) for v in values)
        return False

    tests = {
        check.lineno: check
        for loop in fn.nodes
        if isinstance(loop, (ast.For, ast.While))
        for check in ast.walk(loop)
        if isinstance(check, ast.Compare) and any(indexed(part) for part in (check.left, *check.comparators))
    }
    return f"reads `{param}` by index at line {min(tests)}" if len(tests) >= 3 else ""


def _target(
    fn: _Function, shape: Shape, evidence: str, callers: list[PropertyCaller], *, partner: _Function | None = None,
    call: str | None = None,
) -> Target:
    return Target(
        **fn.place().model_dump(), shape=shape, partner=partner.place() if partner else None, call=call,
        signature=f"({ast.unparse(fn.node.args)}) -> {fn.returns}", evidence=evidence,
        nullable=shape == "comparator" and "None" in _options(_type(fn.params[0].annotation)),
        returns=fn.returns, callers=callers,
    )


def _pairs(functions: dict[str, _Function]) -> Iterator[tuple[_Function, _Function, str]]:
    """``(decoder, encoder, "A → B → A")`` for functions of one module, or methods of one class, named and typed as inverses."""
    by_shape = {_verb(name): fn for name, fn in functions.items()}
    paired: set[_Function] = set()
    for (verb, noun), fn in by_shape.items():
        if fn in paired or not fn.params or not fn.accepts_one():
            continue
        input_, output = _type(fn.params[0].annotation), _present(fn.returns)
        if not _known(input_) or not _known(output) or input_ == output:
            continue
        for encoder in _INVERSES.get(verb, ()):
            partner = by_shape.get((encoder, noun))
            if partner is None or partner in paired or not partner.params or not partner.accepts_one():
                continue
            if _present(partner.returns) == input_ and _type(partner.params[0].annotation) == output:
                paired.update((fn, partner))
                yield fn, partner, f"{input_} → {output} → {input_}"
                break


def _candidates(module: _Module, project: _Project) -> Iterator[tuple[_Function, Shape, str, _Function | None]]:
    """``(function, shape, evidence, partner)``: each function's and method's first shape, a pair first."""
    paired: set[_Function] = set()
    for group in (module.functions, *module.methods.values()):
        for decoder, encoder, evidence in _pairs(group):
            paired.update((decoder, encoder))
            yield decoder, "round-trip", evidence, encoder
    for fn in _all_functions(module):
        if fn in paired or not fn.params or not _known(fn.returns):
            continue
        first = _type(fn.params[0].annotation)
        order, at = project.orders.get(fn, ("", None))
        if order == "comparator" and at:
            body = fn.body_after_docstring()
            if (len(fn.params) == 2 and _known(first) and first == _type(fn.params[1].annotation)
                    and fn.returns in {"int", "float"} and not (len(body) == 1 and isinstance(body[0], ast.Return))):
                yield fn, "comparator", f"passed to a sort at {at.file}:{at.line}", None
        elif order and at and fn.accepts_one() and _known(first):
            yield fn, "sort-key", f"a sort key at {at.file}:{at.line}", None
        elif _verb(fn.name)[0] in _CLEANUP and fn.accepts_one() and _known(first) and first == fn.returns:
            yield fn, "idempotent", f"its first parameter and its result are both `{first}`", None
        elif evidence := _parser(fn, project) or _position(fn):
            yield fn, "parser", evidence, None


def _all_functions(module: _Module) -> Iterator[_Function]:
    """The module's functions, then its methods other than constructors."""
    yield from module.functions.values()
    for methods in module.methods.values():
        yield from (fn for name, fn in methods.items() if name not in _CONSTRUCTORS)


def read(root: Path, files: list[Path]) -> Found:
    """The targets in the Python ``files`` under ``root``."""
    trees: dict[Path, ast.Module] = {}
    unread: dict[str, str] = {}
    for path in files:
        try:
            trees[path] = ast.parse(path.read_bytes(), filename=str(path))
        except (OSError, SyntaxError, ValueError, RecursionError) as exc:
            unread[str(path)] = f"Python {type(exc).__name__}"
    project = _Project(root, trees)
    project.read_uses()
    targets: list[Target] = []
    unannotated = 0
    for module in project.modules.values():
        unannotated += sum(not fn.annotated() for fn in _all_functions(module))
        for fn, shape, evidence, partner in _candidates(module, project):
            if project.impure(fn) or partner and project.impure(partner):
                continue
            used = project.callers.get(fn, []) + (project.callers.get(partner, []) if partner else [])
            # A scanner's second argument, which the property has to draw too.
            call = fn.params[1].arg if shape == "parser" and len(fn.params) == 2 and fn.required == 2 else None
            targets.append(_target(fn, shape, evidence, used, partner=partner, call=call))
    return Found(
        targets=sorted(targets, key=lambda t: (t.file, t.line)),
        files=[module.rel for module in project.modules.values()],
        unread=unread,
        unannotated=unannotated,
    )
