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
    assert s["app/store.py#store"].typed_as == "app/store.py#Store"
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
    write(tmp_path, "pkg/util/__init__.py")
    write(tmp_path, "pkg/util/log.py", "def log(x): pass\n")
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
    # `x` is what make returns: `x.go()` is no use of make.
    assert {(k, t, how) for s, k, t, how in r if s == "use.py#made"} == {("call", "pkg/crud.py#make", "exact"), ("call", "pkg/root.py#Root.go", "name")}


def test_scoping_globals_decorators_and_name_only_members(tmp_path: Path):
    write(tmp_path, "m.py", "class A:\n    def only(self): pass\n    def shared(self): pass\nclass B:\n    def shared(self): pass\n")
    write(
        tmp_path,
        "f.py",
        "\n".join(
            [
                "import functools",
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
                "    x.shared()",
                "    return x.items",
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
    assert ("f.py#members", "call", "m.py#A.only", "name") in r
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
