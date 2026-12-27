from typing import Any, Dict, List, Tuple
from pydantic import BaseModel, Field, PrivateAttr

class Witness(BaseModel):
    """The function responsible for a max-type metric, so the UI can open it."""

    path: str  # node path of the function: "<file>::<scope>::<name>"
    name: str
    start_line: int = 0
    end_line: int = 0


class Metrics(BaseModel):
    # Always measured: every file has lines, bytes and a mtime.
    loc: int = 0
    last_modified: float = 0.0
    gitignored_count: int = 0
    file_size: int = 0
    file_count: int = 0

    # Everything below is ``None`` (N/A) when the metric doesn't apply to the
    # node's language, the file was skipped or failed, or (for means) there are
    # no functions to average. A measured zero stays 0. ``na_reason`` says why
    # this node's ``None`` values are missing. Folder rollups ignore N/A
    # children; a folder value is ``None`` only when no child measured it.
    #
    # Max cyclomatic complexity (CCN) of any executable function in this node,
    # so files and folders mean the same thing; ``complexity_witness`` names
    # that function. A scope node holds its own CCN.
    complexity: float | None = None
    complexity_witness: Witness | None = None
    # Mean CCN over executable functions (any depth), weighted by function
    # count for folders.
    complexity_avg: float | None = None
    # Cognitive complexity (Sonar's rules): exact for a function; a file or folder
    # holds its worst function's value and names it in ``witnesses``.
    cognitive_complexity: int | None = None
    # Executable functions at any depth (methods, nested functions, arrows);
    # classes, types, object literals and JSX containers don't count.
    function_count: int | None = None

    comment_lines: int | None = None
    # Comment noise: flags for over-commenting on absolute thresholds (see
    # ``services/comment_noise.py``). The total and its three parts.
    comment_noise: int | None = None
    comment_noise_ratio: int | None = None
    comment_noise_docblock: int | None = None
    comment_noise_commented_code: int | None = None
    max_nesting_depth: int | None = None
    average_function_length: float | None = None
    parameter_count: int | None = None
    # Neutral detail: shown, never ranked as risk.
    todo_count: int | None = None
    classes_count: int | None = None

    # React/Solid components (TSX). A component scope holds its own values;
    # files and folders hold the max over their components, and ``witnesses``
    # names the component behind each max. N/A when there are no components.
    component_loc: int | None = None
    component_hook_count: int | None = None
    component_effect_count: int | None = None
    component_jsx_depth: int | None = None
    component_prop_count: int | None = None
    component_inline_handler_count: int | None = None
    component_jsx_conditional_count: int | None = None
    witnesses: dict[str, Witness] | None = None

    # TS/TSX Specific Metrics
    ts_any_usage_count: int | None = None
    ts_ignore_count: int | None = None
    # Neutral detail
    ts_import_coupling_count: int | None = None
    ts_type_interface_count: int | None = None
    ts_export_count: int | None = None

    # Python-specific metrics
    python_import_count: int | None = None

    # Markdown-specific metrics
    md_data_url_count: int | None = None

    # Git activity (``services/activity.py``), laid over the tree when it is
    # served: commits touching the file in the selected window, and lines
    # added + removed by them. Files and folders (sums) only; scopes are N/A.
    commit_count: int | None = None
    churn_lines: int | None = None

    # Lint and type-check findings (``services/findings``), laid over the tree
    # when it is served: everything the checkers reported for the file, and
    # the errors among them. N/A when no checker covers the file or its
    # checker failed or timed out. Files and folders (sums); scopes are N/A.
    finding_count: int | None = None
    error_count: int | None = None

    # Data-flow metrics (``services/dataflow/facts``, ``signals``, ``state``), laid
    # over the tree from the saved engine runs: TS/TSX files and folders; scopes N/A.
    dataflow_impossible_defenses: int | None = None
    dataflow_repeated_forks: int | None = None
    dataflow_dropped_promises: int | None = None
    dataflow_outside_writes: int | None = None
    dataflow_io_sites: int | None = None
    dataflow_relay_hops: int | None = None
    dataflow_fan_out: int | None = None
    dataflow_representation_changes: int | None = None
    dataflow_path_depth: int | None = None
    dataflow_implicit_state: int | None = None

    na_reason: str = ""
    # Per-metric reasons that override ``na_reason`` (activity has its own:
    # "Not a Git repository", "Shallow clone", ...).
    na_reasons: dict[str, str] | None = None
    # Per-metric reasons a count is only a lower bound (findings: a checker failed, was skipped or could not read
    # a file here). The count stands; the reason says it may be more.
    partial_reasons: dict[str, str] | None = None

    # Analysis outcome. Files whose analyzer timed out, crashed, or raised stay
    # in the tree with fallback LOC/size; ``analysis_status`` says why
    # ("ok" | "timeout" | "error" | "crash" | "too_large"). "too_large" files are
    # over ``MAX_ANALYZED_FILE_BYTES`` and were skipped on purpose, so they do
    # not count in ``analysis_failed_count``. Folders sum failed files below.
    # An "ok" file has an ``analysis_error`` when its deepest scopes are not listed (``tree_json.MAX_SCOPE_DEPTH``).
    analysis_status: str = "ok"
    analysis_error: str = ""
    analysis_failed_count: int = 0


# Metrics that can be N/A, in display order. Rollup rules live in
# ``tree_json.folder_metrics``.
OPTIONAL_METRIC_FIELDS: tuple[str, ...] = tuple(
    name for name, field in Metrics.model_fields.items()
    if name not in ("complexity_witness", "witnesses", "na_reasons", "partial_reasons") and field.default is None
)


class ActivityInfo(BaseModel):
    """Git activity status for a whole tree (root node only)."""

    window: str
    window_label: str
    status: str  # "ok" | "na"
    reason: str = ""
    note: str = ""  # e.g. uncommitted changes; results are still valid
    head: str = ""
    files_touched: int = 0


class FindingsTool(BaseModel):
    """One checker run: which tool, from where, and how it went."""

    id: str
    tool: str  # "tsc" | "eslint" | "ruff" | "srcly-ts"
    label: str  # "tsc (client/tsconfig.app.json)", "ruff (srcly defaults)"
    source: str  # "project" | "srcly defaults"
    status: str  # "ok" | "na"
    reason: str = ""
    seconds: float = 0.0
    finding_count: int = 0
    error_count: int = 0
    levels: Dict[str, int] = Field(default_factory=dict)  # findings per stakes level: {"bug": 3, "style": 12}
    files_checked: int | None = None
    outcome: str = "ran"  # "ran" | "failed" | "timed-out" | "skipped" (findings/model.py Outcome)
    unchecked: Dict[str, str] = Field(default_factory=dict)  # rules it ran but could not check, with why
    unread: int = 0  # files it meant to check but could not (each reads N/A)


class FindingsInfo(BaseModel):
    """Lint and type-check status for a whole tree (root node only)."""

    status: str  # "running" | "ok" | "na"
    reason: str = ""
    tools: List[FindingsTool] = Field(default_factory=list)
    finding_count: int = 0


class DataflowInfo(BaseModel):
    """Whether the data-flow signals ran for a tree (root node only, after ``--dataflow``)."""

    status: str  # "ok" | "na"
    reason: str = ""


class AnalysisInfo(BaseModel):
    """Where a CLI command's tree came from (root node only; set by ``reporting.scan_tree``)."""

    reused: bool  # True: the saved scan matched the files' fingerprint, so nothing was rescanned
    scanned_at: str  # ISO time of the scan the tree came from
    scan_seconds: float = 0.0
    files_failed: int = 0  # analyzer timeouts, crashes and errors (fallback LOC only)


class IgnoredRoot(BaseModel):
    """Why a scanned folder has no files: Git ignores it. ``folder`` is the topmost ignored folder, the root or one above it."""

    folder: str
    pattern: str
    source: str  # the file that holds the pattern, with its line: ``.gitignore:3``


class Node(BaseModel):
    name: str
    type: str  # "folder", "file", "function", "function_body"
    # For "function" nodes: the scope kind ("function" is executable code;
    # "class" | "type" | "object" | "jsx" | "imports" | "block" are display
    # scopes). ``None`` for folders, files and bodies.
    kind: str | None = None
    path: str
    metrics: Metrics
    # Use default_factory to avoid sharing the same list across instances
    children: List["Node"] = Field(default_factory=list)
    start_line: int = 0
    end_line: int = 0
    # Root only: whether Git activity could be measured, and for which window.
    activity: ActivityInfo | None = None
    # Root only: whether the checks finished, and which tools ran.
    findings: FindingsInfo | None = None
    # Root only: whether the data-flow signals ran (``services/dataflow/signals``).
    dataflow: DataflowInfo | None = None
    # Root only: set when the scan has no files because Git ignores the root, so 0 files is not an empty folder.
    ignored: IgnoredRoot | None = None
    # Root only, CLI only (never on the wire): whether ``reporting.scan_tree`` reused the saved scan.
    _analysis: AnalysisInfo | None = PrivateAttr(default=None)
    # Root only, CLI only: the data-flow runs ``scan_tree`` laid over the tree (file facts, render path, implicit state).
    _facts: Any = PrivateAttr(default=None)
    _dataflow: Any = PrivateAttr(default=None)
    _state: Any = PrivateAttr(default=None)
    # Root only, CLI only: the lint and rule findings ``scan_tree`` laid over the tree (a ``FindingsResult``).
    _checks: Any = PrivateAttr(default=None)
    # Root only, CLI only: the scan as plain JSON, for readers that take the dict (capability sizes).
    _scan: Any = PrivateAttr(default=None)

    model_config = {
        "populate_by_name": True
    }

# --- Hierarchical dependency graph contract (client/src/viz/deps/contract.ts) ---

class DepGraphNode(BaseModel):
    """folder | file | symbol | external node in the dependency hierarchy."""

    model_config = {"populate_by_name": True}

    id: str
    kind: str
    name: str
    parent: str | None = None
    path: str | None = None
    abs_path: str | None = Field(default=None, alias="absPath")
    language: str | None = None
    is_test: bool | None = Field(default=None, alias="isTest")
    symbol_kind: str | None = Field(default=None, alias="symbolKind")
    line: int | None = None
    # A file the parser could not read: its imports are unknown, not none.
    unread: bool | None = None


class DepGraphEdge(BaseModel):
    """importer → imported; endpoints are file, symbol or external ids."""

    model_config = {"populate_by_name": True}

    source: str
    target: str
    type_only: bool | None = Field(default=None, alias="typeOnly")
    via_barrel: bool | None = Field(default=None, alias="viaBarrel")
    symbols: List[str] | None = None
    # Ids of the modules the imports name on the way to `target`. For server readers, not the API.
    through: List[str] | None = Field(default=None, exclude=True)


class DepGraph(BaseModel):
    root: str
    nodes: List[DepGraphNode]
    edges: List[DepGraphEdge]


class SymbolThrough(BaseModel):
    """A member of a type or base class that a symbol stands in for, and how many uses of it can reach the symbol."""

    member: str
    file: str
    line: int
    uses: int


class SymbolGraphNode(BaseModel):
    """A declaration in the symbol reference graph, or a file's module-level code (`kind: module`)."""

    model_config = {"populate_by_name": True}

    id: str
    name: str
    kind: str
    file: str
    line: int
    end_line: int = Field(alias="endLine")
    container: str | None = None
    exported: bool | None = None
    is_test: bool | None = Field(default=None, alias="isTest")
    language: str
    # Distinct symbols that reference it, and that it references, over the whole index.
    in_count: int = Field(alias="inCount")
    out_count: int = Field(alias="outCount")
    # Hops from the focus in a neighbourhood (0 for the focus).
    hop: int | None = None
    # `none`: nothing in the index references it; `tests`: only test files do. Absent otherwise (and for modules).
    refs: str | None = None
    # The declared members (`T.run`) whose uses can reach it, when only a type names the receiver. No edges.
    through: list[SymbolThrough] | None = None


class SymbolGraphEdge(BaseModel):
    """source references target: `call`, `instantiate`, `read`, `write`, `type`, `extends` or `implements`."""

    source: str
    target: str
    kind: str
    # Where in the source's file, ascending; at most MAX_EDGE_LINES of them.
    lines: List[int]
    count: int
    # How the reference was resolved: `exact`, `typed` (through a declared type) or `name` (member name alone).
    resolution: str
    # An `http` reference: the request as matched, `GET /api/items/{id}`.
    via: str | None = None


class SymbolIndexInfo(BaseModel):
    model_config = {"populate_by_name": True}

    symbols: int
    references: int
    files: int
    unresolved_members: int = Field(alias="unresolvedMembers")
    built_ms: int = Field(alias="builtMs")
    # Client requests joined to a handler of the index, and ones nothing answers.
    http_links: int = Field(0, alias="httpLinks")
    http_unmatched: int = Field(0, alias="httpUnmatched")
    # Who bound the TypeScript references, "checker" or "tree-sitter", and why not the checker.
    binder: str = "tree-sitter"
    binder_reason: str | None = Field(None, alias="binderReason")
    # Checker mode: unbound references by reason, module declarations that joined no symbol, TS files outside the Program.
    unbound: Dict[str, int] = Field(default_factory=dict)
    mismatched: int = 0
    outside_program: int = Field(0, alias="outsideProgram")


class SymbolAt(BaseModel):
    """The symbol bound at a source position, or the candidates when the index cannot tell."""

    id: str | None = None
    candidates: List[str] = Field(default_factory=list)
    index: SymbolIndexInfo


class SymbolGraph(BaseModel):
    root: str
    focus: str
    nodes: List[SymbolGraphNode]
    edges: List[SymbolGraphEdge]
    truncated: bool | None = None
    index: SymbolIndexInfo


class SymbolPath(BaseModel):
    """The shortest chain of references between two symbols, or that there is none."""

    root: str
    start: str
    end: str
    found: bool
    # `forward`: start references … references end; `backward`: the chain runs the other way; None: no chain.
    direction: str | None = None
    steps: int
    # On a chain, in order (`hop` is the position); otherwise the two ends.
    nodes: List[SymbolGraphNode]
    # The merged references of each step.
    edges: List[SymbolGraphEdge]
    index: SymbolIndexInfo


class SymbolSearchHit(BaseModel):
    model_config = {"populate_by_name": True}

    id: str
    name: str
    kind: str
    file: str
    line: int
    container: str | None = None
    in_count: int = Field(alias="inCount")
    out_count: int = Field(alias="outCount")
    exported: bool | None = None
    # Declared lines, for ranking what is unreferenced by its size.
    lines: int | None = None
    # Incoming reference sites (``in_count`` counts the distinct referencing symbols),
    # and how many of them were matched by name only (shown, never trusted).
    sites: int | None = None
    by_name: int | None = Field(default=None, alias="byName")


class SymbolSearch(BaseModel):
    hits: List[SymbolSearchHit]
    index: SymbolIndexInfo


class SymbolStats(BaseModel):
    """What stands out in the whole index: symbols nothing references, and the ones everything does."""

    model_config = {"populate_by_name": True}

    root: str
    # Nothing in the index references them (modules and test files aside): private ones first, then by size.
    unreferenced: List[SymbolSearchHit]
    unreferenced_count: int = Field(alias="unreferencedCount")
    unreferenced_private: int = Field(alias="unreferencedPrivate")
    # Referenced from test files only.
    test_only: List[SymbolSearchHit] = Field(alias="testOnly")
    test_only_count: int = Field(alias="testOnlyCount")
    # Most distinct referencing symbols first.
    hubs: List[SymbolSearchHit]
    index: SymbolIndexInfo


class FlowGroupInfo(BaseModel):
    """One way to pick entry functions: the call-graph roots, or a group named in srcly.toml."""

    name: str
    source: str  # "roots" or "config"
    flows: int
    # Entries whose whole call tree stays in their own file: no flow to draw.
    dropped: int = 0


class FlowItem(BaseModel):
    """One entry function and the files its static call tree reaches."""

    id: str
    name: str
    file: str
    line: int
    functions: int
    # (file, fewest hops from the entry), in the order the walk first reaches each.
    files: List[Tuple[str, int]]
    # Calls past the depth limit, not followed.
    cut: int = 0


class FlowRow(BaseModel):
    """One line of a flow read in call order: a function, or a call to one read elsewhere."""

    model_config = {"populate_by_name": True}

    id: str
    name: str
    file: str
    line: int
    end_line: int = Field(alias="endLine")
    # Where the function itself is declared. A constructor's span (line..endLine) starts earlier,
    # at its class's first field initializer.
    decl_line: int = Field(alias="declLine")
    # Hops from the entry.
    depth: int
    # "open" (read here), "again" (read above), "later" (read below, under a nearer caller),
    # "recursion" (one of its own callers) or "cut" (past the depth limit, not read).
    state: str
    # The caller's lines that make this call; empty for the entry.
    at: List[int]


class FlowTree(BaseModel):
    root: str
    flow: FlowItem
    rows: List[FlowRow]
    depth: int
    index: SymbolIndexInfo


class FlowTogether(BaseModel):
    """Files that the same flows always read together."""

    files: List[str]
    flows: int


class FlowMap(BaseModel):
    model_config = {"populate_by_name": True}

    root: str
    group: str
    groups: List[FlowGroupInfo]
    # Most files first.
    flows: List[FlowItem]
    depth: int
    # A file read by this many flows or more is shared code.
    shared_at: int = Field(alias="sharedAt")
    together: List[FlowTogether]
    config_errors: List[str] = Field(default_factory=list, alias="configErrors")
    index: SymbolIndexInfo
