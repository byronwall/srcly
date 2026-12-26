"""
The tree the browser gets: a scan's JSON with Git activity, findings and data-flow metrics laid
over it, compact (``compact_tree``) and gzipped.

As Python objects a whole tree takes about 14 times the size of its JSON, so ``build`` holds the
scopes of one file at a time. What it still needs would stay in the server after a big page, so
``ScanJob`` runs ``build_in_child`` in a process that exits. This module imports only what that
child needs.
"""

from __future__ import annotations

import gc
import gzip
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from app.models import Metrics, Node
from app.services import activity, findings
from app.services.dataflow import facts as dataflow_facts
from app.services.dataflow import signals as dataflow_signals
from app.services.dataflow import state as dataflow_state
from app.services.findings.overlay import tree_files
from app.services.findings.projection import Projection


def _field_defaults(model: type[BaseModel]) -> dict[str, Any]:
    defaults = {}
    for name, info in model.model_fields.items():
        if info.default_factory is not None:
            defaults[name] = info.default_factory()
        elif info.default is not PydanticUndefined:
            defaults[name] = info.default
    return defaults


# What the compact encoding leaves out, straight from the models. The client
# fills the same values back in (client/src/utils/normalizeTree.ts;
# tests/test_payload_defaults.py fails when the two drift apart).
NODE_DEFAULTS: dict[str, Any] = _field_defaults(Node)
METRIC_DEFAULTS: dict[str, Any] = _field_defaults(Metrics)


def child_path_separator(parent_type: str) -> str:
    """How a child's ``path`` extends its parent's: ``/`` in folders, ``::`` in code."""
    return "/" if parent_type == "folder" else "::"


def _is_default(value: Any, default: Any) -> bool:
    # ``type`` guards against 0 == False and 1 == True; 0 and 0.0 are both
    # fine (JSON numbers don't keep the difference).
    return value is default or value == default and (type(value) is type(default) or {type(value), type(default)} == {int, float})


def compact_tree(tree: dict[str, Any]) -> dict[str, Any]:
    """
    Shrink a ``Node`` JSON tree for the browser, in place, and return it.

    - Node and metric fields at their model default are left out. Most nodes
      are scopes whose metrics are nearly all N/A (``None``) or 0.
    - A child's ``path`` is left out when it is the parent's path, the
      separator from ``child_path_separator``, and the child's name. Paths
      are absolute, so this is half of what remains. Any other path is kept.

    Only the tree served to the browser is compact: the analysis cache,
    compare and the CLI reports keep the full shape. The client puts
    everything back in ``normalizeTree`` (client/src/utils/normalizeTree.ts),
    and ``expand_tree`` is the server-side inverse.
    """
    stack: list[tuple[dict[str, Any], Optional[str]]] = [(tree, None)]
    while stack:
        node, expected_path = stack.pop()
        path = node.get("path")
        children = node.get("children") or ()
        if children:
            prefix = f"{path}{child_path_separator(node.get('type', ''))}"
            for child in children:
                stack.append((child, prefix + child.get("name", "")))
        if expected_path is not None and path == expected_path:
            del node["path"]
        metrics = node.get("metrics")
        if isinstance(metrics, dict):
            for key in [k for k, v in metrics.items() if k in METRIC_DEFAULTS and _is_default(v, METRIC_DEFAULTS[k])]:
                del metrics[key]
        for key in [k for k, v in node.items() if k in NODE_DEFAULTS and _is_default(v, NODE_DEFAULTS[k])]:
            del node[key]
    return tree


def expand_tree(tree: dict[str, Any]) -> dict[str, Any]:
    """The inverse of ``compact_tree``, in place: every default and path filled back in."""
    stack = [tree]
    while stack:
        node = stack.pop()
        for key, default in NODE_DEFAULTS.items():
            if key not in node:
                node[key] = [] if key == "children" else default
        node["metrics"] = {**METRIC_DEFAULTS, **(node.get("metrics") or {})}
        prefix = f"{node['path']}{child_path_separator(node['type'])}"
        for child in node["children"]:
            child.setdefault("path", prefix + child["name"])
            stack.append(child)
    return tree


@dataclass
class PageInputs:
    """Everything the page shows, read at one moment. It is pickled to the child."""

    root: Path
    packed: bytes
    """The scan's JSON, gzipped (``cache.pack``)."""
    activity: activity.ActivityResult
    checks: findings.FindingsResult
    facts: dataflow_facts.FactsReport
    signals: dataflow_signals.Signals
    state: dataflow_state.StateReport
    facts_running: bool
    check: Optional[dict[str, Any]]
    """The data-flow check's snapshot."""


# Two marks in JSON text. A quote inside a string is escaped, so neither is ever part of a name.
_FILE_OR_FOLDER = re.compile(rb'"type":"(file|folder)"')
_SCOPES = re.compile(r'\{"scopes of":(\d+)\}')
_READ_BYTES = 1 << 20
_encode = json.JSONEncoder(separators=(",", ":")).encode


def _pieces(packed: bytes) -> Iterator[bytes]:
    """The scan's JSON cut where each file's or folder's node starts. Only a file's piece holds its whole node."""
    held = b""
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as text:
        while read := text.read(_READ_BYTES):
            held += read
            at = 0
            for mark in _FILE_OR_FOLDER.finditer(held):
                start = held.rfind(b'{"name":', 0, mark.start())
                if start > at:
                    yield held[at:start]
                    at = start
            held = held[at:]
    yield held


def _without_scopes(packed: bytes) -> tuple[dict[str, Any], list[bytes]]:
    """
    The scan's tree of folders and files, and each file's scopes as compact JSON. ``{"scopes of": n}`` is the only
    child of the file that item ``n`` belongs to. The overlays set values on folders and files only, never on a scope.
    """
    decode = json.JSONDecoder().raw_decode
    tree: list[str] = []
    scopes: list[bytes] = []
    for piece in _pieces(packed):
        text = piece.decode()
        if _FILE_OR_FOLDER.search(piece)[1] == b"file":
            node, end = decode(text)
            if node["children"]:
                compact_tree({"type": "file", "path": node["path"], "children": node["children"]})
                scopes.append(_encode(node["children"])[1:-1].encode())
                node["children"] = [{"scopes of": len(scopes) - 1}]
            text = _encode(node) + text[end:]
        tree.append(text)
    return json.loads("".join(tree)), scopes


def build(inputs: PageInputs) -> tuple[bytes, frozenset[str]]:
    """The page's tree as gzipped JSON, and the paths of the files in it."""
    checks, facts, state = inputs.checks, inputs.facts, inputs.state
    tree, scopes = _without_scopes(inputs.packed)
    files = tree_files(tree)
    activity.apply_to_tree(tree, inputs.activity, activity.scan_path_mapper(inputs.root, inputs.activity))
    findings.apply_to_tree(tree, checks, Projection(Path(checks.root), checks, facts, files, inputs.facts_running))
    dataflow_facts.apply_to_tree(tree, facts, running=inputs.facts_running)
    dataflow_signals.apply_to_tree(tree, inputs.signals)
    dataflow_state.apply_to_tree(tree, state, running=inputs.facts_running)
    if not tree["metrics"]["file_count"]:
        from app.services import analysis  # not at the top: the page's child process keeps its imports small

        # Set on the page, not the saved scan, so an edit to .gitignore never leaves an old reason.
        ignored = analysis.ignored_root(inputs.root)
        tree["ignored"] = ignored and ignored.model_dump()
    # The code viewer sends these back, so its marks come from the runs behind these counts.
    tree["facts_snapshot"] = facts.key()
    tree["state_snapshot"] = state.key()
    tree["dataflow_check"] = inputs.check
    page = io.BytesIO()
    with gzip.GzipFile(fileobj=page, mode="wb", compresslevel=6) as out:
        # Every second part is the number of the file's scopes that go there.
        for i, part in enumerate(_SCOPES.split(_encode(compact_tree(tree)))):
            out.write(scopes[int(part)] if i % 2 else part.encode())
    return page.getvalue(), files


def build_in_child(inputs: PageInputs) -> tuple[bytes, frozenset[str]]:
    """``build`` in a process that exits after it: the collector finds nothing to free, and takes up to a fifth of the time."""
    gc.disable()
    return build(inputs)
