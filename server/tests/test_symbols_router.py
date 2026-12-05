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


def _rows(client, flow_repo, entry):
    root, _ = flow_repo
    return client.get("/api/symbols/flow", params={"path": str(root), "id": entry}).json()["rows"]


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
