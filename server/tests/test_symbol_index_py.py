from pathlib import Path

from app.services.symbols.index import build_symbol_index


def write(root: Path, rel: str, text: str = "") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def refs(index):
    return {(r.source, r.kind, r.target, r.resolution) for r in index.references}


def test_classes_methods_fields_and_self(tmp_path: Path):
    write(tmp_path, "app/__init__.py")
    write(
        tmp_path,
        "app/store.py",
        "\n".join(
            [
                "class Base:",
                "    def row(self): return 1",
                "",
                "class Store(Base):",
                "    count: int = 0",
                "    def __init__(self):",
                "        self.items = []",
                "    def bump(self, n=1):",
                "        self.count += n",
                "        self.save()",
                "        super().row()",
                "        Store.make()",
                "        return self.items",
                "    def save(self): return self.count",
                "    @staticmethod",
                "    def make(): return Store()",
                "    @property",
                "    def total(self): return self.count",
                "    @total.setter",
                "    def total(self, v): self.count = v",
                "    def split(self, spare):",
                "        self.low, (self.high, *self.rest) = Store()",
                "        self.low.bump()",
                "        return self.high, self.rest",
                "",
                "class Special(Store):",
                "    def reset(self):",
                "        self.items, self.own = [], 1",
                "",
                "store = Store()",
                "store.bump()",
            ]
        ),
    )
    idx = build_symbol_index(tmp_path, use_cache=False)
    s = idx.symbols
    assert s["app/store.py#Store.bump"].kind == "method" and s["app/store.py#Store.bump"].container == "app/store.py#Store"
    assert s["app/store.py#Store.count"].kind == "field"
    assert s["app/store.py#Store.items"].kind == "field" and s["app/store.py#Store.items"].line == 7
    assert s["app/store.py#store"].typed_as == "app/store.py#Store.()"
    assert s["app/store.py#Store"].bases == ["app/store.py#Base"]
    r = refs(idx)
    assert ("app/store.py#Store", "extends", "app/store.py#Base", "exact") in r
    assert ("app/store.py#Store.bump", "write", "app/store.py#Store.count", "exact") in r
    assert ("app/store.py#Store.bump", "call", "app/store.py#Store.save", "exact") in r
    assert ("app/store.py#Store.bump", "call", "app/store.py#Base.row", "exact") in r
    assert ("app/store.py#Store.bump", "call", "app/store.py#Store.make", "exact") in r
    assert ("app/store.py#Store.bump", "read", "app/store.py#Store.items", "exact") in r
    assert ("app/store.py#Store.make", "instantiate", "app/store.py#Store", "exact") in r
    assert ("app/store.py#Store.total", "write", "app/store.py#Store.count", "exact") in r
    assert ("app/store.py#store", "instantiate", "app/store.py#Store", "exact") in r
    assert ("app/store.py", "call", "app/store.py#Store.bump", "typed") in r
    # An unpacked target is a field too, and the right side is not its value.
    assert {(k, t.partition("#")[2]) for src, k, t, _r in r if src == "app/store.py#Store.split"} == {
        ("write", "Store.low"),
        ("write", "Store.high"),
        ("write", "Store.rest"),
        ("read", "Store.low"),
        ("read", "Store.high"),
        ("read", "Store.rest"),
        ("instantiate", "Store"),
        ("call", "Store.bump"),
    }
    assert s["app/store.py#Store.low"].kind == "field" and s["app/store.py#Store.low"].typed_as is None
    assert ("app/store.py#Store.split", "call", "app/store.py#Store.bump", "name") in r
    # Where a base has the member, an unpacking writes the inherited one.
    assert "app/store.py#Special.items" not in s
    assert {(k, t.partition("#")[2]) for src, k, t, _r in r if src == "app/store.py#Special.reset"} == {("write", "Store.items"), ("write", "Special.own")}
    # Only one `total` symbol for the getter and setter; the decorator names no reference.
    assert sum(1 for sym in s.values() if sym.name == "total") == 1


def test_cross_module_references_through_packages_and_init(tmp_path: Path):
    write(tmp_path, "pkg/__init__.py", "from .models import Node\n")
    write(tmp_path, "pkg/models.py", "class Node:\n    def walk(self): pass\n\nLIMIT = 3\n")
    write(tmp_path, "pkg/util/__init__.py", "from .log import log as note, Writer\nfrom . import log as logs\nfrom .base import *\nfrom outside import gone\n")
    write(tmp_path, "pkg/util/log.py", "def log(x): pass\nclass Writer:\n    def put_line(self): pass\n")
    write(tmp_path, "pkg/util/base.py", "class Base:\n    def walk_base(self): pass\n")
    write(
        tmp_path,
        "pkg/app.py",
        "\n".join(
            [
                "from pkg import Node",
                "from pkg import models",
                "import pkg.util.log as logging",
                "import pkg.util",
                "from typing import TYPE_CHECKING",
                "",
                "def run(n: Node) -> Node:",
                "    n.walk()",
                "    logging.log(models.LIMIT)",
                "    pkg.util.log.log(1)",
                "    models.LIMIT = 4",
                "    return Node()",
                "",
                "def local_import():",
                "    from pkg.models import LIMIT",
                "    return LIMIT",
                "",
                "class Sub(models.Node):",
                "    pass",
                "",
                "class Key: pass",
                "class Generic(Node[Key]):",
                "    def go(self): self.walk()",
                "class Dotted(models.Node[Key]):",
                "    def go(self): self.walk()",
                "class Made(local_import()[Key]): pass",
                "",
                "from pkg import util",
                "def through():",
                "    util.note(1)",
                "    util.logs.log(1)",
                "    util.Writer.put_line(None)",
                "    util.Writer()",
                "    util.gone()",
                "class Starred(util.Base):",
                "    def go(self): self.walk_base()",
            ]
        ),
    )
    idx = build_symbol_index(tmp_path, use_cache=False)
    r = refs(idx)
    assert ("pkg/app.py#run", "type", "pkg/models.py#Node", "exact") in r
    assert ("pkg/app.py#run", "call", "pkg/models.py#Node.walk", "typed") in r
    assert ("pkg/app.py#run", "call", "pkg/util/log.py#log", "exact") in r
    assert ("pkg/app.py#run", "read", "pkg/models.py#LIMIT", "exact") in r
    assert ("pkg/app.py#run", "write", "pkg/models.py#LIMIT", "exact") in r
    assert ("pkg/app.py#run", "instantiate", "pkg/models.py#Node", "exact") in r
    assert ("pkg/app.py#local_import", "read", "pkg/models.py#LIMIT", "exact") in r
    assert ("pkg/app.py#Sub", "extends", "pkg/models.py#Node", "exact") in r
    # `Node[Key]` extends Node, whose members it inherits, and reads Key.
    for sub in ("Sub", "Generic", "Dotted"):
        assert idx.symbols[f"pkg/app.py#{sub}"].bases == ["pkg/models.py#Node"]
    for sub in ("Generic", "Dotted"):
        assert {(k, t) for s, k, t, _r in r if s == f"pkg/app.py#{sub}"} == {("extends", "pkg/models.py#Node"), ("read", "pkg/app.py#Key")}
        assert (f"pkg/app.py#{sub}.go", "call", "pkg/models.py#Node.walk", "exact") in r
    assert {(k, t) for s, k, t, _r in r if s == "pkg/app.py#Made"} == {("call", "pkg/app.py#local_import"), ("read", "pkg/app.py#Key")}
    # A name used through its package is the one that the package re-exports, under the name its module gives it.
    assert {(k, t, how) for s, k, t, how in r if s == "pkg/app.py#through"} == {
        ("call", "pkg/util/log.py#log", "exact"),
        ("read", "pkg/util/log.py#Writer", "exact"),
        ("instantiate", "pkg/util/log.py#Writer", "exact"),
        ("call", "pkg/util/log.py#Writer.put_line", "typed"),
    }
    assert ("pkg/app.py#Starred", "extends", "pkg/util/base.py#Base", "exact") in r
    assert ("pkg/app.py#Starred.go", "call", "pkg/util/base.py#Base.walk_base", "exact") in r


def test_a_package_star_re_export_leads_to_the_one_module_that_defines_the_name(tmp_path: Path):
    write(
        tmp_path,
        "pkg/__init__.py",
        "from .base import *\nfrom .crud import *\nfrom .twin import *\nfrom .listed import *\nfrom .computed import *\nfrom .again import *\n",
    )
    write(tmp_path, "pkg/root.py", "class Root:\n    def go(self): pass\n")
    # Root comes through two modules, one of which imports it back from the package: still one definition.
    write(tmp_path, "pkg/base.py", "from .root import Root\nclass Twice: pass\nclass _Hidden: pass\n")
    write(tmp_path, "pkg/crud.py", "from . import Root\nfrom outside import Ext\nclass Crud(Root): pass\ndef make(): return Crud()\n")
    write(tmp_path, "pkg/twin.py", "class Twice: pass\nclass Ext: pass\n")
    write(tmp_path, "pkg/listed.py", "__all__ = ['_Shown']\nclass _Shown: pass\nclass Unlisted: pass\n")
    write(tmp_path, "pkg/computed.py", "__all__ = [n for n in dir()]\nclass Computed: pass\n")
    write(tmp_path, "pkg/again/__init__.py", "from .deep import *\n")
    write(tmp_path, "pkg/again/deep.py", "class Deep: pass\n")
    write(tmp_path, "lib/__init__.py", "from outside import *\nfrom .own import *\n")
    write(tmp_path, "lib/own.py", "class Own: pass\n")
    names = ["Root", "Crud", "Deep", "_Shown", "Twice", "Ext", "_Hidden", "Unlisted", "Computed"]
    write(
        tmp_path,
        "use.py",
        "\n".join(
            [
                f"from pkg import {', '.join(names)}",
                "from lib import Own",
                "from pkg import make",
                "def made():\n    x = make()\n    x.go()",
                *[f"class Sub{n}({n}):\n    def run(self): self.go()" for n in [*names, "Own"]],
            ]
        ),
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    # Twice and Ext have two definitions, one of them a library's, and the outside star or the computed list can change what Own and Computed are.
    assert {(s, t) for s, k, t, _r in r if k == "extends" and s.startswith("use.py")} == {
        ("use.py#SubRoot", "pkg/root.py#Root"),
        ("use.py#SubCrud", "pkg/crud.py#Crud"),
        ("use.py#SubDeep", "pkg/again/deep.py#Deep"),
        ("use.py#Sub_Shown", "pkg/listed.py#_Shown"),
    }
    assert {s for s, k, t, how in r if t == "pkg/root.py#Root.go" and how == "exact"} == {"use.py#SubRoot.run", "use.py#SubCrud.run"}
    # `x` is what make returns, which make does not say: `x.go()` is no use of make, and Root.go is a guess.
    assert {(k, t, how) for s, k, t, how in r if s == "use.py#made"} == {("call", "pkg/crud.py#make", "exact"), ("call", "pkg/root.py#Root.go", "name")}


def test_a_call_on_a_functions_result_uses_the_class_its_return_annotation_names(tmp_path: Path):
    write(tmp_path, "pkg/__init__.py", "from .makers import *\n")
    write(tmp_path, "pkg/makers.py", "from typing import Optional\nclass Store:\n    mate: 'Store'\n    def save(self): pass\n    def join(self): pass\ndef make() -> Optional['Store']: pass\n")
    # The `drop` that a guess by name would find.
    write(tmp_path, "far.py", "class Far:\n    def drop(self): pass\n")
    bodies = {
        "once": "x = make()",
        "maybe": "x = None\n    if a: x = make()\n    if x: x = None",
        "unpacked": "x, y = make()",
        "added": "x = a\n    x += make()",
        "looped": "for x in a: pass\n    x = make()",
        "either": "x = a.b()\n    if a: x = make()",
        "opened": "x = make()\n    with a as x: pass",
        "walrus": "if (x := a): pass\n    x = make()",
        "bare": "x = unsaid()",
        "awaitable": "x = later()",
        "wrapped": "x = changed()",
        "twice": "x = overloaded()",
        "cached": "x = kept()",
    }
    write(
        tmp_path,
        "use.py",
        "\n".join(
            [
                "import functools, far",
                "from pkg import make, Store",
                "def quoted(a: 'far.Far'): pass",
                "def unsaid(): return Store()",
                "async def later() -> Store: pass",
                "def deco(fn): pass",
                "@deco",
                "def changed() -> Store: pass",
                "def overloaded(a: int) -> Store: pass",
                "def overloaded(a: str) -> str: pass",
                "@functools.lru_cache(maxsize=1)",
                "def kept() -> Store: pass",
                *[f"def {name}(a):\n    {body}\n    x.save()\n    x.drop()\n    x.name = 1\n    x.mate.join()" for name, body in bodies.items()],
            ]
        ),
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    for member in ("save", "join"):  # `join` is called on x.mate, a Store too
        typed = {(s, k) for s, k, t, how in r if t == f"pkg/makers.py#Store.{member}" and how == "typed"}
        assert typed == {(f"use.py#{name}", "call") for name in ("once", "maybe", "cached")}
    assert ("use.py#quoted", "type", "far.py#Far", "exact") in r
    # Where the class is known, it has no `drop`; else the one `drop` of the index stays a guess.
    assert {s for s, _k, t, how in r if t == "far.py#Far.drop" and how == "name"} == {f"use.py#{name}" for name in bodies if name not in ("once", "maybe", "cached")}
    assert {(k, t, how) for s, k, t, how in r if s in {f"use.py#{name}" for name in bodies} and not t.endswith((".save", ".mate", ".join", ".drop"))} == {
        ("call", t, "exact") for t in ("pkg/makers.py#make", "use.py#unsaid", "use.py#later", "use.py#changed", "use.py#overloaded", "use.py#kept")
    }


def test_a_call_and_a_module_variable_have_the_class_that_the_function_returns(tmp_path: Path):
    write(tmp_path, "pkg/__init__.py", "from .run import manager, settings\n")
    write(
        tmp_path,
        "pkg/run.py",
        "\n".join(
            [
                "class Clock:",
                "    def tick(self): pass",
                "class Settings:",
                "    clock: Clock",
                "    SECRET = 1",
                "    def load(self): pass",
                "    def copy(self) -> 'Settings': pass",
                "def get_settings() -> Settings: pass",
                "def unsaid(): pass",
                "settings = get_settings()",
                "manager = Settings()",
                "def inside(): return settings.SECRET",
            ]
        ),
    )
    # The `drop` that a guess by name finds.
    write(tmp_path, "far.py", "class Far:\n    def drop(self): pass\n")
    bodies = {
        "through_module": "x = run.get_settings()\n    x.load()\n    x.SECRET\n    x.clock.tick()\n    x.drop()",
        "direct": "get_settings().load()\n    get_settings().SECRET\n    run.get_settings().clock.tick()\n    get_settings().drop()",
        "variable": "settings.load()\n    settings.SECRET\n    settings.clock.tick()",
        "through_package": "pkg.manager.load()\n    pkg.manager.SECRET\n    pkg.settings.clock.tick()",
        "own_variable": "local.load()\n    local.SECRET\n    local.clock.tick()",
        "annotated_through_module": "dotted().load()\n    dotted().SECRET\n    dotted().clock.tick()",
        "through_class": "Settings.copy(a).load()\n    x = run.Settings.copy(a)\n    x.SECRET\n    x.clock.tick()",
        "constructed": "Settings().load()\n    run.Settings().SECRET\n    Settings().clock.tick()",
    }
    unknown = {
        "unsaid_result": "x = run.unsaid()\n    x.SECRET\n    x.drop()",
        "unsaid_direct": "run.unsaid().SECRET\n    run.unsaid().drop()",
        "other_value": "x = run.get_settings()\n    if a: x = a.b()\n    x.SECRET\n    x.drop()",
        "called_variable": "x = settings()\n    x.SECRET\n    settings().SECRET\n    settings().drop()",
    }
    write(
        tmp_path,
        "use.py",
        "\n".join(["import pkg", "from pkg import run, settings", "from pkg.run import get_settings, Settings", "local = run.get_settings()", "def dotted() -> run.Settings: pass", *[f"def {name}(a):\n    {body}" for name, body in {**bodies, **unknown}.items()]]),
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    for member in ("Settings.load", "Settings.SECRET", "Clock.tick"):
        assert {s for s, _k, t, how in r if t == f"pkg/run.py#{member}" and how == "typed"} == {f"use.py#{name}" for name in bodies} | ({"pkg/run.py#inside"} if member == "Settings.SECRET" else set())
    # The class is known and has no `drop`; without a class, `drop` stays a guess.
    assert {s for s, _k, t, how in r if t == "far.py#Far.drop" and how == "name"} == {f"use.py#{name}" for name in unknown}
    # The variable itself is used too: without that, it looks like code to delete.
    for variable, users in {
        "pkg/run.py#settings": {"pkg/run.py#inside", "use.py#variable", "use.py#through_package", "use.py#called_variable"},
        "pkg/run.py#manager": {"use.py#through_package"},
        "use.py#local": {"use.py#own_variable"},
    }.items():
        assert {s for s, _k, t, how in r if t == variable and how == "exact"} == users


def test_the_class_that_an_expression_holds_comes_from_annotations_along_its_path(tmp_path: Path):
    write(
        tmp_path,
        "m.py",
        """
import functools
from typing import Annotated, Optional, Self
class Item:
    def use(self): pass
    @classmethod
    def parse(cls) -> "Item": pass
    @staticmethod
    def blank() -> "Item | None": pass
    @classmethod
    def same(cls) -> Self: pass
class Special(Item):
    def extra(self): pass
class Other:
    def use(self): pass
class Repo:
    late: "Item"
    class Kind:
        def use(self): pass
    def get(self) -> Item: pass
    async def fetch(self) -> Optional[Item]: pass
    @property
    def first(self) -> Item: pass
    @first.setter
    def first(self, value): pass
    @functools.cached_property
    def last(self) -> Item: pass
    @property
    def me(self) -> "Self | None": pass
    @changed
    def odd(self) -> Item: pass
def make() -> Item: pass
async def make_later() -> Item: pass
later: "Later | None" = None
class Later:
    def use(self): pass
""",
    )
    # What `x` is, in a method of a class with these fields, and the class whose `use` runs (None: not known).
    cases = {
        "a: m.Item": ("a", "Item"),
        "b: Optional[m.Item]": ("b", "Item"),
        "c: 'm.Item | None' = None": ("c", "Item"),
        "d: Annotated[m.Item, 1]": ("d", "Item"),
        "e: list[m.Item]": ("e", None),
        "f: m.Item | m.Other": ("f", None),
        "ag: m.Item[int]": ("ag", "Item"),
        "g": ("m.later", "Later"),
        "h": ("m.Item.parse()", "Item"),
        "i": ("m.Special.blank()", "Item"),
        "j": ("await m.make_later()", "Item"),
        "k": ("m.make_later()", None),
        "l": ("await m.make()", None),
        "n: m.Repo": ("await n.fetch()", "Item"),
        "o: m.Repo": ("o.fetch()", None),
        "p: m.Repo": ("p.get()", "Item"),
        "q: m.Repo": ("q.first", "Item"),
        "r: m.Repo": ("r.last", "Item"),
        "s: m.Repo": ("s.me.late", "Item"),
        "t: m.Repo": ("t.odd()", None),
        "u: m.Repo": ("u.get", None),
        "v": ("m.Repo.Kind()", "Repo.Kind"),
        "w": ("self.made", "Item"),
        "y": ("self.given", "Item"),
        "z": ("self.waited", "Item"),
        "aa": ("self.two", None),
        "ab": ("self.half", None),
        "ac": ("self.said", "Item"),
        "ad": ("self.twin().given", "Item"),
        "ae": ("self()", None),
        "af: m.Item": ("af()", None),
    }
    methods = []
    for i, (param, (value, _cls)) in enumerate(cases.items()):
        methods += [f"    async def direct{i}(self, {param}): ({value}).use()", f"    async def local{i}(self, {param}):", f"        one = {value}", "        two = one", "        two.use()"]
    write(
        tmp_path,
        "use.py",
        "\n".join(
            [
                "import m",
                "from typing import Annotated, Optional",
                "from m import Other as given",
                "class C:",
                "    async def __init__(self, given: m.Item, other):",
                "        self.made = None",
                "        self.made = m.make()",
                "        self.given = given",
                "        self.waited = await m.make_later()",
                "        self.two = m.make()",
                "        self.two = m.Other()",
                "        self.half, b = m.make()",
                "        self.said: m.Item = other()",
                "        self.said = other",
                "    def twin(self) -> 'C': pass",
                *methods,
                "def loops():",
                "    x = m.make()",
                "    x = x.next",
                "    x.use()",
                "def typed_twice():",
                "    x: m.Item | None = None",
                "    x = m.unknown()",
                "    x.use()",
                "def one_class(a):",
                "    x = m.Item.parse()",
                "    if a: x = m.make()",
                "    x.use()",
                "def two_classes(a):",
                "    x = m.Item.parse()",
                "    if a: x = m.Repo.Kind()",
                "    x.use()",
                "def on_the_subclass(): m.Special.same().extra()",
            ]
        ),
    )
    write(tmp_path, "match.py", "import m\nfrom m import Repo\ndef f(a):\n    match a:\n        case m.Repo.first | Repo.last: pass\n")
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    assert {t for s, _k, t, _how in r if s == "match.py#f"} == {"m.py", "m.py#Repo", "m.py#Repo.first", "m.py#Repo.last"}
    used = {s.partition("#")[2]: t.partition("#")[2].removesuffix(".use") for s, _k, t, how in r if t.endswith(".use")}
    wanted = {f"C.{way}{i}": cls for i, (_value, cls) in enumerate(cases.values()) for way in ("direct", "local") if cls is not None}
    assert used == wanted | {"typed_twice": "Item", "one_class": "Item", "two_classes": "Repo.Kind"}
    assert ("use.py#on_the_subclass", "call", "m.py#Special.extra", "typed") in r


def test_a_member_is_not_guessed_by_name_on_a_library_class_or_into_a_file_that_nothing_can_import(tmp_path: Path):
    write(tmp_path, "worker.py", "class Worker:\n    def halt(self): pass\n    def rest(self): pass\n")
    write(tmp_path, "migrations/0002_flag.py", "class Migration:\n    atomic = False\nclass Own:\n    def near(self): pass\ndef own(x): x.near()\n")
    # With no pytest settings in the index, `import fakes` leads nowhere, but it is no library.
    write(tmp_path, "checks/fakes.py", "class Fake:\n    def answer(self): pass\n")
    write(tmp_path, "checks/test_it.py", "from fakes import Fake\ndef fake() -> Fake: pass\ndef test_it(): fake().answer()\n")
    write(
        tmp_path,
        "use.py",
        """
import subprocess
from subprocess import Popen
from typing import Any
from django.db import transaction
def start() -> Popen | None: pass
def start_dotted() -> subprocess.Popen: pass
def anything() -> Any: pass
def unknown(): pass
def same[T](x: T) -> T: pass
def type_parameter(a): same(a).halt()
def library(): start().halt()
def library_local():
    x = start_dotted()
    x.halt()
def guess(): anything().halt()
def guess_local():
    x = unknown()
    x.rest()
def flag(): transaction.atomic()
""",
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    assert {(s, t) for s, _k, t, how in r if how == "name"} == {
        ("use.py#guess", "worker.py#Worker.halt"),
        ("use.py#type_parameter", "worker.py#Worker.halt"),
        ("checks/test_it.py#test_it", "checks/fakes.py#Fake.answer"),
        ("use.py#guess_local", "worker.py#Worker.rest"),
        ("migrations/0002_flag.py#own", "migrations/0002_flag.py#Own.near"),
    }


def test_a_file_with_no_module_name_uses_the_modules_it_imports(tmp_path: Path):
    write(tmp_path, "pyproject.toml", "")
    write(tmp_path, "app/__init__.py", "")
    write(tmp_path, "app/enums.py", "class Status:\n    open = 1\ndef go(): pass\n")
    write(tmp_path, "app/models.py", "from .enums import Status\n")
    write(tmp_path, "helper.py", "def beside(): pass\n")
    write(tmp_path, "my-scripts/helper.py", "def beside(): pass\n")
    write(tmp_path, "my-scripts/run-it.py", "import app.enums, helper\nfrom app.models import Status\ndef own(): pass\napp.enums.go()\nhelper.beside()\nStatus.open\nown()\n")
    write(tmp_path, "main.py", "from helper import beside\nbeside()\n")
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    script = "my-scripts/run-it.py"
    assert {(k, t) for s, k, t, how in r if s == script} == {("call", "app/enums.py#go"), ("call", "my-scripts/helper.py#beside"), ("read", "app/enums.py#Status.open"), ("call", f"{script}#own")}
    assert {t for s, _k, t, _how in r if s == "main.py"} == {"helper.py#beside"}


def test_a_package_name_is_the_submodule_only_when_its_init_does_not_bind_it(tmp_path: Path):
    write(tmp_path, "pkg/__init__.py", "from .same import same\nfrom . import plain\nfrom .starred import *\nfrom .deep import inner\nfrom .gone import gone\n")
    write(tmp_path, "pkg/deep/__init__.py", "from .inner import inner\n")
    for name in ("same", "plain", "starred", "deep/inner", "unbound"):
        write(tmp_path, f"pkg/{name}.py", f"def {name.rpartition('/')[2]}(): pass\n")
    write(tmp_path, "pkg/gone.py", "import sys\n")
    write(tmp_path, "top.py", "from pkg import *\n")
    write(tmp_path, "over/__init__.py", "from top import *\n")
    write(tmp_path, "space/leaf.py", "def go(): pass\n")  # a folder with no `__init__`
    write(tmp_path, "starred.py", "from over import same, plain\nfrom space import leaf\ndef f():\n    same()\n    plain.plain()\n    leaf.go()\n")
    names = ("same", "starred", "inner")
    write(tmp_path, "direct.py", "from pkg import same, starred, inner, plain, unbound, gone\ndef f():\n    same()\n    starred()\n    inner()\n    plain.plain()\n    unbound.unbound()\n    gone.sys\n    return gone\n")
    write(tmp_path, "dotted.py", "import pkg\nfrom pkg.same import same as own\ndef f():\n    own()\n    pkg.starred()\n    pkg.deep.inner()\n    pkg.plain.plain()\n    pkg.unbound.unbound()\n")
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    called = {f"pkg/{'deep/' if n == 'inner' else ''}{n}.py#{n}" for n in (*names, "plain", "unbound")}
    assert {t for s, k, t, _how in r if s == "dotted.py#f"} == called
    assert {t for s, k, t, _how in r if s == "starred.py#f"} == {"pkg/same.py#same", "pkg/plain.py#plain", "space/leaf.py#go"}
    assert {t for s, k, t, _how in r if s == "direct.py#f"} == called | {"pkg/gone.py"}


def test_a_member_declared_for_the_type_checker_only_leads_to_the_one_that_runs(tmp_path: Path):
    write(
        tmp_path,
        "f.py",
        "\n".join(
            [
                "from typing import TYPE_CHECKING",
                "class Repo:",
                "    def __init__(self): self.session = 1",
                "    def filters(self): pass",
                "    def close(self): pass",
                "class Other:",
                "    def close(self): pass",
                "class Mixin:",
                "    if TYPE_CHECKING:",
                "        session: int",
                "        def filters(self): ...",
                "        def close(self): ...",
                "        def unknown(self): ...",
                "        def both(self): ...",
                "    else:",
                "        def both(self): pass",
                "    def run(self):",
                "        self.filters()",
                "        self.close()",
                "        self.unknown()",
                "        self.both()",
                "        return self.session",
                "class Middle(Mixin): pass",
                "class Recipes(Middle, Repo):",
                "    def go(self): self.filters()",
                "class Closed(Mixin, Other, Repo): pass",
                "def guessed(x): x.filters()",
            ]
        ),
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    # The declaration is still used, by the type checker: without that, it looks like code to delete.
    assert {(s, t) for s, k, t, _r in r if k == "type"} == {("f.py#Mixin.run", "f.py#Mixin.filters"), ("f.py#Mixin.run", "f.py#Mixin.session"), ("f.py#Recipes.go", "f.py#Mixin.filters")}
    # `close` runs in Repo or in Other, and nothing in the index has `unknown`: those calls stay on the declaration.
    assert {(s.partition("#")[2], k, t.partition("#")[2], how) for s, k, t, how in r if k in ("call", "read") and "TYPE_CHECKING" not in t} == {
        ("Mixin.run", "call", "Repo.filters", "exact"),
        ("Mixin.run", "read", "Repo.session", "exact"),
        ("Mixin.run", "call", "Mixin.close", "exact"),
        ("Mixin.run", "call", "Mixin.unknown", "exact"),
        ("Mixin.run", "call", "Mixin.both", "exact"),
        ("Recipes.go", "call", "Repo.filters", "exact"),
        ("guessed", "call", "Repo.filters", "name"),
    }


def test_scoping_globals_decorators_and_name_only_members(tmp_path: Path):
    write(tmp_path, "m.py", "class A:\n    def only(self): pass\n    def shared(self): pass\nclass B:\n    def shared(self): pass\n")
    write(
        tmp_path,
        "f.py",
        "\n".join(
            [
                "import functools",
                "import outside.deep as far, outside",
                "from outside import inner, session",
                "from outside.inner import thing",
                "try: import maybe",
                "except ImportError: maybe = None",
                "COUNT = 0",
                "def deco(fn): return fn",
                "@deco",
                "def bump():",
                "    global COUNT",
                "    COUNT += 1",
                "    COUNT = COUNT + 1",
                "def shadow():",
                "    COUNT = 5",
                "    return COUNT",
                "def members(x):",
                "    x.only()",
                "    session.only()",
                "    x.shared()",
                "    return x.items",
                "def external():",
                "    import other",
                "    outside.only()",
                "    far.only()",
                "    inner.only()",
                "    other.only()",
                "    return maybe",
                "@functools.lru_cache",
                "def cached(): return [c for c in COUNT]",
            ]
        ),
    )
    idx = build_symbol_index(tmp_path, use_cache=False)
    r = refs(idx)
    assert ("f.py#bump", "call", "f.py#deco", "exact") in r
    assert ("f.py#bump", "write", "f.py#COUNT", "exact") in r
    assert ("f.py#bump", "read", "f.py#COUNT", "exact") in r
    assert not any(s == "f.py#shadow" for s, _k, _t, _r in r)
    # `session`, a name from outside the index, can be an A.
    assert sum(x.target == "m.py#A.only" for x in idx.references) == 2
    assert ("f.py#members", "call", "m.py#A.only", "name") in r
    # A name of a module from outside the index is no member of a class in it.
    assert {(k, t) for s, k, t, _r in r if s == "f.py#external"} == {("read", "f.py#maybe")}
    assert not any(t.endswith("shared") or t.endswith("items") for _s, _k, t, _r in r)
    assert ("f.py#cached", "read", "f.py#COUNT", "exact") in r
    assert idx.symbols["f.py#COUNT"].exported and not idx.symbols["f.py#COUNT"].kind == "module"


def test_a_call_through_an_annotated_field_uses_the_fields_class(tmp_path: Path):
    write(tmp_path, "events.py", "class Event:\n    def dump(self): pass\n    def only(self): pass\n")
    write(tmp_path, "kinds.py", "class Far:\n    def go(self): pass\nclass Box:\n    far: Far\nbox: Box = Box()\n")
    write(
        tmp_path,
        "f.py",
        "\n".join(
            [
                "from typing import Optional",
                "from ext import Base",
                "import kinds",
                "class Item(Base):",
                "    def save(self): pass",
                "class Special(Item):",
                "    def narrow(self): pass",
                "class Form:",
                "    data: Item",
                "    maybe: Optional[Item] = None",
                "    also: Item | None = None",
                "    far: kinds.Far | None = None",
                "    loose = None",
                "def dumped(form: Form):",
                "    form.data.dump()",
                "    form.maybe.dump()",
                "    form.also.dump()",
                "    form.far.dump()",
                "def saved(form: Form): form.maybe.save()",
                "def narrowed(form: Form):",
                "    if isinstance(form.data, Special): form.data.narrow()",
                "def far(form: Form): form.far.go()",
                "def shared(): kinds.box.far.go()",
                "def guessed(form: Form): form.loose.only()",
            ]
        ),
    )
    r = refs(build_symbol_index(tmp_path, use_cache=False))
    # `dump` is the library base's: the one `dump` of the index is Event's, which no form holds.
    assert not any(t == "events.py#Event.dump" for _s, _k, t, _r in r)
    assert ("f.py#saved", "call", "f.py#Item.save", "typed") in r
    assert ("f.py#far", "call", "kinds.py#Far.go", "typed") in r
    assert ("f.py#shared", "call", "kinds.py#Far.go", "typed") in r
    assert ("f.py#narrowed", "call", "f.py#Special.narrow", "name") in r
    assert ("f.py#guessed", "call", "events.py#Event.only", "name") in r


def test_a_nested_function_uses_the_self_of_the_method_around_it(tmp_path: Path):
    write(
        tmp_path,
        "f.py",
        "\n".join(
            [
                "class Other:",
                "    def go(self): pass",
                "    def __enter__(self): pass",
                "class Dirs:",
                "    def go(self): pass",
                "class Job:",
                "    dirs: Dirs",
                "    def go(self): pass",
                "    def run(self):",
                "        def inner():",
                "            self.dirs.go()",
                "            return lambda: self.go()",
                "        def shadowed(self):",
                "            self.go()",
                "        def assigned():",
                "            self = make()",
                "            self.go()",
                "        def looped(xs):",
                "            return [self.go() for self in xs]",
                "        class Local:",
                "            def go(self): pass",
                "            def own(self): self.go()",
                "            def outer(this): self.go()",
                "        def imported():",
                "            import math as self",
                "            self.go()",
                "        def late():",
                "            def wrapper(): self.go()",
                "            class self: pass",
                "            return wrapper",
                "        def shared():",
                "            def wrapper(): self.go()",
                "            global self",
                "        return lambda xs: [self.go() for self in xs]",
                "    @classmethod",
                "    def build(cls):",
                "        def make(): cls.go()",
                "    @staticmethod",
                "    def plain(self):",
                "        def deep(): self.go()",
            ]
        ),
    )
    found = {(s.partition("#")[2], t.partition("#")[2], how) for s, k, t, how in refs(build_symbol_index(tmp_path, use_cache=False)) if k == "call"}
    assert ("Job.run.inner", "Dirs.go", "typed") in found
    assert {f for f in found if f[2] == "exact"} == {
        ("Job.run.inner", "Job.go", "exact"),
        ("Job.run.Local.own", "Job.run.Local.go", "exact"),
        ("Job.run.Local.outer", "Job.go", "exact"),
        ("Job.build.make", "Job.go", "exact"),
    }


def test_mixed_repo_indexes_both_languages(tmp_path: Path):
    write(tmp_path, "client/a.ts", "export function a() {}\n")
    write(tmp_path, "server/b.py", "def b(): pass\n")
    idx = build_symbol_index(tmp_path, use_cache=False)
    assert idx.symbols["client/a.ts#a"].language == "ts" and idx.symbols["server/b.py#b"].language == "py"
    assert idx.info().files == 2
