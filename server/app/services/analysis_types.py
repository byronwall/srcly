from dataclasses import dataclass, field
from typing import List

@dataclass
class FunctionMetrics:
    name: str
    cyclomatic_complexity: int
    nloc: int
    start_line: int
    end_line: int
    parameter_count: int = 0
    max_nesting_depth: int = 0
    comment_lines: int = 0
    todo_count: int = 0
    # Cognitive complexity (Sonar's rules; see add_cognitive).
    cognitive_complexity: int = 0
    # Comment noise flags in this scope (see comment_noise.py).
    comment_noise: int = 0
    comment_noise_ratio: int = 0
    comment_noise_docblock: int = 0
    comment_noise_commented_code: int = 0
    # React/Solid component metrics; None unless this scope is a component
    # (see typescript/components.py).
    component_loc: int | None = None
    component_hook_count: int | None = None
    component_effect_count: int | None = None
    component_jsx_depth: int | None = None
    component_prop_count: int | None = None
    component_inline_handler_count: int | None = None
    component_jsx_conditional_count: int | None = None
    # TS/TSX Specific Metrics (per-function)
    ts_type_interface_count: int = 0
    # Markdown-specific metrics
    md_data_url_count: int = 0
    # TSX structure helpers
    contains_tsx: bool = False
    tsx_start_line: int = 0
    tsx_end_line: int = 0
    tsx_root_name: str = ""
    tsx_root_is_fragment: bool = False
    origin_type: str = ""
    is_jsx_container: bool = False
    # What a callback passed to a call is bound to: ``plates`` for ``const plates = createMemo(() => …)``.
    binding: str = ""
    children: List["FunctionMetrics"] = field(default_factory=list)
    # We store children to represent nested functions.

# Scope kinds. Analyzers emit a scope for every function, class, type, object
# literal, JSX container and markdown/CSS block; only "function" scopes are
# executable code. Function counts, means and the max-complexity witness use
# those alone; the rest are display scopes.
ScopeKind = str  # "function" | "class" | "type" | "object" | "jsx" | "imports" | "block"

_KIND_BY_ORIGIN: dict[str, str] = {
    # TypeScript / TSX
    "function_declaration": "function",
    "method_definition": "function",
    "arrow_function": "function",
    "function_expression": "function",
    "function": "function",
    "generator_function": "function",
    "generator_function_declaration": "function",
    "class_declaration": "class",
    "class_expression": "class",
    "interface_declaration": "type",
    "type_alias_declaration": "type",
    "object": "object",
    "jsx_element": "jsx",
    "jsx_self_closing_element": "jsx",
    "jsx_fragment": "jsx",
    "jsx_virtual_root": "jsx",
    # A component file's render body: a whole .astro, .svelte or .vue file.
    "component": "function",
    # Python
    "function_definition": "function",
    "async_function_definition": "function",
    "lambda": "function",
    "class_definition": "class",
    # Shared
    "imports": "imports",
}


def scope_kind(func) -> ScopeKind:
    """Kind of an analyzer scope. Lizard functions carry no origin and are functions."""
    origin = getattr(func, "origin_type", "") or ""
    if not origin:
        return "function"
    return _KIND_BY_ORIGIN.get(origin, "block")


def is_executable_scope(func) -> bool:
    return scope_kind(func) == "function"


def cognitive_nesting(node, breaks: frozenset[str], functions: frozenset[str], chained) -> int:
    """How many structural breaks enclose ``node`` inside its own function (Sonar's nesting level).

    ``try`` and plain blocks never nest; ``chained(n)`` is true for an ``else if`` that continues
    its chain at the same level."""
    depth, parent = 0, node.parent
    while parent is not None and parent.type not in functions:
        if parent.type in breaks and not chained(parent):
            depth += 1
        parent = parent.parent
    return depth


def add_cognitive(active_scopes: list[dict], amount: int, *, propagate: bool) -> None:
    """Add a cognitive-complexity increment to the innermost scope, and with ``propagate`` to the
    nearest executable scope when the innermost is a display scope (JSX, object literal).

    Sonar's rules: a structural break (``if``, loop, ``catch``, ternary, ``switch``) costs 1 plus
    its nesting level; ``else``, ``else if`` and each run of one boolean operator cost 1. So a flat
    chain of route checks stays low and nested code grows fast.
    """
    active_scopes[-1]["metrics"].cognitive_complexity += amount
    if propagate and not is_executable_scope(active_scopes[-1]["metrics"]):
        for scope in reversed(active_scopes[:-1]):
            if is_executable_scope(scope["metrics"]):
                scope["metrics"].cognitive_complexity += amount
                break


def is_named(name: str) -> bool:
    """A real identifier, not ``<For>(ƒ)``, ``(anonymous)`` or ``<div>``."""
    bare = name.removeprefix("(class) ")
    return bool(bare) and bare[0] not in "<(" and "(ƒ)" not in bare


def is_measured_symbol(name: str, loc, complexity) -> bool:
    """Whether a function or class scope is a symbol of its own. One-line lambdas and unnamed
    callbacks (``then(ƒ)``) with at most one branch are noise at every scope. ``srcly explain``
    and Change Lens chunks both ask here, so they name the same callbacks."""
    one_liner = (loc or 0) <= 1 and (complexity or 0) <= 2
    return not (one_liner and (name == "(lambda)" or not is_named(name)))


def iter_scopes(funcs):
    """Every scope at any depth, parents first, in source order. No recursion: generated code can nest thousands deep."""
    stack = list(reversed(funcs))
    while stack:
        func = stack.pop()
        yield func
        stack.extend(reversed(getattr(func, "children", None) or []))


def iter_executable_scopes(funcs):
    """Every executable scope at any depth, display scopes skipped but descended."""
    return (func for func in iter_scopes(funcs) if is_executable_scope(func))


# Which analyzer handled a file, mirroring ``analysis.analyze_single_file``.
# The client keeps the same ids (``metricApplicability.ts``: ``MetricLanguage``).
Language = str  # "ts" | "tsx" | "astro" | "svelte" | "vue" | "js" | "jsx" | "python" | "notebook" | "markdown" | "css" | "code" | "text"

LANGUAGE_LABELS: dict[str, str] = {
    "ts": "TypeScript",
    "tsx": "TSX",
    "astro": "Astro",
    "svelte": "Svelte",
    "vue": "Vue",
    "js": "JavaScript",
    "jsx": "JSX",
    "python": "Python",
    "notebook": "notebook",
    "markdown": "Markdown",
    "css": "CSS",
    "code": "lizard-analyzed",
    "text": "plain-text",
}

# Metrics an analyzer actually measures, per file and per scope. Anything not
# listed is N/A (null) for that language, never 0. LOC, size and file counts
# are always measured and aren't listed.
_CODE_CORE = frozenset({"complexity", "complexity_avg", "function_count", "average_function_length", "parameter_count"})
COMMENT_NOISE_METRICS = frozenset({
    "comment_noise",
    "comment_noise_ratio",
    "comment_noise_docblock",
    "comment_noise_commented_code",
})
_TREE_SITTER_CODE = _CODE_CORE | COMMENT_NOISE_METRICS | {"comment_lines", "max_nesting_depth", "todo_count", "classes_count", "cognitive_complexity"}
_TS = _TREE_SITTER_CODE | {
    "ts_any_usage_count",
    "ts_ignore_count",
    "ts_import_coupling_count",
    "ts_type_interface_count",
    "ts_export_count",
}
# Per component, and the max over a file's components (N/A with none).
COMPONENT_METRICS = frozenset({
    "component_loc",
    "component_hook_count",
    "component_effect_count",
    "component_jsx_depth",
    "component_prop_count",
    "component_inline_handler_count",
    "component_jsx_conditional_count",
})

MEASURED_FILE_METRICS: dict[str, frozenset[str]] = {
    "ts": frozenset(_TS),
    "tsx": frozenset(_TS | COMPONENT_METRICS),
    "astro": frozenset(_TS),
    "svelte": frozenset(_TS),
    "vue": frozenset(_TS),
    "js": frozenset(_TREE_SITTER_CODE),
    "jsx": frozenset(_TREE_SITTER_CODE | COMPONENT_METRICS),
    "python": frozenset(_TREE_SITTER_CODE | {"python_import_count"}),
    "code": _CODE_CORE,
    "markdown": frozenset({"md_data_url_count"}),
    "notebook": frozenset(),
    "css": frozenset(),
    "text": frozenset(),
}

_TREE_SITTER_SCOPE = frozenset({"complexity", "cognitive_complexity", "parameter_count", "max_nesting_depth", "comment_lines", "todo_count"}) | COMMENT_NOISE_METRICS
MEASURED_SCOPE_METRICS: dict[str, frozenset[str]] = {
    "ts": _TREE_SITTER_SCOPE | {"ts_type_interface_count"},
    "tsx": _TREE_SITTER_SCOPE | {"ts_type_interface_count"} | COMPONENT_METRICS,
    "astro": _TREE_SITTER_SCOPE | {"ts_type_interface_count"},
    "svelte": _TREE_SITTER_SCOPE | {"ts_type_interface_count"},
    "vue": _TREE_SITTER_SCOPE | {"ts_type_interface_count"},
    "js": _TREE_SITTER_SCOPE,
    "jsx": _TREE_SITTER_SCOPE | COMPONENT_METRICS,
    "python": _TREE_SITTER_SCOPE,
    "code": frozenset({"complexity", "parameter_count"}),
    "markdown": frozenset({"md_data_url_count"}),
    "notebook": frozenset(),
    "css": frozenset(),
    "text": frozenset(),
}

# Git activity: per file from history, not from any analyzer, so they are
# never "not measured for <language>". ``services/activity.py`` fills them.
ACTIVITY_METRICS = frozenset({"commit_count", "churn_lines"})
# Lint and type-check findings: from external tools (``services/findings``),
# laid over the tree when it is served, per file.
FINDINGS_METRICS = frozenset({"finding_count", "error_count"})
# Data-flow file facts from the engine's tier-1 ``fileFacts`` (``services/dataflow/facts``):
# TypeScript and TSX only, laid over the tree from the data-flow check the app runs after a scan.
FACTS_METRICS = frozenset(
    {
        "dataflow_impossible_defenses",
        "dataflow_repeated_forks",
        "dataflow_dropped_promises",
        "dataflow_outside_writes",
        "dataflow_io_sites",
    }
)
# Render-path metrics from the engine's tier-2 report (``services/dataflow/signals``): files with JSX,
# laid over the tree when a render-path check (``srcly report --dataflow``) left a result.
RENDER_METRICS = frozenset(
    {
        "dataflow_relay_hops",
        "dataflow_fan_out",
        "dataflow_representation_changes",
        "dataflow_path_depth",
    }
)
# Implicit state machines from the engine's tier-1 ``stateSignals`` (``services/dataflow/state``):
# TypeScript and TSX only, run with the file facts.
STATE_METRICS = frozenset({"dataflow_implicit_state"})
# Filled after the scan, so never "not measured for <language>".
OVERLAY_METRICS = ACTIVITY_METRICS | FINDINGS_METRICS | FACTS_METRICS | RENDER_METRICS | STATE_METRICS

# Means over a file's functions; with no functions there is nothing to average.
MEAN_OVER_FUNCTIONS = frozenset({"complexity_avg", "average_function_length"})


@dataclass
class FileMetrics:
    nloc: int
    average_cyclomatic_complexity: float
    function_list: List[FunctionMetrics] = field(default_factory=list)
    filename: str = ""
    comment_lines: int = 0
    comment_noise: int = 0
    comment_noise_ratio: int = 0
    comment_noise_docblock: int = 0
    comment_noise_commented_code: int = 0
    max_nesting_depth: int = 0
    average_function_length: float = 0.0
    parameter_count: int = 0
    todo_count: int = 0
    classes_count: int = 0
    
    # TS/TSX Specific Metrics. Component metrics are computed from the
    # component scopes in ``tree_json.write_file``.
    ts_any_usage_count: int = 0
    ts_ignore_count: int = 0
    ts_import_coupling_count: int = 0
    ts_type_interface_count: int = 0
    ts_export_count: int = 0
    # Python-specific metrics
    python_import_count: int = 0
    # Markdown-specific metrics (per-file)
    md_data_url_count: int = 0
