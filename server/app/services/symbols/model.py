"""
The symbol reference graph: declarations and the typed references between them.

Where the dependency graph (``services/deps``) records *module seams* (which
file imports what, refined to the top-level declaration that uses it), this
graph records *symbol seams*: every function, class, method, field, variable
and type, and each place one of them calls, instantiates, reads, writes,
extends or names another, inside a file as well as across files.

Ids are ``<file>#<qualified>``: ``src/store.ts#Store`` for a top-level
declaration (the same id the dependency graph gives it), ``src/store.ts#Store.bump``
for a member or a nested function. A file's module-level code is the node
``<file>`` of kind ``module``. TypeScript keeps types and values apart: when a
file declares a type-only ``A`` (interface, type alias) and a value-only ``A``
(variable, function), the value is ``src/a.ts#A`` and the type is
``src/a.ts#A@type``, and each reference names the one its position uses.

Every reference says how it was resolved, because a name-based extractor
cannot always be sure:

- ``exact``: through an import binding, a declaration in scope, ``this`` or a
  class-qualified member;
- ``typed``: through a type annotation or a ``new`` initializer on the receiver;
- ``name``: by member name alone, when exactly one member of the whole index
  has it. Shown, never trusted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional, Tuple

SymbolKind = Literal["function", "class", "method", "field", "variable", "type", "enum", "module"]
RefKind = Literal["call", "instantiate", "read", "write", "type", "extends", "implements", "http"]
Resolution = Literal["exact", "typed", "name"]

REF_KINDS: tuple[RefKind, ...] = ("call", "instantiate", "read", "write", "type", "extends", "implements", "http")

HTTP_METHODS = frozenset({"get", "post", "put", "delete", "patch", "options", "head"})
# Classes whose instances register routes; a variable holding one is a router, with its prefix.
ROUTER_CLASSES = frozenset({"APIRouter", "FastAPI", "Flask", "Blueprint"})

# Members every JavaScript or Python value may have. A `receiver.member` whose receiver is unknown and
# whose member is one of these is a library call until proven otherwise, never resolved by name.
BUILTIN_MEMBERS = frozenset(
    """
    length size name id type value key kind text data items children parent index count constructor prototype
    push pop shift unshift slice splice concat join reverse sort map filter reduce reduceRight forEach find findIndex
    findLast findLastIndex some every includes indexOf lastIndexOf flat flatMap fill copyWithin entries keys values at
    toString toLocaleString valueOf hasOwnProperty isPrototypeOf propertyIsEnumerable toJSON
    charAt charCodeAt codePointAt startsWith endsWith padStart padEnd trim trimStart trimEnd toUpperCase toLowerCase
    split replace replaceAll match matchAll search substring substr localeCompare normalize repeat
    get set has add delete clear
    then catch finally resolve reject all race any allSettled
    apply call bind
    test exec source flags lastIndex
    getTime getFullYear getMonth getDate getDay getHours getMinutes getSeconds toISOString
    log warn error info debug trace assert table group groupEnd time timeEnd
    stringify parse freeze assign create defineProperty getOwnPropertyNames getPrototypeOf
    addEventListener removeEventListener dispatchEvent querySelector querySelectorAll getAttribute setAttribute
    removeAttribute appendChild removeChild insertBefore classList style dataset textContent innerHTML
    focus blur click close open write read next done return throw
    append extend insert remove update copy items keys values get setdefault pop popitem clear sort reverse count
    index join split strip lstrip rstrip lower upper title startswith endswith format encode decode replace find
    isdigit isalpha read write readline readlines close flush seek tell exists is_file is_dir mkdir resolve relative_to
    parent stem suffix with_suffix with_name as_posix glob rglob iterdir
    readFileSync writeFileSync existsSync readdirSync statSync mkdirSync readFile writeFile dirname basename extname relative
    """.split()
)


@dataclass
class Symbol:
    id: str
    name: str
    kind: SymbolKind
    file: str  # repo-relative, forward slashes
    line: int
    end_line: int
    container: Optional[str] = None
    exported: bool = False
    language: str = "ts"
    # A variable's static type, as far as its declaration says: the symbol id of
    # the class it is an instance of (``new Store()``) or is annotated with.
    # Python: what a variable, field or property holds, as a path from a symbol id: `app/m.py#Item.()`
    # is what a call of Item gives, `app/m.py#store.get.await()` an awaited call of store's `get`.
    typed_as: Optional[str] = None
    # Python functions: what a call of it gives, and an awaited call of an `async def`, as its return
    # annotation says: a path as above, or "Self", an instance of the class that it is called on.
    returns: Optional[str] = None
    awaited: Optional[str] = None
    members: Dict[str, str] = field(default_factory=dict)  # member name → symbol id
    # Classes: the ids of the classes it extends (after resolution).
    bases: List[str] = field(default_factory=list)
    # A route handler: its methods (upper case), the path as decorated, and the router symbol it is registered on.
    http_methods: List[str] = field(default_factory=list)
    http_path: Optional[str] = None
    http_router: Optional[str] = None
    # Where the declaration's name is: (line, 1-based UTF-16 column), several when one id holds
    # same-named locals. TypeScript only; empty for Python.
    names: List[Tuple[int, int]] = field(default_factory=list)
    # A TypeScript class member declared `static`: it belongs to the class, not to an instance.
    static: bool = False

    @property
    def qualified(self) -> str:
        return self.id.partition("#")[2] if "#" in self.id else ""


# Python: a class that an annotation names and the index does not have, such as `requests.Session`. None of its members is a symbol.
OUTSIDE = Symbol("?", "?", "class", "?", 0, 0, language="py")


@dataclass
class Reference:
    source: str  # symbol id (or the file's module node)
    target: str  # symbol id
    kind: RefKind
    line: int
    resolution: Resolution = "exact"
    # An HTTP reference: the request as matched, `GET /api/items/{id}`.
    via: Optional[str] = None
    # A checker-bound reference: the identifier's 1-based UTF-16 columns, end exclusive. None from tree-sitter.
    column: Optional[int] = None
    end_column: Optional[int] = None


@dataclass
class DeclaredMember:
    """
    A member that a type or a base class declares, and the uses that reach whichever implementation the value has:
    `t.run()` where only a type `T` says what `t` is. Not a reference to any one implementation.
    """

    name: str  # with its owner, `T.run`
    file: str
    line: int
    references: List[Reference] = field(default_factory=list)
    # How many functions and class members are written in its place, this index's symbols or not.
    implementations: int = 0


@dataclass
class HttpRequest:
    """A client request seen in a symbol: `fetch("/api/x")`, `new URL("/api/x", …)`, `api.post("/x")`."""

    source: str
    line: int
    # Upper case, or None when the call does not say (a `new URL` whose fetch is elsewhere in the function).
    method: Optional[str]
    # Same-origin path with `${…}` segments as `*`; None for a method-only hint (`fetch(url, {method: "DELETE"})`).
    path: Optional[str]


@dataclass
class PendingMember:
    """``receiver.member`` seen while extracting, resolved once every file is indexed."""

    source: str
    file: str
    line: int
    kind: RefKind
    member: str
    # The receiver, when it resolved to a symbol: a variable (typed or not), a class, or a module.
    receiver: Optional[str]
    # Why the receiver is unknown: a parameter, a local, an expression ("props.s"). Or how the receiver, in Python
    # a path (`Symbol.typed_as`), says what the value is: "typed", "expression", or "mixed": a local
    # with several values, each a path, joined by "|"; only the first when another one is not known.
    receiver_note: str = ""
    # Python: the steps of the path between the receiver and this one, `("data",)` for `dump` in `form.data.dump()`.
    through: Tuple[str, ...] = ()


@dataclass
class FileSymbols:
    """What one file contributes before cross-file resolution."""

    file: str
    symbols: List[Symbol] = field(default_factory=list)
    references: List[Reference] = field(default_factory=list)
    pending: List[PendingMember] = field(default_factory=list)
    # Classes: class id → the base class expressions as written, resolved later.
    bases: Dict[str, List[str]] = field(default_factory=dict)
    # Python fields that only an unpacking declares (`self.a, self.b = f()`): dropped when a base class has the member.
    unpacked: List[str] = field(default_factory=list)
    # Python members declared only under `if TYPE_CHECKING:`: at run time another class has them.
    stubs: List[str] = field(default_factory=list)
    # Variables whose declared type names a symbol id already (resolved in-file).
    unresolved_members: int = 0
    # Routers declared in this file: symbol id → its prefix; and `A.include_router(B, prefix=…)`: (A id, B id, prefix).
    routers: Dict[str, str] = field(default_factory=dict)
    includes: List[Tuple[str, str, str]] = field(default_factory=list)
    requests: List[HttpRequest] = field(default_factory=list)
    # Calls a symbol makes to itself, (symbol id, line): no edge of the graph, kept for the flow reader.
    self_calls: List[Tuple[str, int]] = field(default_factory=list)
