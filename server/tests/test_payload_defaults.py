"""The compact tree encoding (page_tree.compact_tree) and its client counterpart."""

import gzip
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Metrics, Node, Witness
from app.services import cache, page_tree, scan_jobs
from tree_helpers import serialize_tree

NORMALIZE_TS = Path(__file__).resolve().parents[2] / "client/src/utils/normalizeTree.ts"


def _client_block(name: str) -> dict:
    source = NORMALIZE_TS.read_text()
    block = re.search(rf"export const {name} = \{{(.*?)\}} as const", source, re.S)
    assert block, f"{name} not found in normalizeTree.ts"
    return {key: json.loads(value) for key, value in re.findall(r"^\s*(\w+):\s*([^,\n]+),", block.group(1), re.M)}


def test_client_default_metrics_match_server_model() -> None:
    client = _client_block("DEFAULT_METRICS")
    server = {name: field.default for name, field in Metrics.model_fields.items()}
    assert list(client) == list(server)
    for name, default in server.items():
        assert client[name] == default and (client[name] is None) == (default is None), name
    assert page_tree.METRIC_DEFAULTS == server


def test_client_default_node_matches_server_model() -> None:
    client = _client_block("DEFAULT_NODE")
    server = dict(page_tree.NODE_DEFAULTS)
    assert server.pop("children") == []
    assert client == server
    # Every other Node field is required, so the server always sends it.
    required = {name for name, field in Node.model_fields.items() if field.is_required()}
    assert required | set(page_tree.NODE_DEFAULTS) == set(Node.model_fields)


def _node(name: str, type_: str, path: str, children=(), **fields) -> Node:
    metrics = fields.pop("metrics", Metrics())
    return Node(name=name, type=type_, path=path, metrics=metrics, children=list(children), **fields)


def _sample_tree() -> Node:
    witness = Witness(path="/r/src/a.ts::run", name="run", start_line=2, end_line=9)
    fn_body = _node("(body)", "function_body", "/r/src/a.ts::run::(body)")
    fn = _node(
        "run", "function", "/r/src/a.ts::run", [fn_body], kind="function", start_line=2, end_line=9,
        metrics=Metrics(complexity=0, function_count=1, na_reason="Not TSX"),
    )
    odd = _node("weird", "function", "/elsewhere/weird", kind="class")
    file = _node(
        "a.ts", "file", "/r/src/a.ts", [fn, odd],
        metrics=Metrics(loc=10, complexity=2.5, complexity_witness=witness, todo_count=0, na_reasons={"x": "y"}),
    )
    windows = _node("b.py", "file", "/r/src\\b.py", metrics=Metrics(analysis_status="timeout", last_modified=12.5))
    src = _node("src", "folder", "/r/src", [file, windows])
    return _node("root", "folder", "/r", [src])


def test_compact_tree_drops_defaults_and_derivable_paths_only() -> None:
    tree = _sample_tree()
    full = json.loads(serialize_tree(tree))
    raw = page_tree.compact_tree(json.loads(serialize_tree(tree)))

    src_raw = raw["children"][0]
    file_raw = src_raw["children"][0]
    fn_raw = file_raw["children"][0]
    assert raw["path"] == "/r"
    assert "path" not in src_raw and "path" not in file_raw and "path" not in fn_raw
    assert "path" not in fn_raw["children"][0]
    # Paths that don't follow the parent + separator + name rule are kept.
    assert file_raw["children"][1]["path"] == "/elsewhere/weird"
    assert src_raw["children"][1]["path"] == "/r/src\\b.py"
    # A measured 0 is not N/A, so it is sent; N/A (the default) is not.
    assert fn_raw["metrics"] == {"complexity": 0, "function_count": 1, "na_reason": "Not TSX"}
    assert file_raw["metrics"]["todo_count"] == 0
    assert "children" not in fn_raw["children"][0] and "kind" not in src_raw
    assert raw["metrics"] == {}

    assert page_tree.expand_tree(raw) == full
    assert Node.model_validate(raw) == tree


def test_overlaid_result_is_compact_and_round_trips(tmp_path: Path) -> None:
    child = _node("a.py", "file", str(tmp_path / "a.py"), metrics=Metrics(loc=3))
    job = scan_jobs.ScanJob(root_path=tmp_path, phase="complete")
    job.packed = cache.pack(serialize_tree(_node("root", "folder", str(tmp_path), [child])))

    raw = json.loads(job.result_json_overlaid())
    assert raw["children"][0]["name"] == "a.py" and "path" not in raw["children"][0]
    # The overlays' own fields survive: N/A activity and findings with reasons.
    assert raw["activity"]["status"] == "na" and raw["findings"]["status"] == "na"
    expanded = Node.model_validate(page_tree.expand_tree(raw))
    assert expanded.children[0].path == str(tmp_path / "a.py")
    assert expanded.children[0].metrics.loc == 3
    # The cached full tree is untouched.
    assert json.loads(job.result_json())["children"][0]["path"] == str(tmp_path / "a.py")


@pytest.mark.parametrize("read_bytes", [1, 97, 1 << 20])
def test_a_page_holds_the_scan_scopes_wherever_the_read_is_cut(monkeypatch, tmp_path: Path, read_bytes: int) -> None:
    """Names that hold the marks ``build`` cuts and joins the JSON at stay names."""
    monkeypatch.setattr(page_tree, "_READ_BYTES", read_bytes)
    root = str(tmp_path)
    inner = _node('{"scopes of":0}', "function", f"{root}/é/a.ts::x::y", metrics=Metrics(complexity=0))
    marked = _node('{"name":"b","type":"file","path":"', "function", f"{root}/é/a.ts::x", [inner], kind="function")
    first = _node("a.ts", "file", f"{root}/é/a.ts", [marked, _node("日本 🎉", "function", "/elsewhere", kind="class")])
    empty = _node('b"type":"folder".py', "file", f"{root}/é/b.py")
    last = _node("c.py", "file", f"{root}/c.py", [_node("run", "function", f"{root}/c.py::run", start_line=3)])
    tree = _node("root", "folder", root, [_node("é", "folder", f"{root}/é", [first, empty]), last, _node("none", "folder", f"{root}/none")])
    job = scan_jobs.ScanJob(root_path=tmp_path, phase="complete", packed=cache.pack(serialize_tree(tree)))

    page = json.loads(job.result_json_overlaid())

    def scanned(node: dict) -> dict:
        # On files and folders the overlays say why their own metrics are N/A; all else is the scan's.
        metrics = {k: v for k, v in node["metrics"].items() if k != "na_reasons"}
        return {**node, "metrics": metrics, **({"children": [scanned(c) for c in node["children"]]} if "children" in node else {})}

    scan = page_tree.compact_tree(json.loads(serialize_tree(tree)))
    assert scanned({k: page[k] for k in scan}) == scan
    assert "na_reasons" not in page["children"][0]["children"][0]["children"][0]["metrics"], "no scope gets an overlay"
    assert len(page_tree._without_scopes(job.packed)[1]) == 2, "both files' scopes stay text while the values are laid over: that keeps the peak low"
    assert job.file_paths() == {first.path, empty.path, last.path}


def test_result_routes_gzip_when_accepted(monkeypatch, tmp_path: Path) -> None:
    job = scan_jobs.ScanJob(root_path=tmp_path, phase="complete")
    job.packed = cache.pack(serialize_tree(_node("root", "folder", str(tmp_path), [_node("a.py", "file", str(tmp_path / "a.py"), metrics=Metrics(loc=1))])))
    monkeypatch.setattr(scan_jobs.manager, "get", lambda job_id: job if job_id == job.id else None)

    client = TestClient(app)
    zipped = client.get(f"/api/scans/{job.id}/result")
    plain = client.get(f"/api/scans/{job.id}/result", headers={"Accept-Encoding": "identity"})

    assert zipped.headers["content-encoding"] == "gzip"
    assert "content-encoding" not in plain.headers
    # httpx decompresses transparently, so both bodies are the same JSON.
    assert zipped.content == plain.content == job.result_json_overlaid()
    assert gzip.decompress(job.result_gzip_overlaid()) == job.result_json_overlaid()
    # Compressed once per overlay.
    assert job.result_gzip_overlaid() is job.result_gzip_overlaid()


def test_a_big_tree_is_built_in_one_child_process(monkeypatch, tmp_path: Path) -> None:
    job = scan_jobs.ScanJob(root_path=tmp_path, phase="complete")
    job.packed = cache.pack(serialize_tree(_node("root", "folder", str(tmp_path), [_node("a.py", "file", str(tmp_path / "a.py"), metrics=Metrics(loc=1))])))
    expected = json.loads(job.result_json_overlaid())
    job._pages.clear()
    job._file_paths = None
    assert job.file_paths() == {str(tmp_path / "a.py")}, "asked before any page: builds one"
    job._pages.clear()

    def not_here(_inputs):
        raise AssertionError("built in the server")

    children = []
    in_child = scan_jobs._build_in_child
    monkeypatch.setattr(page_tree, "build", not_here)
    monkeypatch.setattr(scan_jobs, "CHILD_PAGE_BYTES", 0)
    monkeypatch.setattr(scan_jobs, "_build_in_child", lambda inputs: children.append(1) or in_child(inputs))
    with ThreadPoolExecutor(2) as pool:
        pages = list(pool.map(lambda _: job.result_gzip_overlaid(), range(2)))

    assert json.loads(gzip.decompress(pages[0])) == expected and pages[0] is pages[1]
    assert job.result_gzip_overlaid() is pages[0], "a kept page is served again"
    assert len(children) == 1
    assert job.file_paths() == {str(tmp_path / "a.py")}
