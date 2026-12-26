"""Plan the tools for a folder, run each as its own guarded job, and cache the result."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
import threading
from collections import Counter, OrderedDict
from dataclasses import replace
from pathlib import Path
from typing import Optional, Sequence

from app.services import inputs, srcly_config
from app.services.findings import astgrep, async_loops, boundaries, builtin_ts, stakes, copied_type_casts, duplicate_helpers, duplicate_types, effects, import_cycles, reachability, ruff, solid, typescript, ui
from app.services.findings.model import Finding, FindingsResult, ToolRun
from app.services.findings.tools import MissingTool, SkippedTool, Tool, run, start_worker, timed_out
from app.services.scan_workers import CancelToken, run_file_analyses, track_scan

FINDINGS_FORMAT = 9  # 5: Finding.sites; 6: ToolRun.outcome and unread; 7: entries keep the reads of their tools; 8: ToolRun.rules and scopes; 9: ToolRun.home, every unrun config planned as skipped
MAX_MEMORY_ENTRIES = 8
MAX_DISK_ENTRIES = 40
# A worker still running this long after twice its tool's timeout is killed (a tool can run more than one process).
GRACE_SECONDS = 15.0
# Tools running at once. Each reads the whole repo, and several load the TypeScript program: all at once they
# starve each other and time out on work that each finishes alone.
MAX_RUNNING_TOOLS = max(1, min(4, (os.cpu_count() or 2) // 2))


def plan_tools(root: Path, *, portable: bool = False, stop: Optional[Path] = None) -> list[Tool]:
    """
    The tools to run for ``root``, with no configuration:

    - the project's ``tsc`` per tsconfig and ``eslint`` per config, when the
      project has both the binary and the config (skipped when ``portable``,
      for compare snapshots that have no ``node_modules``);
    - ``ruff`` for Python, with the project's config or srcly's defaults;
    - srcly's TS rules on every TS file;
    - srcly's reachability check over the whole TS import graph, and its
      Solid rules on every file that imports ``solid-js``, and its
      await-in-loop and effect rules on every non-test JS/TS file, and its duplicate-type
      rule over every non-test TS file, and its copied-type-cast rule (a
      type-checked Node script) per project tsconfig;
    - its ``duplicate-helper`` rule over every non-test TS file;
    - its ``import-cycle`` rule over the repo's import graph;
    - the ``boundary`` rule, when ``srcly.toml`` has a ``[boundaries]`` table;
    - its UI rules on every JS, TS, CSS and SCSS file;
    - the project's ast-grep rule pack in ``.srcly/rules/``, when it has one.

    A tool whose every rule ``srcly.toml`` ``[rules]`` turns off is left out.
    """
    root = root.resolve()
    if stop is None:
        from app.services.analysis import find_repo_root

        stop = find_repo_root(root if root.is_dir() else root.parent)
    project_ts = [] if portable else typescript.plan(root, stop)
    off = set(srcly_config.load(root).off)
    tools = [
        *project_ts,
        *ruff.plan(root, stop),
        *astgrep.plan(root, stop),
        builtin_ts.BuiltinTsTool(root),
        reachability.ReachabilityTool(root),
        solid.SolidTool(root),
        async_loops.AwaitInLoopTool(root),
        effects.EffectsTool(root),
        duplicate_types.DuplicateTypeTool(root),
        duplicate_helpers.DuplicateHelperTool(root),
        import_cycles.ImportCycleTool(root),
        *boundaries.plan(root),
        ui.UiTool(root),
        *([] if portable else copied_type_casts.plan(root, stop)),
    ]
    return [t for t in tools if not t.rules or set(t.rules) - off]


def _dedupe(findings: list[Finding]) -> list[Finding]:
    """Two tsc projects sharing a file report its errors twice; keep one."""
    seen: set[tuple] = set()
    out = []
    for f in findings:
        key = (f.tool.split(":", 1)[0], f.path, f.line, f.column, f.rule, f.message)
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


def _run_in_worker(item: tuple[int, Tool]) -> tuple[ToolRun, list[Finding], dict]:
    with inputs.recording() as reads:
        tool_run, found = run(item[1])
    return tool_run, found, reads


def run_tools(root: Path, tools: Sequence[Tool], cancel: Optional[CancelToken] = None) -> FindingsResult:
    """
    Run the tools, ``MAX_RUNNING_TOOLS`` at a time, each in a worker process: they are Python walks that would wait
    for each other's GIL (and a server's requests for theirs). A tool's timeout counts from its own start, and a
    worker past it is killed with the process it runs. Results keep the order of ``tools``.
    Raises ``ScanCancelled`` when ``cancel`` fires or the server stops.
    """
    results: dict[int, tuple[ToolRun, list[Finding]]] = {
        i: run(t) for i, t in enumerate(tools) if isinstance(t, (SkippedTool, MissingTool))
    }
    with track_scan(cancel or CancelToken()) as token:
        outcome = run_file_analyses(
            [(i, t) for i, t in enumerate(tools) if i not in results],
            timeout_seconds=lambda item: 2 * item[1].timeout + GRACE_SECONDS,
            max_workers=MAX_RUNNING_TOOLS,
            cancel=token,
            analyze_fn=_run_in_worker,
            queue_depth=1,
            worker_init=(start_worker, (dict(os.environ),)),
        )
    for (i, _), (tool_run, found, reads) in outcome.results:
        results[i] = (tool_run, found)
        inputs.carry(reads)
    for failure in outcome.failures:
        i, tool = failure.path
        results[i] = (tool.new_run(), [])
        if failure.reason == "timeout":
            timed_out(results[i][0], tool)
        else:
            results[i][0].status, results[i][0].outcome = "na", "failed"
            results[i][0].reason = f"{tool.label} crashed: {failure.detail}"
    runs = [results[i][0] for i in range(len(tools))]
    findings = _dedupe([f for i in range(len(tools)) for f in results[i][1]])
    counts: dict[str, list[int]] = {}
    levels: dict[str, Counter] = {}
    for f in findings:
        c = counts.setdefault(f.tool, [0, 0])
        c[0] += 1
        c[1] += f.severity == "error"
        levels.setdefault(f.tool, Counter())[stakes.of(f)] += 1
    for tool_run in runs:
        if tool_run.ok:
            tool_run.finding_count, tool_run.error_count = counts.get(tool_run.id, (0, 0))
            tool_run.levels = dict(levels.get(tool_run.id, {}))
    findings.sort(key=lambda f: (f.path, f.line, f.column, f.tool, f.rule))
    return FindingsResult(root=str(root.resolve()), status="ok", tools=runs, findings=findings)


# -- cache -------------------------------------------------------------------


class FindingsCache:
    """
    Results by root + srcly's code + file fingerprint + tool signatures, in memory and gzipped on disk. Each
    entry keeps the stamps of the files its tools read beyond the scan (``inputs.note``); a hit needs them unchanged,
    and passes them on to a caller that is ``recording``.
    """

    def __init__(self, directory: Optional[Path] = None) -> None:
        self._directory = directory
        self._memory: OrderedDict[str, tuple[FindingsResult, dict]] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def directory(self) -> Path:
        if self._directory is not None:
            return self._directory
        from app.services.cache import cache_dir

        return cache_dir().parent / "findings"

    def get(self, key: str) -> Optional[FindingsResult]:
        with self._lock:
            hit = self._memory.get(key)
            if hit is not None:
                self._memory.move_to_end(key)
        if hit is None:
            try:
                with gzip.open(self.directory / f"{key}.json.gz", "rt", encoding="utf-8") as fh:
                    data = json.load(fh)
                hit = (FindingsResult.from_dict(data), {Path(p): st for p, st in data["reads"].items()})
            except Exception:  # noqa: BLE001 - a bad entry is a miss
                return None
            self._remember(key, *hit)
        if not inputs.unchanged(hit[1]):
            return None
        inputs.carry(hit[1])
        return hit[0]

    def put(self, key: str, result: FindingsResult, reads: Optional[dict] = None) -> None:
        reads = dict(reads or {})
        self._remember(key, result, reads)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            target = self.directory / f"{key}.json.gz"
            tmp = target.with_suffix(f".{os.getpid()}.tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                json.dump({**result.as_dict(), "reads": {str(p): st for p, st in reads.items()}}, fh)
            os.replace(tmp, target)
            entries = sorted(self.directory.glob("*.json.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
            for stale in entries[MAX_DISK_ENTRIES:]:
                stale.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001 - the cache is best-effort
            print(f"⚠️  Could not cache findings: {exc}", file=sys.stderr, flush=True)

    def _remember(self, key: str, result: FindingsResult, reads: dict) -> None:
        with self._lock:
            self._memory[key] = (result, reads)
            self._memory.move_to_end(key)
            while len(self._memory) > MAX_MEMORY_ENTRIES:
                self._memory.popitem(last=False)

    def clear_memory(self) -> None:
        with self._lock:
            self._memory.clear()


findings_cache = FindingsCache()


def tools_signature(root: Path) -> str:
    """The signatures of the tools ``collect`` would plan for ``root``; empty when planning fails."""
    try:
        return "\n".join(sorted(t.signature() for t in plan_tools(root)))
    except Exception:  # noqa: BLE001 - the job reports a planning failure itself
        return ""


def cache_key(root: Path, fingerprint: str, tools: Sequence[Tool], portable: bool) -> str:
    signatures = "\n".join(sorted(t.signature() for t in tools))
    # srcly's code is in the key: a release, or an edit in a checkout, that changes a rule never serves the old answer.
    from app.services.cache import code_stamp

    raw = f"format={FINDINGS_FORMAT};{code_stamp()};{root.resolve()};{fingerprint};{portable};{signatures}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def collect(
    root: Path,
    *,
    fingerprint: Optional[str] = None,
    portable: bool = False,
    tools: Optional[Sequence[Tool]] = None,
    cache: Optional[FindingsCache] = None,
    use_cache: bool = True,
    cancel: Optional[CancelToken] = None,
) -> FindingsResult:
    """
    Findings for ``root``. Never raises for tool problems: each tool that is
    missing, fails or times out comes back N/A with its reason. Cached only
    when a ``fingerprint`` of the scanned files is given.

    A failed tool is cached with the rest: a tool that fails every time (a ``tsc``
    heap crash) must not make every call run every tool again. A served failure says
    so in its reason. ``use_cache=False`` (``--refresh``) runs every tool again and
    stores that result. ``cancel`` stops the tools and raises ``ScanCancelled``.
    """
    root = root.resolve()
    tools = list(tools) if tools is not None else plan_tools(root, portable=portable)
    store = cache or findings_cache
    key = cache_key(root, fingerprint, tools, portable) if fingerprint else None
    if key and use_cache:
        hit = store.get(key)
        if hit is not None:
            return _kept(hit, {t.id for t in tools if isinstance(t, SkippedTool)})
    result, reads = _measured(root, tools, cancel)
    if key:
        store.put(key, result, reads)
    return result


def _measured(root: Path, tools: Sequence[Tool], cancel: Optional[CancelToken] = None) -> tuple[FindingsResult, dict]:
    """The tools' result and the stamps of the files they read beyond the scan."""
    with inputs.recording() as reads:
        result = run_tools(root, tools, cancel)
    return result, reads


KEPT = " (kept from the last run on these files; `srcly findings --refresh` runs it again)"


def _kept(hit: FindingsResult, skips: set[str]) -> FindingsResult:
    """A cached result with each failed tool marked as not run again. A planned skip is no failure."""
    if all(t.ok or t.id in skips for t in hit.tools):
        return hit
    runs = [t if t.ok or t.id in skips else replace(t, reason=t.reason + KEPT) for t in hit.tools]
    return replace(hit, tools=runs)
