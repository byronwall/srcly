import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.dataflow import engine as dataflow_engine
from app.services.dataflow.availability import ENGINE_DIR
from app.services.dataflow.engine import EngineRegistry


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.ts").write_text("export function a() { b(); }\nexport function b() {}\n", encoding="utf-8")
    (tmp_path / "src" / "a.test.ts").write_text('import { a } from "./a";\na();\n', encoding="utf-8")
    return tmp_path


def test_graph_answers_a_neighbourhood_with_camel_case_fields(client, repo):
    res = client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#b"})
    assert res.status_code == 200
    body = res.json()
    assert body["focus"] == "src/a.ts#b"
    assert {n["id"] for n in body["nodes"]} == {"src/a.ts#a", "src/a.ts#b"}
    focus = next(n for n in body["nodes"] if n["id"] == "src/a.ts#b")
    assert focus["inCount"] == 1 and focus["outCount"] == 0 and focus["hop"] == 0 and "endLine" in focus
    assert body["edges"] == [{"source": "src/a.ts#a", "target": "src/a.ts#b", "kind": "call", "lines": [1], "count": 1, "resolution": "exact"}]
    assert body["index"]["files"] == 2 and "builtMs" in body["index"]


def test_graph_hides_tests_on_request(client, repo):
    with_tests = client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#a"}).json()
    assert "src/a.test.ts" in {n["id"] for n in with_tests["nodes"]}
    assert next(n for n in with_tests["nodes"] if n["id"] == "src/a.test.ts")["isTest"] is True
    without = client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#a", "tests": "false"}).json()
    assert "src/a.test.ts" not in {n["id"] for n in without["nodes"]}


def test_graph_rejects_unknown_symbols_kinds_and_paths(client, repo):
    assert client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#zzz"}).status_code == 404
    assert client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#a", "kinds": "bogus"}).status_code == 400
    assert client.get("/api/symbols/graph", params={"path": str(repo / "nope"), "at": "x"}).status_code == 404
    assert client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#a", "hops": 9}).status_code == 422


def test_search(client, repo):
    body = client.get("/api/symbols/search", params={"path": str(repo), "q": "a"}).json()
    assert body["hits"][0]["id"] == "src/a.ts#a" and body["hits"][0]["inCount"] == 1
    assert body["index"]["symbols"] == 2


def test_graph_draws_members_and_opens_hops_on_request(client, tmp_path: Path):
    (tmp_path / "s.ts").write_text("export class S { m() {} }\nexport function a() { new S().m(); }\nexport function b() { a(); }\n", encoding="utf-8")
    body = client.get("/api/symbols/graph", params={"path": str(tmp_path), "at": "s.ts#S"}).json()
    hops = {n["id"]: n["hop"] for n in body["nodes"]}
    assert hops == {"s.ts#S": 0, "s.ts#S.m": 0, "s.ts#a": 1}
    opened = client.get("/api/symbols/graph", params={"path": str(tmp_path), "at": "s.ts#S", "more": "s.ts#a"}).json()
    assert "s.ts#b" in {n["id"] for n in opened["nodes"]}
    bare = client.get("/api/symbols/graph", params={"path": str(tmp_path), "at": "s.ts#S", "members": "false"}).json()
    assert {n["id"] for n in bare["nodes"]} == {"s.ts#S", "s.ts#a"}


def test_path(client, repo):
    body = client.get("/api/symbols/path", params={"path": str(repo), "from": "src/a.ts#a", "to": "src/a.ts#b"}).json()
    assert body["found"] and body["direction"] == "forward" and body["steps"] == 1
    assert [n["id"] for n in body["nodes"]] == ["src/a.ts#a", "src/a.ts#b"] and body["edges"][0]["lines"] == [1]
    assert client.get("/api/symbols/path", params={"path": str(repo), "from": "src/a.ts#a", "to": "src/a.ts#zzz"}).status_code == 404
    missing = client.get("/api/symbols/path", params={"path": str(repo), "from": "src/a.ts#b", "to": "src/a.test.ts", "tests": "false"}).json()
    assert missing["found"] is True  # the end itself may be a test file; only steps through tests are skipped


def test_stats(client, repo):
    body = client.get("/api/symbols/stats", params={"path": str(repo)}).json()
    assert body["unreferencedCount"] == 0 and body["testOnlyCount"] == 1  # `a` is called by the test file only
    assert {h["id"] for h in body["hubs"]} == {"src/a.ts#a", "src/a.ts#b"} and "unreferencedPrivate" in body
    node = next(n for n in client.get("/api/symbols/graph", params={"path": str(repo), "at": "src/a.ts#a"}).json()["nodes"] if n["id"] == "src/a.ts#a")
    assert node["refs"] == "tests"


def test_flows_follow_calls_from_roots_and_configured_groups(client, tmp_path: Path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "h.ts").write_text("export function h() {}\n", encoding="utf-8")
    (tmp_path / "lib" / "k.ts").write_text("export function k() {}\n", encoding="utf-8")
    (tmp_path / "ops.ts").write_text(
        'import { h } from "./lib/h";\nimport { k } from "./lib/k";\n'
        "export function opA() { h(); const cb = () => k(); cb(); }\n"
        "export function opB() { local(); }\nfunction local() {}\n",
        encoding="utf-8",
    )
    (tmp_path / "tools.ts").write_text(
        'import { opA, opB } from "./ops";\nexport function registerTools() { opA(); opB(); registerMore(); }\nexport function registerMore() { opA(); }\n',
        encoding="utf-8",
    )
    (tmp_path / "lonely.ts").write_text('import { h } from "./lib/h";\nimport { k } from "./lib/k";\nexport function lonely() { h(); k(); }\n', encoding="utf-8")
    (tmp_path / "lonely.test.ts").write_text('import { lonely } from "./lonely";\nlonely();\n', encoding="utf-8")
    (tmp_path / "srcly.toml").write_text('[flows]\n"Tools" = { called_by = ["tools.ts#register*"] }\n"Broken" = 3\n', encoding="utf-8")

    body = client.get("/api/symbols/flows", params={"path": str(tmp_path)}).json()
    # The configured group comes first and is the default; opB never leaves its file, so it is no flow.
    assert [(g["name"], g["source"], g["flows"], g["dropped"]) for g in body["groups"]] == [("Tools", "config", 1, 1), ("Entry points", "roots", 2, 0)]
    assert body["group"] == "Tools" and body["depth"] == 4
    [op] = body["flows"]
    # The callback's call to k() counts as opA's own.
    assert op["id"] == "ops.ts#opA" and op["files"] == [["ops.ts", 0], ["lib/h.ts", 1], ["lib/k.ts", 1]] and op["functions"] == 3
    assert any("Broken" in e for e in body["configErrors"])

    roots = client.get("/api/symbols/flows", params={"path": str(tmp_path), "group": "Entry points"}).json()
    # A caller in a test file doesn't stop lonely() from being an entry.
    assert {f["id"] for f in roots["flows"]} == {"tools.ts#registerTools", "lonely.ts#lonely"}
    assert roots["flows"][0]["id"] == "tools.ts#registerTools"
    # h.ts and k.ts are read by exactly the same two flows.
    assert roots["together"] == [{"files": ["lib/h.ts", "lib/k.ts"], "flows": 2}]
    assert client.get("/api/symbols/flows", params={"path": str(tmp_path), "group": "Nope"}).status_code == 404

    # One flow to read: each function once under its nearest caller, other calls point at it.
    tree = client.get("/api/symbols/flow", params={"path": str(tmp_path), "id": "tools.ts#registerTools"}).json()
    assert [(r["id"], r["depth"], r["state"], r["at"]) for r in tree["rows"]] == [
        ("tools.ts#registerTools", 0, "open", []),
        ("ops.ts#opA", 1, "open", [2]),
        ("lib/h.ts#h", 2, "open", [3]),
        ("lib/k.ts#k", 2, "open", [3]),
        ("ops.ts#opB", 1, "open", [2]),
        ("ops.ts#local", 2, "open", [4]),
        ("tools.ts#registerMore", 1, "open", [2]),
        ("ops.ts#opA", 2, "again", [3]),
    ]
    assert tree["rows"][1]["endLine"] == 3
    assert client.get("/api/symbols/flow", params={"path": str(tmp_path), "id": "ops.ts#nope"}).status_code == 404


def test_flows_follow_constructors_and_nested_registrars(client, tmp_path: Path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "w.ts").write_text('import { init } from "./i";\nexport class W { constructor() { init(); } }\n', encoding="utf-8")
    (tmp_path / "i.ts").write_text("export function init() {}\n", encoding="utf-8")
    (tmp_path / "f.ts").write_text('import { W } from "./w";\nexport function make() { return new W(); }\n', encoding="utf-8")
    (tmp_path / "r.ts").write_text(
        'import { make } from "./f";\nexport function register() { outer(); }\nexport function outer() { const registerTools = () => make(); registerTools(); }\n',
        encoding="utf-8",
    )
    (tmp_path / "srcly.toml").write_text('[flows]\n"Tools" = { called_by = ["r.ts#register", "r.ts#outer.registerTools"] }\n', encoding="utf-8")
    body = client.get("/api/symbols/flows", params={"path": str(tmp_path)}).json()
    # outer is a registrar (its nested registerTools matched), so only make() is an entry.
    assert [f["id"] for f in body["flows"]] == ["f.ts#make"]
    # new W() runs W's constructor, which reaches i.ts.
    assert body["flows"][0]["files"] == [["f.ts", 0], ["w.ts", 1], ["i.ts", 2]]
    roots = client.get("/api/symbols/flows", params={"path": str(tmp_path), "group": "Entry points"}).json()
    assert "w.ts#W.constructor" not in {f["id"] for f in roots["flows"]}


def test_flows_keep_constructed_classes_and_folder_globs(client, tmp_path: Path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "jobs" / "nested").mkdir(parents=True)
    (tmp_path / "plain.ts").write_text("export class Plain { size = 1; }\n", encoding="utf-8")
    (tmp_path / "py.py").write_text("class P:\n    def __init__(self):\n        pass\n    def constructor(self):\n        pass\n", encoding="utf-8")
    (tmp_path / "jobs" / "run.ts").write_text('import { Plain } from "../plain";\nexport function run() { return new Plain(); }\n', encoding="utf-8")
    (tmp_path / "jobs" / "nested" / "run.ts").write_text('import { Plain } from "../../plain";\nexport function run() { return new Plain(); }\n', encoding="utf-8")
    (tmp_path / "mk.py").write_text("from py import P\n\ndef mk():\n    return P()\n", encoding="utf-8")
    (tmp_path / "srcly.toml").write_text('[flows]\n"Jobs" = ["jobs/*.ts#run"]\n"Py" = ["mk.py#mk"]\n', encoding="utf-8")
    jobs = client.get("/api/symbols/flows", params={"path": str(tmp_path)}).json()
    # `*` stays in one folder; a class with no constructor still puts its file in the flow.
    assert [(f["id"], f["files"]) for f in jobs["flows"]] == [("jobs/run.ts#run", [["jobs/run.ts", 0], ["plain.ts", 1]])]
    py = client.get("/api/symbols/flows", params={"path": str(tmp_path), "group": "Py"}).json()
    assert py["flows"][0]["files"] == [["mk.py", 0], ["py.py", 1]] and py["flows"][0]["functions"] == 2


@pytest.fixture(params=["tree-sitter", "checker"])
def flow_repo(request, tmp_path: Path, monkeypatch):
    """A root whose flows are read once per binder: both must give the same call tree."""
    (tmp_path / ".git").mkdir()
    if request.param == "tree-sitter":
        yield tmp_path, "tree-sitter"  # no tsconfig: the checker cannot run
        return
    if shutil.which("node") is None or not (ENGINE_DIR / "node_modules" / "tsx").is_dir():
        pytest.skip("needs node and `cd engine && pnpm install`")
    (tmp_path / "tsconfig.json").write_text(
        '{ "compilerOptions": { "strict": true, "jsx": "preserve", "module": "esnext", "moduleResolution": "bundler", "target": "es2022", "experimentalDecorators": true, "noEmit": true }, "include": ["."] }',
        encoding="utf-8",
    )
    monkeypatch.setenv("SRCLY_ENGINE_DEV", "1")
    registry = EngineRegistry()
    monkeypatch.setattr(dataflow_engine, "registry", registry)
    try:
        yield tmp_path, "checker"
    finally:
        registry.close_all()


def _flows(client, flow_repo, **params):
    root, binder = flow_repo
    body = client.get("/api/symbols/flows", params={"path": str(root), **params}).json()
    assert body["index"]["binder"] == binder
    return {f["id"]: f for f in body["flows"]}


def test_flow_of_a_default_exported_arrow_component(client, flow_repo):
    # 644
    root, _ = flow_repo
    (root / "lib.ts").write_text("export function load() {}\n", encoding="utf-8")
    (root / "child.tsx").write_text('import { load } from "./lib";\nexport const Child = () => { load(); return null; };\n', encoding="utf-8")
    (root / "page.tsx").write_text('import { Child } from "./child";\nexport default () => <Child />;\n', encoding="utf-8")
    flows = _flows(client, flow_repo)
    # The page is the entry, not Child, and its flow reads all three files.
    assert list(flows) == ["page.tsx#default"]
    assert flows["page.tsx#default"]["files"] == [["page.tsx", 0], ["child.tsx", 1], ["lib.ts", 2]]


def test_flow_of_a_wrapped_default_component_and_an_anonymous_default_class(client, flow_repo):
    # 752
    root, _ = flow_repo
    (root / "lib.ts").write_text("export function load() {}\n", encoding="utf-8")
    (root / "memo.ts").write_text("export function memo<T>(c: T): T {\n  return c;\n}\n", encoding="utf-8")
    (root / "child.tsx").write_text('import { load } from "./lib";\nexport const Child = () => { load(); return null; };\n', encoding="utf-8")
    (root / "page.tsx").write_text('import { Child } from "./child";\nimport { memo } from "./memo";\nexport default memo(() => <Child />);\n', encoding="utf-8")
    (root / "base.ts").write_text('import { load } from "./lib";\nexport class Base {\n  constructor() {\n    load();\n  }\n}\n', encoding="utf-8")
    (root / "widget.ts").write_text('import { Base } from "./base";\nexport default class extends Base {}\n', encoding="utf-8")
    (root / "make.ts").write_text('import W from "./widget";\nexport function make() {\n  return new W();\n}\n', encoding="utf-8")
    flows = _flows(client, flow_repo)
    # The wrapped component is the page's entry; Child is reached from it.
    assert {f for f, _ in flows["page.tsx#default"]["files"]} == {"page.tsx", "memo.ts", "child.tsx", "lib.ts"}
    # `new W()` runs the anonymous class, which runs Base's constructor.
    assert [r[0] for r in _rows(client, flow_repo, "make.ts#make")] == ["make.ts#make", "widget.ts#default", "base.ts#Base.constructor", "lib.ts#load"]
    assert set(flows) == {"page.tsx#default", "make.ts#make"}


def test_flow_of_a_named_wrapped_component(client, flow_repo):
    # 1098
    root, _ = flow_repo
    (root / "lib.ts").write_text("export function load() {}\nexport function memo<T>(c: T): T {\n  return c;\n}\n", encoding="utf-8")
    (root / "child.tsx").write_text('import { load } from "./lib";\nexport const Child = () => { load(); return null; };\n', encoding="utf-8")
    (root / "page.tsx").write_text(
        'import { Child } from "./child";\nimport { memo } from "./lib";\nimport React from "react";\n'
        "export const Named = memo(() => <Child />);\n"
        "export const Twice = memo(memo(function Twice() { return <Child />; }));\n"
        "export const H4 = memo(() => <b>hi</b>);\n"
        "export const Dotted = React.memo(() => <Child />);\n"
        "export const Equal = memo(() => <Child />, sameProps);\n"
        'export const Icon = memo(Menu.Icon, "icon", { defaultProps: { get children() { return <Child />; } } });\n'
        "export const Item = memo(ark.li, { defaultProps: () => ({ children: <Child /> }) });\n"
        # Computed values, not components.
        "export const Route = memo({ component: () => <Child /> });\n"
        'export const Plain = memo(Menu.Icon, "icon", { defaultProps: { size: 1 } });\n'
        "export const rows = [1].map(() => <Child />);\n"
        "export const Rows = [1].map(() => <Child />);\n"
        "export const row = memo(() => <Child />);\n"
        "export const Total = memo(() => 1);\n"
        "export const Size = memo(memo(1));\n",
        encoding="utf-8",
    )
    flows = _flows(client, flow_repo)
    assert set(flows) == {f"page.tsx#{n}" for n in ("Named", "Twice", "H4", "Dotted", "Equal", "Icon", "Item")}
    assert {f for f, _ in flows["page.tsx#Named"]["files"]} == {"page.tsx", "lib.ts", "child.tsx"}
    assert ("child.tsx#Child", 1, "open", [4]) in _rows(client, flow_repo, "page.tsx#Named")


def _rows(client, flow_repo, entry):
    """A flow's rows as (id, depth, state, at). Every call line must be inside the span of the row that makes the call."""
    root, _ = flow_repo
    rows = client.get("/api/symbols/flow", params={"path": str(root), "id": entry}).json()["rows"]
    for n, row in enumerate(rows):
        if row["depth"] == 0:
            continue
        caller = next(r for r in reversed(rows[:n]) if r["depth"] == row["depth"] - 1 and r["state"] == "open")
        assert all(caller["line"] <= line <= caller["endLine"] for line in row["at"]), (caller, row)
    return [(r["id"], r["depth"], r["state"], r["at"]) for r in rows]


def test_flow_follows_an_arrow_function_class_field(client, flow_repo):
    # 645
    root, _ = flow_repo
    (root / "load.ts").write_text("export function load() {}\n", encoding="utf-8")
    (root / "worker.ts").write_text('import { load } from "./load";\nexport class Worker {\n  size = 1;\n  handle = () => load();\n}\n', encoding="utf-8")
    (root / "runner.ts").write_text('import { Worker } from "./worker";\nexport function run(worker: Worker) {\n  worker.handle();\n}\n', encoding="utf-8")
    assert _flows(client, flow_repo)["runner.ts#run"]["files"] == [["runner.ts", 0], ["worker.ts", 1], ["load.ts", 2]]
    assert _rows(client, flow_repo, "runner.ts#run") == [
        ("runner.ts#run", 0, "open", []),
        ("worker.ts#Worker.handle", 1, "open", [3]),
        ("load.ts#load", 2, "open", [4]),
    ]
    # A data field is no function to read.
    assert client.get("/api/symbols/flow", params={"path": str(root), "id": "worker.ts#Worker.size"}).status_code == 404


def test_constructor_flow_follows_field_initializers_and_super(client, flow_repo):
    # 646
    root, _ = flow_repo
    for name in ("field", "base", "ctor", "fixed"):
        (root / f"{name}_dep.ts").write_text(f"export function {name}Dep() {{ return 1; }}\n", encoding="utf-8")
    (root / "base.ts").write_text('import { baseDep } from "./base_dep";\nexport class Base {\n  constructor() {\n    baseDep();\n  }\n}\n', encoding="utf-8")
    (root / "w.ts").write_text(
        'import { Base } from "./base";\nimport { fieldDep } from "./field_dep";\nimport { ctorDep } from "./ctor_dep";\nimport { fixedDep } from "./fixed_dep";\n'
        "export class W extends Base {\n"  # 5
        "  store = fieldDep();\n"  # 6
        "  static shared = fixedDep();\n"  # 7
        "  constructor() {\n"  # 8
        "    super();\n"  # 9
        "    ctorDep();\n"  # 10
        "  }\n}\n"
        "export class V extends Base {\n"  # 13
        "  store = fieldDep();\n"  # 14
        "}\n",
        encoding="utf-8",
    )
    (root / "f.ts").write_text('import { V, W } from "./w";\nexport function makeW() {\n  return new W();\n}\nexport function makeV() {\n  return new V();\n}\n', encoding="utf-8")
    flows = _flows(client, flow_repo)
    # Base's constructor is reached from both, so it is no entry of its own. A static field runs once, not per `new`.
    assert set(flows) == {"f.ts#makeW", "f.ts#makeV"}
    assert flows["f.ts#makeW"]["files"] == [["f.ts", 0], ["w.ts", 1], ["field_dep.ts", 2], ["base.ts", 2], ["ctor_dep.ts", 2], ["base_dep.ts", 3]]
    assert _rows(client, flow_repo, "f.ts#makeW") == [
        ("f.ts#makeW", 0, "open", []),
        ("w.ts#W.constructor", 1, "open", [3]),
        ("field_dep.ts#fieldDep", 2, "open", [6]),
        ("base.ts#Base.constructor", 2, "open", [9]),
        ("base_dep.ts#baseDep", 3, "open", [4]),
        ("ctor_dep.ts#ctorDep", 2, "open", [10]),
    ]
    # 749: the constructor is read from its first field initializer (6), but it is declared at 8.
    ctor = client.get("/api/symbols/flow", params={"path": str(root), "id": "f.ts#makeW"}).json()["rows"][1]
    assert (ctor["line"], ctor["declLine"]) == (6, 8)
    # No constructor of its own: the class is read for its field initializers, then the base constructor runs.
    assert _rows(client, flow_repo, "f.ts#makeV") == [
        ("f.ts#makeV", 0, "open", []),
        ("w.ts#V", 1, "open", [6]),
        ("base.ts#Base.constructor", 2, "open", [13]),
        ("base_dep.ts#baseDep", 3, "open", [4]),
        ("field_dep.ts#fieldDep", 2, "open", [14]),
    ]


def test_mixin_super_init_reaches_the_next_class_in_the_mro(client, tmp_path: Path):
    # 677: P(Mixin, Task) runs Mixin.__init__, whose super().__init__() runs Task.__init__.
    (tmp_path / ".git").mkdir()
    (tmp_path / "dep.py").write_text("def mixin_dep():\n    pass\n\ndef task_dep():\n    pass\n", encoding="utf-8")
    (tmp_path / "p.py").write_text(
        "from dep import mixin_dep, task_dep\n\n"
        "class Mixin:\n    def __init__(self, *args):\n        mixin_dep()\n        super().__init__(*args)\n\n"  # 3
        "class Task:\n    def __init__(self):\n        task_dep()\n\n"  # 8
        "class P(Mixin, Task):\n    pass\n\n"  # 12
        "def make():\n    return P()\n",  # 15
        encoding="utf-8",
    )
    flows = {f["id"]: f["files"] for f in client.get("/api/symbols/flows", params={"path": str(tmp_path)}).json()["flows"]}
    assert flows == {"p.py#make": [["p.py", 0], ["dep.py", 2]]}
    assert _rows(client, (tmp_path, "tree-sitter"), "p.py#make") == [
        ("p.py#make", 0, "open", []),
        ("p.py#P", 1, "open", [16]),
        ("p.py#Mixin.__init__", 2, "open", [12]),
        ("dep.py#mixin_dep", 3, "open", [5]),
        ("p.py#Task.__init__", 3, "open", [6]),
        ("dep.py#task_dep", 4, "open", [10]),
    ]


def test_constructor_flow_follows_an_inherited_python_init(client, tmp_path: Path):
    # 646
    (tmp_path / ".git").mkdir()
    (tmp_path / "dep.py").write_text("def base_dep():\n    pass\n\ndef mixin_dep():\n    pass\n\ndef make_filter():\n    pass\n", encoding="utf-8")
    (tmp_path / "base.py").write_text("from dep import base_dep\n\nclass Base:\n    def __init__(self):\n        base_dep()\n", encoding="utf-8")
    (tmp_path / "mixed.py").write_text(
        "from base import Base\nfrom dep import make_filter, mixin_dep\n\n"
        "class Plugin(Base):\n    pass\n\n"  # 4
        "class Mixin(Base):\n    tags = make_filter()\n\n    def __init__(self):\n        mixin_dep()\n\n"  # 7: a class-body call runs once, when the class is defined
        "class Both(Plugin, Mixin):\n    pass\n",  # 13
        encoding="utf-8",
    )
    (tmp_path / "sub.py").write_text(
        "from base import Base\n\nclass Plain(Base):\n    pass\n\nclass Deep(Plain):\n    pass\n\nclass Own(Base):\n    def __init__(self):\n        super().__init__()\n",
        encoding="utf-8",
    )
    (tmp_path / "mk.py").write_text(
        "from sub import Deep, Own, Plain\nfrom mixed import Both\n\ndef plain():\n    return Plain()\n\ndef deep():\n    return Deep()\n\ndef own():\n    return Own()\n\ndef both():\n    return Both()\n",
        encoding="utf-8",
    )
    flows = {f["id"]: f["files"] for f in client.get("/api/symbols/flows", params={"path": str(tmp_path)}).json()["flows"]}
    # Base.__init__ is reached from each one, so it is no entry of its own. Deep runs the
    # __init__ it inherits through Plain: the first one in its method resolution order. A class
    # with no __init__ runs the inherited one at once (no hop); Own's own __init__ calls it (a hop).
    assert flows == {
        "mk.py#plain": [["mk.py", 0], ["sub.py", 1], ["base.py", 1], ["dep.py", 2]],
        "mk.py#deep": [["mk.py", 0], ["sub.py", 1], ["base.py", 1], ["dep.py", 2]],
        "mk.py#own": [["mk.py", 0], ["sub.py", 1], ["base.py", 2], ["dep.py", 3]],
        "mk.py#both": [["mk.py", 0], ["mixed.py", 1], ["dep.py", 2]],
    }
    assert _rows(client, (tmp_path, "tree-sitter"), "mk.py#plain") == [
        ("mk.py#plain", 0, "open", []),
        ("sub.py#Plain", 1, "open", [5]),
        ("base.py#Base.__init__", 2, "open", [3]),
        ("dep.py#base_dep", 3, "open", [5]),
    ]
    # Both(Plugin, Mixin): Python's order is Both, Plugin, Mixin, Base, so Mixin.__init__ runs, not
    # Base's. Mixin's `tags = make_filter()` is no call of its __init__.
    assert _rows(client, (tmp_path, "tree-sitter"), "mk.py#both") == [
        ("mk.py#both", 0, "open", []),
        ("mixed.py#Both", 1, "open", [14]),
        ("mixed.py#Mixin.__init__", 2, "open", [13]),
        ("dep.py#mixin_dep", 3, "open", [11]),
    ]


def test_a_chain_of_classes_without_constructors_costs_no_hops(client, flow_repo):
    # 750: new E() runs A's constructor at once, however many classes lie between.
    root, _ = flow_repo
    (root / "dep.ts").write_text("export function dep() {}\n", encoding="utf-8")
    (root / "a.ts").write_text('import { dep } from "./dep";\nexport class A {\n  constructor() {\n    dep();\n  }\n}\n', encoding="utf-8")
    (root / "chain.ts").write_text(
        'import { A } from "./a";\nexport class B extends A {}\nexport class C extends B {}\nexport class D extends C {}\nexport class E extends D {}\n',
        encoding="utf-8",
    )
    (root / "make.ts").write_text('import { E } from "./chain";\nexport function make() {\n  return new E();\n}\n', encoding="utf-8")
    flows = _flows(client, flow_repo)
    # A's constructor is reached, so it is no entry of its own, and its call to dep() is inside the flow.
    assert list(flows) == ["make.ts#make"]
    assert flows["make.ts#make"]["files"] == [["make.ts", 0], ["chain.ts", 1], ["a.ts", 1], ["dep.ts", 2]]
    assert flows["make.ts#make"]["cut"] == 0
    assert [(i, d) for i, d, _, _ in _rows(client, flow_repo, "make.ts#make")] == [
        ("make.ts#make", 0), ("chain.ts#E", 1), ("chain.ts#D", 2), ("chain.ts#C", 3), ("chain.ts#B", 4), ("a.ts#A.constructor", 5), ("dep.ts#dep", 6),
    ]


def test_a_static_method_named_constructor_is_not_the_constructor(client, flow_repo):
    # 647
    root, _ = flow_repo
    (root / "wrong.ts").write_text("export function wrong() {}\n", encoding="utf-8")
    (root / "worker.ts").write_text('import { wrong } from "./wrong";\nexport class Worker {\n  static constructor() {\n    wrong();\n  }\n}\n', encoding="utf-8")
    (root / "make.ts").write_text('import { Worker } from "./worker";\nexport function make() {\n  return new Worker();\n}\n', encoding="utf-8")
    # `new Worker()` never runs the static method, so wrong.ts is not in its flow.
    assert _flows(client, flow_repo)["make.ts#make"]["files"] == [["make.ts", 0], ["worker.ts", 1]]
    assert _rows(client, flow_repo, "make.ts#make") == [("make.ts#make", 0, "open", []), ("worker.ts#Worker", 1, "open", [3])]


def test_flow_reader_shows_direct_self_recursion(client, flow_repo):
    # 650
    root, _ = flow_repo
    (root / "a.ts").write_text(
        "export function walk(n: number): number {\n"  # 1
        "  helper();\n"  # 2
        "  return n ? walk(n - 1) : 0;\n"  # 3
        "}\n"
        "export function viaCallback(xs: number[]) {\n"  # 5
        "  const each = (x: number) => {\n"  # 6
        "    viaCallback([x]);\n"  # 7
        "  };\n"
        "  each(1);\n"  # 9
        "  helper();\n"  # 10
        "}\n"
        "function helper() {}\n"
        "export class Tree {\n"  # 13
        "  visit(depth: number) {\n"  # 14
        "    helper();\n"  # 15
        "    if (depth) this.visit(depth - 1);\n"  # 16
        "  }\n}\n"
        "export function outer(n: number) {\n"  # 19
        "  const visit = (x: number): number => (x ? visit(x - 1) : 0);\n"  # 20
        "  return visit(n);\n"  # 21
        "}\n",
        encoding="utf-8",
    )
    assert _rows(client, flow_repo, "a.ts#walk") == [("a.ts#walk", 0, "open", []), ("a.ts#helper", 1, "open", [2]), ("a.ts#walk", 1, "recursion", [3])]
    # The callback's call back into its holder is recursion; the holder's call to its own callback is not.
    assert _rows(client, flow_repo, "a.ts#viaCallback") == [("a.ts#viaCallback", 0, "open", []), ("a.ts#viaCallback", 1, "recursion", [7]), ("a.ts#helper", 1, "open", [10])]
    assert _rows(client, flow_repo, "a.ts#Tree.visit") == [("a.ts#Tree.visit", 0, "open", []), ("a.ts#helper", 1, "open", [15]), ("a.ts#Tree.visit", 1, "recursion", [16])]
    # 751: a nested helper that calls itself is recursion too, shown under its holder.
    assert _rows(client, flow_repo, "a.ts#outer") == [("a.ts#outer", 0, "open", []), ("a.ts#outer.visit", 1, "recursion", [20])]
    # The grid's counts do not change: walk and helper.
    assert client.get("/api/symbols/flow", params={"path": str(root), "id": "a.ts#walk"}).json()["flow"]["functions"] == 2


def test_flow_reader_shows_python_self_recursion(client, tmp_path: Path):
    # 650
    (tmp_path / "a.py").write_text(
        "def walk(n):\n    return walk(n - 1) if n else 0\n\nclass Tree:\n    def visit(self, depth):\n        if depth:\n            self.visit(depth - 1)\n"
        "\nclass Worker:\n    def kill(self):\n        self.proc.kill()\n"  # 9: another object's kill, matched by its name alone
        "\ndef form():\n    class F:\n        choices = locale()\n\n    return F\n\ndef locale():\n    return []\n",  # 13: a local class body runs with its function
        encoding="utf-8",
    )
    assert _rows(client, (tmp_path, "tree-sitter"), "a.py#walk") == [("a.py#walk", 0, "open", []), ("a.py#walk", 1, "recursion", [2])]
    assert _rows(client, (tmp_path, "tree-sitter"), "a.py#Tree.visit") == [("a.py#Tree.visit", 0, "open", []), ("a.py#Tree.visit", 1, "recursion", [7])]
    assert _rows(client, (tmp_path, "tree-sitter"), "a.py#Worker.kill") == [("a.py#Worker.kill", 0, "open", [])]
    assert _rows(client, (tmp_path, "tree-sitter"), "a.py#form") == [("a.py#form", 0, "open", []), ("a.py#locale", 1, "open", [15])]


def test_a_decorator_call_is_inside_its_class_span(client, flow_repo):
    # 649
    root, _ = flow_repo
    (root / "k.ts").write_text("function tag() { return (_c: unknown) => {}; }\n@tag()\nexport class K {}\n", encoding="utf-8")
    (root / "make.ts").write_text('import { K } from "./k";\nexport function make() {\n  return new K();\n}\n', encoding="utf-8")
    # `_rows` checks that line 2, the decorator's call, is inside K's span.
    assert _rows(client, flow_repo, "make.ts#make") == [("make.ts#make", 0, "open", []), ("k.ts#K", 1, "open", [3]), ("k.ts#tag", 2, "open", [2])]
    rows = client.get("/api/symbols/flow", params={"path": str(root), "id": "make.ts#make"}).json()["rows"]
    assert (rows[1]["line"], rows[1]["endLine"]) == (2, 3)


def test_file_symbols_flag_exports_and_count_incoming_references(client, tmp_path: Path):
    # Issues #879 and #880: the outline's export marks and reference counts.
    (tmp_path / "catalog.ts").write_text(
        "function parseItem(raw: string) { return raw.trim(); }\n"
        "export function decideItem(raw: string) { return parseItem(raw) !== \"\"; }\n"
        "function formatItem(raw: string) { return raw.toUpperCase(); }\n"
        "export { formatItem as format };\n"
        "export function chooseItem() { return 1; }\n"
        "export function unusedItem() { return 2; }\n"
        "export default function main() { return chooseItem(); }\n",
        encoding="utf-8",
    )
    (tmp_path / "use.ts").write_text(
        'import { chooseItem } from "./catalog";\n'
        "export function twice() { chooseItem(); chooseItem(); }\n"
        "export function asValue() { return chooseItem; }\n",
        encoding="utf-8",
    )
    (tmp_path / "other.ts").write_text("export function chooseItem() { return 3; }\n", encoding="utf-8")
    body = client.get("/api/symbols/file", params={"path": str(tmp_path), "file": "./catalog.ts"}).json()
    hits = {h["name"]: h for h in body["hits"]}
    assert [h["name"] for h in body["hits"]] == ["parseItem", "decideItem", "formatItem", "chooseItem", "unusedItem", "main"]
    assert {n: hits[n].get("exported", False) for n in hits} == {
        "parseItem": False, "decideItem": True, "formatItem": True, "chooseItem": True, "unusedItem": True, "main": True,
    }
    # chooseItem: twice (2 sites), asValue (1 site), main (1 site); other.ts's own chooseItem is not it.
    assert (hits["chooseItem"]["inCount"], hits["chooseItem"]["sites"]) == (3, 4)
    assert (hits["unusedItem"]["inCount"], hits["unusedItem"]["sites"]) == (0, 0)
    assert hits["parseItem"]["inCount"] == 1

