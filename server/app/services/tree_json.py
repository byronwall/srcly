"""
The scan tree as JSON text, byte for byte what ``Node.model_dump_json(by_alias=True)`` writes.

A scan has about 50 scope nodes per file, and nearly every metric of a scope is N/A. Making a
pydantic ``Node`` and ``Metrics`` for each, then serializing the tree, was a third of a scan and
ran in the main process alone. Here a worker writes its file's subtree as text, and the main
process only rolls the files up into folders (``folder_metrics``) and joins the pieces.

The field order, names and defaults come from the models in ``app.models``, so a new field
shows up here without an edit. A field that is assigned a value needs a writer for its type.
This module does not import the models: pydantic is half of a worker's start-up. The scan's
main process reads them (``tree_layout.from_models``) and hands every worker the ``Layout``
for ``configure``.
"""

from collections import Counter
from json.encoder import encode_basestring as quote
from operator import attrgetter
from typing import Any, NamedTuple

from app.services.analysis_types import (
    COMPONENT_METRICS,
    LANGUAGE_LABELS,
    MEAN_OVER_FUNCTIONS,
    MEASURED_FILE_METRICS,
    MEASURED_SCOPE_METRICS,
    OVERLAY_METRICS,
    FunctionMetrics,
    iter_scopes,
    scope_kind,
)

# Computed from the executable scopes, not taken from the analyzer, so every language counts functions the same way.
_FROM_SCOPES = frozenset({"complexity", "cognitive_complexity", "complexity_avg", "function_count", "average_function_length", "parameter_count"})

# How folders roll up each N/A-able metric. N/A children are skipped, so a folder of Markdown and
# Python files gets the Python files' complexity, and a folder is N/A only when no child measured the metric.
_MAX_ROLLUP = frozenset({"complexity", "cognitive_complexity", "max_nesting_depth"}) | COMPONENT_METRICS
# Max metrics that name the scope behind them in ``Metrics.witnesses``.
_WITNESSED = COMPONENT_METRICS | {"cognitive_complexity"}
_MEAN_ROLLUP = frozenset({"complexity_avg", "average_function_length"})  # weighted by function_count


class Layout(NamedTuple):
    """The models' fields as plain data. A field is (name, JSON key with its colon, default as JSON text or None, type)."""

    metrics: tuple[tuple[str, str, str | None, str], ...]  # the type is "int", "float", "str" or "other"
    node: tuple[tuple[str, str, str | None, str], ...]
    optional_metrics: tuple[str, ...]  # ``models.OPTIONAL_METRIC_FIELDS``


def _pydantic_json(value: Any) -> str:
    from pydantic_core import to_json

    return to_json(value, inf_nan_mode="null").decode()


def write_float(value: Any) -> str:
    """A ``float`` field: an int is written as a float, with the shortest digits that read back the same."""
    if value is None:
        return "null"
    text = repr(float(value))
    # pydantic writes 1e-7 and 1e22 where repr writes 1e-07 and 1e+22, and null for inf and nan.
    return _pydantic_json(float(value)) if "e" in text or "n" in text else text


def write_int(value: Any) -> str:
    if value is None:
        return "null"
    return "%d" % value if isinstance(value, int) else _pydantic_json(value)


def write_witness(value: tuple[str, str, int, int] | None) -> str:
    """A witness is kept as ``(path, name, start_line, end_line)``."""
    return "null" if value is None else _WITNESS % (quote(value[0]), quote(value[1]), value[2], value[3])


def _write_witnesses(value: dict[str, str] | None) -> str:
    """``witnesses`` holds witnesses that are already JSON text."""
    return "null" if value is None else "{%s}" % ",".join(f"{quote(name)}:{text}" for name, text in value.items())


_WITNESS = '{"path":%s,"name":%s,"start_line":%d,"end_line":%d}'
_WRITERS = {"int": write_int, "float": write_float, "str": quote}
_KIND = {kind: quote(kind) for kind in ("function", "class", "type", "object", "jsx", "imports", "block")}

# Scopes nested deeper than this have no node of their own; ``write_file`` says so on the file. Pydantic reads and
# writes a tree of at most 255 levels, and the readers walk it by recursion. The folders need the rest of the 255.
MAX_SCOPE_DEPTH = 200

# Set by ``configure``.
_METRIC_FIELDS: list[tuple[str, str, str, Any]] = []  # name, key, default, writer
_OPTIONAL_METRICS: tuple[str, ...] = ()
_NODE = _BODY = _FOLDER_OPEN = FOLDER_CLOSE = ""
_scope_writers: dict[str, "_ScopeWriter"] = {}


def configure(layout: Layout) -> None:
    """Build the templates for the models' fields. Call once in each process that writes nodes."""
    global _METRIC_FIELDS, _OPTIONAL_METRICS, _NODE, _BODY, _FOLDER_OPEN, FOLDER_CLOSE
    writers = {name: _WRITERS.get(kind) for name, _, _, kind in layout.metrics}
    writers["complexity_witness"] = lambda text: text or "null"  # already JSON text
    writers["witnesses"] = _write_witnesses
    _METRIC_FIELDS = [(name, key, default, writers[name]) for name, key, default, _ in layout.metrics]
    _OPTIONAL_METRICS = layout.optional_metrics
    _scope_writers.clear()

    # A node is ``_NODE % (name, type, kind, path, metrics, children, start_line, end_line)``, each as JSON text.
    assert [name for name, *_ in layout.node[:8]] == ["name", "type", "kind", "path", "metrics", "children", "start_line", "end_line"]
    assert layout.metrics[0][0] == "loc"  # ``_ScopeWriter.write`` puts it first
    _NODE = "{%s}" % ",".join(
        [key + ("[%s]" if name == "children" else "%s") for name, key, _, _ in layout.node[:8]] + [key + default for _, key, default, _ in layout.node[8:]]
    )
    assert _NODE.count("%") == 8  # the templates are made from it, so its fixed text must hold no "%"
    _FOLDER_OPEN, FOLDER_CLOSE = (_NODE % ("%s", '"folder"', "null", "%s", "%s", "\0", 0, 0)).split("\0")
    body_metrics = _metrics_template({"loc": "%d"}, {"na_reason": "Lines outside nested scopes; their metrics count toward the enclosing scope"})
    _BODY = _NODE % ('"(body)"', '"function_body"', "null", "%s", body_metrics, "", "%d", "%d")


def write_metrics(values: dict[str, Any]) -> str:
    """A ``Metrics`` object: ``values`` over the model's defaults."""
    return "{%s}" % ",".join(
        key + (writer(values[name]) if name in values else default) for name, key, default, writer in _METRIC_FIELDS
    )


def _metrics_template(slots: dict[str, str], constants: dict[str, Any]) -> str:
    """``write_metrics`` as a ``%`` template: ``slots`` maps a field to its conversion, ``constants`` are written now."""
    parts = []
    for name, key, default, writer in _METRIC_FIELDS:
        text = slots[name] if name in slots else (writer(constants[name]) if name in constants else default).replace("%", "%%")
        parts.append(key.replace("%", "%%") + text)
    return "{%s}" % ",".join(parts)


class _ScopeWriter:
    """Writes the scope nodes of one language. The measured metrics are slots in a template; the rest is fixed text."""

    def __init__(self, language: str) -> None:
        measured = MEASURED_SCOPE_METRICS[language]
        self.hidden = 0  # the scopes of the current file that have no node
        self.complexity = "complexity" in measured
        self.cognitive = "cognitive_complexity" in measured
        self.components = bool(COMPONENT_METRICS & measured)
        # In the model's order, as ``_scope_value`` reads them: the CCN, a component metric (N/A outside components), a count.
        self.fields = [(name, 0 if name == "complexity" else 1 if name in COMPONENT_METRICS else 2) for name, *_ in _METRIC_FIELDS if name in measured]
        slots = {"loc": "%d", **{name: "%s" if how < 2 else "%d" for name, how in self.fields}}
        reason = f"Not measured per scope in {LANGUAGE_LABELS[language]} files"
        metrics = _metrics_template(slots, {"na_reason": reason})
        self.node = _NODE % ("%s", '"function"', "%s", "%s", metrics, "%s", "%d", "%d")
        if self.components:
            reason += "; component metrics apply to React/Solid components only"
            metrics = _metrics_template(slots, {"na_reason": reason})
            self.node_no_component = _NODE % ("%s", '"function"', "%s", "%s", metrics, "%s", "%d", "%d")

        # Our own analyzers' scopes hold ints, so one ``%`` writes them all. Outside a component the component
        # metrics are N/A, written as fixed text. ("%d.0" is how pydantic writes an int in a float field.)
        plain = [name for name, how in self.fields if how != 1]
        slots = {"loc": "%d", **{name: "%d.0" if name == "complexity" else "%d" for name in plain}}
        metrics = _metrics_template(slots, {"na_reason": reason})
        self.plain = _NODE % ("%s", '"function"', "%s", "%s", metrics, "%s", "%d", "%d"), self._getter(plain)
        if self.components:
            every = [name for name, _ in self.fields]
            slots = {"loc": "%d", **{name: "%d.0" if name == "complexity" else "%d" for name in every}}
            metrics = _metrics_template(slots, {"na_reason": f"Not measured per scope in {LANGUAGE_LABELS[language]} files"})
            self.component = _NODE % ("%s", '"function"', "%s", "%s", metrics, "%s", "%d", "%d"), self._getter(every)

    @staticmethod
    def _getter(names: list[str]):
        """Reads a scope's LOC and the metrics ``names`` as one tuple."""
        if not names:
            return lambda func: (func.nloc,)
        return attrgetter("nloc", *("cyclomatic_complexity" if name == "complexity" else name for name in names))

    def write(self, funcs: list, parent_path: str, found: list, depth: int = 1) -> str:
        """The nodes of sibling scopes, joined. Appends ``(func, path, kind)`` to ``found`` for each scope, parents first."""
        out = []
        for func, path in zip(funcs, _sibling_paths(parent_path, funcs)):
            kind = scope_kind(func)
            found.append((func, path, kind))
            start, end = getattr(func, "start_line", 0), getattr(func, "end_line", 0)
            children = getattr(func, "children", None) or []
            if children and depth == MAX_SCOPE_DEPTH:
                # The scopes below have no node. They count in the file's metrics, and a witness names this scope's path.
                hidden = [(below, path, scope_kind(below)) for below in iter_scopes(children)]
                found.extend(hidden)
                self.hidden += len(hidden)
                children = []
            inner = self.write(children, path, found, depth + 1) if children else ""
            # A "(body)" fragment holds the lines no child scope covers, so treemap areas don't count nested
            # lines twice. Its branches already count toward the enclosing scope, so it has no metrics of its own.
            body_loc = _body_loc(start, end, children)
            if body_loc > 0:
                inner += "," + _BODY % (quote(path + "::(body)"), body_loc, start, end)
            if type(func) is FunctionMetrics:
                node, values = self.component if self.components and func.component_loc is not None else self.plain
                try:
                    out.append(node % (quote(func.name), _KIND[kind], quote(path), *values(func), inner, start, end))
                    continue
                except TypeError:
                    pass  # a value that is no int: write each by its type
            values = [func.nloc]
            for name, how in self.fields:
                if how == 2:
                    values.append(getattr(func, name, 0) or 0)
                elif how == 1:
                    values.append(write_int(getattr(func, name, None)))  # None unless the scope is a component
                else:
                    values.append(write_float(func.cyclomatic_complexity))
            node = self.node_no_component if self.components and getattr(func, "component_loc", None) is None else self.node
            out.append(node % (quote(func.name), _KIND[kind], quote(path), *values, inner, start, end))
        return ",".join(out)


def _sibling_paths(parent_path: str, funcs: list) -> list[str]:
    """
    One path per scope: a path names one node, so everything that looks a scope up by path finds that scope.
    Scopes that share their name with a sibling (``useEffect(ƒ)``, ``object``) each add their first line, as
    in ``f.tsx::App::useEffect(ƒ)@295``; two on one line add a count (``object@81``, ``object@81.2``).
    """
    counts = Counter(func.name for func in funcs)
    if len(counts) == len(funcs):
        return [f"{parent_path}::{func.name}" for func in funcs]
    taken = {name for name, n in counts.items() if n == 1}
    out = []
    for func in funcs:
        name = func.name
        if counts[name] > 1:
            name = at_line = f"{name}@{getattr(func, 'start_line', 0)}"
            n = 2
            while name in taken:
                name = f"{at_line}.{n}"
                n += 1
            taken.add(name)
        out.append(f"{parent_path}::{name}")
    return out


def _body_loc(parent_start: int, parent_end: int, children: list) -> int:
    """
    LOC in a scope that no child scope covers:
        body_loc = lines_in_parent_scope - union_of(lines_of_all_child_scopes)
    so visuals like the treemap don't count nested lines twice.
    """
    if parent_start <= 0 or parent_end < parent_start or not children:
        return 0
    covered = 0
    reached = parent_start - 1  # the last line counted so far
    spans = [(getattr(c, "start_line", 0), getattr(c, "end_line", 0)) for c in children]
    for start, end in sorted(span for span in spans if span[0] > 0 and span[1] > 0):
        start, end = max(start, reached + 1), min(end, parent_end)
        if end >= start:
            covered += end - start + 1
            reached = end
    return max(0, parent_end - parent_start + 1 - covered)


def write_file(name: str, path: str, language: str, file_info, last_modified: float, file_size: int) -> tuple[str, dict[str, Any]]:
    """
    The node of an analyzed file with its scopes, and the file's metrics for ``folder_metrics``.

    ``file_info`` is an analyzer's result: lizard's ``FileInformation`` or our ``FileMetrics``.
    """
    label = LANGUAGE_LABELS[language]
    measured = MEASURED_FILE_METRICS[language]
    scope_writer = _scope_writers.get(language) or _scope_writers.setdefault(language, _ScopeWriter(language))

    m: dict[str, Any] = {"loc": file_info.nloc, "last_modified": last_modified, "file_size": file_size, "file_count": 1}
    for field in measured - _FROM_SCOPES - COMPONENT_METRICS:
        m[field] = getattr(file_info, field, 0) or 0

    scopes: list = []  # every scope as (func, path, kind), parents first, in source order
    scope_writer.hidden = 0
    children = scope_writer.write(file_info.function_list, path, scopes)
    functions = [func for func, _, kind in scopes if kind == "function"]

    if "function_count" in measured:
        m["function_count"] = len(functions)
        m["parameter_count"] = sum(getattr(f, "parameter_count", 0) or 0 for f in functions)
        if functions:
            m["complexity_avg"] = sum(f.cyclomatic_complexity for f in functions) / len(functions)
            m["average_function_length"] = sum(f.nloc for f in functions) / len(functions)

    def witness(found) -> str:
        func, scope_path, _ = found
        return write_witness((scope_path, func.name, getattr(func, "start_line", 0), getattr(func, "end_line", 0)))

    def worst(value):
        """The executable function with the highest value (first in source order on ties)."""
        best = None
        for found in scopes:
            if found[2] == "function" and (best is None or value(found[0]) > value(best[0])):
                best = found
        return best

    if "complexity" in measured:
        top = worst(lambda f: f.cyclomatic_complexity) if scope_writer.complexity else None
        m["complexity"] = top[0].cyclomatic_complexity if top else 0
        m["complexity_witness"] = witness(top) if top else None
    witnesses: dict[str, str] = {}
    cognitive_top = None
    cognitive = lambda f: getattr(f, "cognitive_complexity", 0) or 0  # noqa: E731
    if "cognitive_complexity" in measured:
        cognitive_top = worst(cognitive) if scope_writer.cognitive else None
        m["cognitive_complexity"] = cognitive(cognitive_top[0]) if cognitive_top else 0

    # Component metrics: the max over the file's components, each naming its component. N/A when the file has none.
    components = []
    if COMPONENT_METRICS & measured and scope_writer.components:
        components = [found for found in scopes if getattr(found[0], "component_loc", None) is not None]
    for field in sorted(COMPONENT_METRICS) if components else ():
        best = max(components, key=lambda found: getattr(found[0], field))  # first in source order on ties
        m[field] = getattr(best[0], field)
        witnesses[field] = witness(best)
    if cognitive_top:
        witnesses["cognitive_complexity"] = witness(cognitive_top)
    if witnesses:
        m["witnesses"] = witnesses

    reasons = []
    if any(m.get(field) is None for field in _OPTIONAL_METRICS if field not in measured and field not in OVERLAY_METRICS):
        reasons.append(f"Not measured for {label} files")
    if any(m.get(field) is None for field in MEAN_OVER_FUNCTIONS & measured):
        reasons.append("No functions to average")
    if COMPONENT_METRICS & measured and not components:
        reasons.append("No React/Solid components in this file")
    m["na_reason"] = "; ".join(reasons)
    if hidden := scope_writer.hidden:
        m["analysis_error"] = f"{hidden:,} scope{'s' * (hidden > 1)} nested more than {MAX_SCOPE_DEPTH} levels deep: counted in this file's numbers, but not listed"

    return _NODE % (quote(name), '"file"', "null", quote(path), write_metrics(m), children, 0, 0), m


def write_failed_file(name: str, path: str, m: dict[str, Any]) -> str:
    """The node of a file that has no scopes: its analysis failed, or it was skipped."""
    return _NODE % (quote(name), '"file"', "null", quote(path), write_metrics(m), "", 0, 0)


def folder_metrics(children: list[dict[str, Any]]) -> dict[str, Any]:
    """A folder's metrics from those of its files and folders."""
    if not children:
        return {}
    m: dict[str, Any] = {
        "loc": sum(c["loc"] for c in children),
        # gitignored_count comes from discovery, not from the children.
        "last_modified": max((c["last_modified"] for c in children), default=0.0),
        "file_size": sum(c["file_size"] for c in children),
        "file_count": sum(c["file_count"] for c in children),
        "analysis_failed_count": sum(c.get("analysis_failed_count", 0) for c in children),
    }
    for name in _OPTIONAL_METRICS:
        measured = [c for c in children if c.get(name) is not None]
        if not measured:
            m[name] = None
        elif name in _MAX_ROLLUP:
            m[name] = max(c[name] for c in measured)
        elif name in _MEAN_ROLLUP:
            weight = sum(c.get("function_count") or 0 for c in measured)
            m[name] = sum(c[name] * (c.get("function_count") or 0) for c in measured) / weight if weight else None
        else:
            m[name] = sum(c[name] for c in measured)

    for c in children:
        if c.get("complexity") is not None and c.get("complexity_witness") is not None and c["complexity"] == m["complexity"]:
            m["complexity_witness"] = c["complexity_witness"]
            break

    witnesses = {}
    for name in _WITNESSED:
        source = next((c for c in children if c.get("witnesses") and name in c["witnesses"] and c.get(name) == m[name]), None)
        if source is not None:
            witnesses[name] = source["witnesses"][name]
    if witnesses:
        m["witnesses"] = witnesses

    if any(m[name] is None for name in _OPTIONAL_METRICS if name not in OVERLAY_METRICS):
        m["na_reason"] = "No file below measures this"
    return m


def folder_open(name: str, path: str, m: dict[str, Any]) -> str:
    """A folder node up to its children; ``FOLDER_CLOSE`` ends it."""
    return _FOLDER_OPEN % (quote(name), quote(path), write_metrics(m))
