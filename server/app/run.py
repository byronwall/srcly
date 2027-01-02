import argparse
import json
import os
import shlex
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote

import uvicorn

from app import startup_info
from app.services import activity, file_classes, metric_catalog, quadrants, reporting, scopes
from app.services.analysis import file_root_message
from app.services.output_warning import warn_if_not_ignored
from app.services.scan_workers import ScanCancelled

# Seconds uvicorn waits for open connections after Ctrl+C before closing them.
GRACEFUL_SHUTDOWN_SECONDS = 3
# Conventional exit status for a process stopped by SIGINT.
EXIT_INTERRUPTED = 130


def _open_browser_later(url: str, delay: float = 1.0) -> None:
    """
    Open the default web browser after a short delay.

    This lets the server start first so the page is reachable.
    """

    def _worker() -> None:
        time.sleep(delay)
        try:
            webbrowser.open(url)
        except Exception:
            # Don't crash the CLI if opening the browser fails (e.g. headless env)
            pass

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()


def _find_repo_root(start_path: str) -> str:
    """
    Walk upwards from ``start_path`` to find a Git repository root.

    Returns the first directory that contains a `.git` directory or file.
    If none is found, the original ``start_path`` is returned.
    """
    current = os.path.abspath(start_path)

    while True:
        git_path = os.path.join(current, ".git")
        if os.path.exists(git_path):
            return current

        parent = os.path.dirname(current)
        if parent == current:
            # Reached filesystem root; fall back to the original start path.
            return os.path.abspath(start_path)

        current = parent


def main(argv: list[str] | None = None) -> None:
    """CLI entry point. Ctrl+C exits promptly with status 130 and no traceback."""
    try:
        _main(argv)
    except (KeyboardInterrupt, ScanCancelled):
        print("\nStopped.", file=sys.stderr, flush=True)
        raise SystemExit(EXIT_INTERRUPTED)


def _main(argv: list[str] | None = None) -> None:
    """
    Parse arguments and dispatch.

    - With no path argument, uses the enclosing Git repo root as the codebase root.
    - If a path is provided (including "."), uses that as the codebase root.
    - Starts the FastAPI server.
    - Opens the default browser to the app URL.
    """
    argv = list(argv) if argv is not None else sys.argv[1:]
    from app.services import commands

    headless = _headless_parser()
    if argv and argv[0] in commands.names(headless):
        # stderr, so JSON on stdout stays clean.
        print(startup_info.version_line(), file=sys.stderr, flush=True)
        _run_headless(headless, argv)
        return

    parser = argparse.ArgumentParser(
        prog="srcly",
        description=(
            "Interactive codebase treemap and metrics viewer. "
            "By default, analyzes the enclosing Git repository root."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "headless commands for agents and CI (run `srcly <command> --help`; `srcly commands --json` for flags):\n"
            + commands.listing(headless)
        ),
    )
    parser.add_argument(
        "path",
        nargs="?",
        help=(
            "Path to the codebase to analyze. "
            "If omitted, the enclosing Git repo root is used. "
            'Use "." explicitly to analyze the current directory.'
        ),
    )
    parser.add_argument("--version", action="version", version=startup_info.version_line())
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind the server to (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to run the server on (default: random free port).",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Don't open a browser tab (a tab already open on this port reconnects by itself).",
    )

    args = parser.parse_args(argv)

    if args.path is None:
        target_path = _find_repo_root(os.getcwd())
        in_repo = os.path.exists(os.path.join(target_path, ".git"))
        source = "enclosing Git repo root" if in_repo else "current directory, not in a Git repo"
    else:
        target_path = os.path.abspath(args.path)
        source = "path argument"

    if not os.path.exists(target_path):
        raise SystemExit(f"Path does not exist: {target_path}")
    if message := file_root_message(Path(target_path)):
        raise SystemExit(message)

    port = args.port
    if port is None:
        # Find a random free port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("", 0))
            port = s.getsockname()[1]

    # Resolve a relative launcher before changing to the repo the API will serve.
    from app.services import server_info

    server_info.record_cli_launch(target=target_path, host=args.host, port=port, argv=sys.argv)
    os.chdir(target_path)

    url = f"http://{args.host}:{port}"
    if args.path is not None:
        # A path given on the command line is the one to analyze: open on it, not on the landing page.
        url += "/?repo=" + quote(target_path, safe="/")
    # Importing the app here finds the client build; uvicorn reuses the module.
    from app.main import static_dir

    print(startup_info.banner(Path(target_path), source, url, static_dir), flush=True)
    if static_dir is None:
        print(startup_info.MISSING_CLIENT_WARNING, file=sys.stderr)
    print("Press Ctrl+C to stop.", flush=True)

    if not args.no_open:
        _open_browser_later(url)

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=port,
        reload=False,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {value}")
    return value


def _cwd_scope(root: Path, path_arg: str | None) -> str:
    """With no path argument, explain the folder you are in (inside the repo), not the whole repo."""
    cwd = Path(os.getcwd()).resolve()
    if path_arg is None and cwd != root and cwd.is_relative_to(root):
        return cwd.relative_to(root).as_posix()
    return "."


def _resolve_scope(root: Path, at: str) -> str:
    """``--at`` relative to the analyzed root (an absolute path inside it also works); keeps ``::symbol``
    and a ``:line`` with any name after it (a pasted "start at" value such as ``a.py:12 parse``)."""
    import re

    line_at = re.match(r"^([^:\s]+):(\d+)(?:\s.*)?$", at.strip())
    if line_at and "::" not in at:
        return f"{_resolve_scope(root, line_at[1])}:{line_at[2]}{at.strip()[line_at.end(2):]}"
    file, sep, symbol = at.partition("::")
    requested = root / file
    target = requested.resolve()
    if not target.is_relative_to(root):
        raise SystemExit(f"--at {at} is outside the analyzed path {root}")
    if not target.exists():
        raise SystemExit(f"--at {at} does not exist under the analyzed path {root}")
    # The scan lists file links under their own names. Check containment on the target first.
    if requested.is_symlink() and target.is_file():
        link = requested.parent.resolve() / requested.name
        if link.is_relative_to(root):
            target = link
    return f"{target.relative_to(root).as_posix() or '.'}{sep}{symbol}"


VIEW_PORT = 8765


def _journeys_view(root: Path, rel: str, port: int) -> str:
    """Where the Journeys view shows a map, and the command that serves it, so an agent need not read srcly's source."""
    url = f"http://127.0.0.1:{port}/?repo={quote(str(root), safe='/')}&view=journeys&jmap={quote(rel, safe='/')}"
    return f"View: {url}\n  serve it: srcly {shlex.quote(str(root))} --port {port}"


def _resolve_target_path(path: str | None, *, file_ok: bool = False) -> Path:
    """The folder a command reads. ``file_ok``: the command finds the folder from a file itself."""
    if path is None:
        target_path = Path(_find_repo_root(os.getcwd()))
    else:
        target_path = Path(path).resolve()

    if not target_path.exists():
        raise SystemExit(f"Path does not exist: {target_path}")
    if not file_ok and (message := file_root_message(target_path)):
        raise SystemExit(message)
    return target_path


def _headless_parser() -> argparse.ArgumentParser:
    """Every headless command. `srcly --help` and `srcly commands` list them from here."""
    parser = argparse.ArgumentParser(
        prog="srcly",
        description="Headless srcly analysis commands for agents and CI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser("scan", help="Write the raw analysis tree as JSON.")
    scan_parser.add_argument(
        "--activity-window",
        choices=list(activity.WINDOWS),
        default=activity.DEFAULT_WINDOW,
        help="Git history window for commit_count / churn_lines (default 90d).",
    )
    scan_parser.add_argument("path", nargs="?", help="Path to analyze. Defaults to the enclosing Git repo root.")
    scan_parser.add_argument("--out", default="codebase_mri.json", help="Output JSON file.")
    scan_parser.add_argument(
        "--verbose", action="store_true", help="Print per-file scan progress to stderr. Quiet by default."
    )
    scan_parser.add_argument(
        "--refresh", action="store_true", help="Rescan and rerun lint and type checks instead of reusing cached results."
    )
    scan_parser.add_argument("--format", choices=["json", "jsonl"], default="json", help="Output format. JSONL is reserved.")
    scan_parser.add_argument(
        "--include-source",
        choices=["false", "snippets", "none"],
        default="none",
        help="Reserved source inclusion mode. Full source is not emitted.",
    )

    report_parser = subparsers.add_parser("report", help="Write agent-ready report artifacts.")
    report_parser.add_argument(
        "--activity-window",
        choices=list(activity.WINDOWS),
        default=activity.DEFAULT_WINDOW,
        help="Git history window for commit_count / churn_lines (default 90d).",
    )
    report_parser.add_argument("path", nargs="?", help="Path to analyze. Defaults to the enclosing Git repo root.")
    report_parser.add_argument("--out", default=".srcly", help="Output artifact directory.")
    report_parser.add_argument(
        "--stdout",
        action="store_true",
        help="Emit one compact bundled JSON report to stdout instead of writing artifact files.",
    )
    report_parser.add_argument(
        "--refresh", action="store_true", help="Rescan and rerun lint and type checks instead of reusing cached results."
    )
    report_parser.add_argument("--limit", type=_positive_int, default=50, help="Maximum ranked findings to emit.")
    report_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print per-file scan progress to stderr. Reports are quiet by default.",
    )
    report_parser.add_argument(
        "--agent-compact",
        action="store_true",
        help="Expand compact agent artifacts from the default top 10 findings to the top 20.",
    )
    report_parser.add_argument(
        "--focus",
        action="append",
        default=None,
        help="Path prefix to promote in report ranking. May be repeated.",
    )
    report_parser.add_argument(
        "--deprioritize",
        action="append",
        default=None,
        help="Path prefix to lower in report ranking. May be repeated. Defaults include .agents and docs/idea.",
    )
    report_parser.add_argument(
        "--no-default-deprioritize",
        action="store_true",
        help="Disable default report deprioritization for agent docs, vendored, and generated-like paths.",
    )
    report_parser.add_argument(
        "--profile",
        choices=["general", "frontend", "backend", "typescript", "python", "docs"],
        default="general",
        help="Profile for the weighted findings queue.",
    )
    report_parser.add_argument(
        "--quadrant",
        choices=quadrants.PRESET_IDS,
        help="Also list members per quadrant of a named 2x2 preset (report.md section + quadrants.json).",
    )
    report_parser.add_argument(
        "--quadrant-cohort",
        choices=("file", "function", "component"),
        help="Point type for --quadrant. Defaults to the preset's first (files; components for component_weight).",
    )
    report_parser.add_argument(
        "--metric",
        choices=metric_catalog.RANKABLE_IDS,
        default=None,
        help="Metric for the Top Files / Top Functions tables and hotspots.json. Defaults to the profile's heaviest metric.",
    )
    report_parser.add_argument(
        "--format",
        choices=["markdown", "json", "both"],
        default="both",
        help="Artifact formats to write.",
    )
    report_parser.add_argument(
        "--fail-on",
        choices=["high", "medium", "none"],
        default="none",
        help="Exit non-zero if findings at this priority or higher are present.",
    )
    report_parser.add_argument(
        "--include-class",
        action="append",
        choices=[c for c in file_classes.CLASSES if c != "code"],
        default=[],
        help="Also rank this file class. May be repeated.",
    )
    report_parser.add_argument(
        "--dataflow",
        action="store_true",
        help=(
            "Also run the render-path report (needs Node 18+): the four render-path metrics, "
            "and dataflow.md with ranked work packets. Takes minutes on a big app."
        ),
    )
    report_parser.add_argument(
        "--dataflow-full",
        action="store_true",
        help="--dataflow, and write every work packet and row in dataflow.md (default: the first 3 of each list, 5 rows per list).",
    )
    report_parser.add_argument(
        "--no-dataflow",
        action="store_true",
        help=(
            "Skip the data-flow facts and implicit-state checks that report runs by default on a TypeScript project "
            "(Node 18+, about 5 s the first time, reused while the files match). Their metrics are then N/A."
        ),
    )
    report_parser.add_argument("--tree-depth", type=_positive_int, default=3, help="Maximum depth in tree.summary.json.")
    report_parser.add_argument("--tree-top", type=_positive_int, default=6, help="Maximum children per tree level.")
    report_parser.add_argument("--include-tree", action="store_true", help="Also write/include the full raw tree.json artifact.")
    report_parser.add_argument(
        "--include-dependencies",
        action="store_true",
        help="Also write/include the TS/TSX dependency graph artifact.",
    )

    hotspots_parser = subparsers.add_parser("hotspots", help="Print ranked hotspots.")
    hotspots_parser.add_argument(
        "--activity-window",
        choices=list(activity.WINDOWS),
        default=activity.DEFAULT_WINDOW,
        help="Git history window for commit_count / churn_lines (default 90d).",
    )
    hotspots_parser.add_argument("path", nargs="?", help="Path to analyze. Defaults to the enclosing Git repo root.")
    hotspots_parser.add_argument(
        "--metric",
        choices=metric_catalog.RANKABLE_IDS,
        default="complexity",
        help="Metric to rank by, worst first (the explorer's Hot Spots list).",
    )
    hotspots_parser.add_argument("--limit", type=_positive_int, default=25, help="Maximum hotspots to print.")
    hotspots_parser.add_argument(
        "--cohort",
        choices=["file", "function"],
        default="file",
        help="Rank files against files, or functions against functions.",
    )
    hotspots_parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Output format.")
    hotspots_parser.add_argument(
        "--verbose", action="store_true", help="Print per-file scan progress to stderr. Quiet by default."
    )

    explain_parser = subparsers.add_parser(
        "explain", help="Drill into one scope of the analysis: the repo, a folder, a file, or file::symbol."
    )
    explain_parser.add_argument(
        "--activity-window",
        choices=list(activity.WINDOWS),
        default=activity.DEFAULT_WINDOW,
        help="Git history window for commit_count / churn_lines (default 90d).",
    )
    explain_parser.add_argument("path", nargs="?", help="Path to analyze. Defaults to the enclosing Git repo root.")
    explain_parser.add_argument(
        "--at",
        "--file",
        dest="at",
        default=None,
        help="Folder, file, or file::symbol, relative to the analyzed path (default: the folder you are in).",
    )
    explain_parser.add_argument(
        "--capability",
        default=None,
        help="A capability ID from docs/capabilities/*.yaml: its promise, files, tests and top refactor targets.",
    )
    explain_parser.add_argument(
        "--packages",
        action="store_true",
        help="One row per package: entries mapped to source, test runner, check scripts, TypeScript, install.",
    )
    explain_parser.add_argument("--limit", type=_positive_int, default=10, help="Rows per table.")
    explain_parser.add_argument(
        "--profile",
        choices=["general", "frontend", "backend", "typescript", "python", "docs"],
        default="general",
        help="Profile behind the file scores.",
    )
    explain_parser.add_argument(
        "--refresh", action="store_true", help="Rescan and rerun lint and type checks instead of reusing cached results."
    )
    explain_parser.add_argument(
        "--include-class",
        action="append",
        choices=[c for c in file_classes.CLASSES if c != "code"],
        default=[],
        help="Also rank this file class. May be repeated.",
    )
    explain_parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Output format.")
    explain_parser.add_argument(
        "--verbose", action="store_true", help="Print per-file scan progress to stderr. Quiet by default."
    )

    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare two git refs: changed files, metric deltas, and dependency edges.",
    )
    compare_parser.add_argument(
        "base",
        nargs="?",
        default="merge-base",
        help=(
            "Base ref. Defaults to merge-base (of the default branch and HEAD). "
            "pr:<n> means that PR's merge-base with its own base branch."
        ),
    )
    compare_parser.add_argument(
        "head",
        nargs="?",
        default=None,
        help=(
            "Head ref. Defaults to WORKTREE (files on disk, including uncommitted edits), "
            "or to pr:<n> when the base is pr:<n>. pr:<n> means that PR's head commit (read via gh)."
        ),
    )
    compare_parser.add_argument("--repo", default=None, help="Path inside the git repo. Defaults to the cwd.")
    compare_parser.add_argument("--json", action="store_true", help="Print the compare payload as JSON.")
    compare_parser.add_argument("--out", default=None, help="Write the JSON payload to this file; the summary still prints.")
    compare_parser.add_argument(
        "--include-sides",
        action="store_true",
        help="Include both full trees and dependency graphs in the JSON.",
    )
    compare_parser.add_argument("--refresh", action="store_true", help="Rescan both sides instead of using the cache.")
    compare_parser.add_argument(
        "--dataflow",
        action="store_true",
        help=(
            "Also diff the data-flow metrics and list the data-flow changes of the changed functions: new and removed "
            "origin-to-end flows, effects, proof status (runs the data-flow engine on both sides; minutes on a big app). "
            "Writes dataflow-changes.json beside --out, else in .srcly/."
        ),
    )
    compare_parser.add_argument("--limit", type=_positive_int, default=40, help="Maximum files in the markdown summary.")

    changes_parser = subparsers.add_parser(
        "changes",
        help="Change Lens: the code chunks a branch or time window edited, with before → after complexity.",
    )
    changes_parser.add_argument("path", nargs="?", default=None, help="Folder to read. Defaults to the enclosing Git repo root.")
    changes_parser.add_argument(
        "--window",
        choices=["branch", "24h", "7d", "custom"],
        default=None,
        help="branch (default): this branch against its base. 24h, 7d: commits in that time. custom: use --base/--head or --since/--until.",
    )
    changes_parser.add_argument(
        "--mode",
        choices=["touched", "net"],
        default="touched",
        help="touched (default): every chunk a commit in the window changed. net: the base snapshot against the head.",
    )
    changes_parser.add_argument("--ref", default="HEAD", help="Branch or revision whose first-parent history is read. Defaults to HEAD.")
    changes_parser.add_argument("--base", default=None, help="Base revision of a custom window.")
    changes_parser.add_argument("--head", default=None, help="Head revision of a custom window. Defaults to --ref.")
    changes_parser.add_argument("--since", default=None, help="Start of a custom time window (ISO 8601).")
    changes_parser.add_argument("--until", default=None, help="End of a custom time window (ISO 8601). Defaults to now.")
    changes_parser.add_argument("--no-worktree", action="store_true", help="Leave staged and unstaged edits out.")
    changes_parser.add_argument("--json", action="store_true", help="Print the Change Lens payload as JSON.")

    fix_parser = subparsers.add_parser(
        "fix", help="Show, then apply, the safe mechanical fixes for srcly's own findings."
    )
    fix_parser.add_argument("path", nargs="?", help="Path to fix. Defaults to the enclosing Git repo root.")
    fix_parser.add_argument(
        "--rule",
        action="append",
        default=None,
        help="Only this rule's fixes. May be repeated. unreachable-file has no fix: srcly lists those files and never deletes one.",
    )
    fix_parser.add_argument("--write", action="store_true", help="Apply the fixes. Without it, print the diff.")
    fix_parser.add_argument(
        "--verify",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Apply the fixes in a scratch copy first, run each changed package's type-check script (its build when "
        "it publishes declarations, and its dependents' type checks), and keep only the fixes that "
        "add no error. On by default with --write; --no-verify writes every fix unchecked.",
    )

    findings_parser = subparsers.add_parser(
        "findings", help="Lint, type and srcly findings ranked by stakes (path:line rule message), with a count per rule."
    )
    findings_parser.add_argument("path", nargs="?", help="Folder to check. Defaults to the enclosing Git repo root.")
    findings_parser.add_argument(
        "--rule",
        action="append",
        default=None,
        help="Only this rule, such as duplicate-type or F401. May be repeated.",
    )
    findings_parser.add_argument("--format", choices=("md", "json"), default="md", help="md (default) or json.")
    findings_parser.add_argument(
        "--refresh", action="store_true", help="Rerun lint and type checks instead of reusing cached results."
    )
    findings_parser.add_argument("--summary", action="store_true", help="Print only the count per rule, not each finding.")
    findings_parser.add_argument(
        "--top", type=_positive_int, default=None,
        help="Only the first N findings to act on, ranked by stakes (bug, dead, style), then confidence, then file. "
        "Text default: 20, or every finding with --rule. JSON default: every finding.",
    )
    findings_parser.add_argument("--all", action="store_true", dest="every", help="Every finding, in rank order.")
    findings_parser.add_argument(
        "--starter", metavar="FILE:LINE", default=None,
        help="Print a property test to start from for one untested-property-target finding (file:line or file::name): "
        "Hypothesis for Python, fast-check for TypeScript and JavaScript. It runs the function only when srcly can account for "
        "every call; otherwise it is commented out, with the reason. Nothing is written.",
    )

    rules_parser = subparsers.add_parser(
        "rules", help="List srcly's rules and what each one finds; turn one off or on for this project (srcly.toml)."
    )
    rules_parser.add_argument(
        "words", nargs="*", metavar="[list|off|on] [rule ...] [path]",
        help="list (default), off or on, then rules such as await-in-loop, then a folder of the project.",
    )
    rules_parser.add_argument("--path", default=None, help="A folder of the project. Defaults to the enclosing Git repo root.")
    rules_parser.add_argument("--format", choices=("md", "json"), default="md", help="md (default) or json, for list.")

    state_parser = subparsers.add_parser(
        "state",
        help="Find implicit state machines in TypeScript (needs Node 18+): clusters, stuck busy flags, status fields.",
    )
    state_parser.add_argument("path", nargs="?", help="Folder to check. Defaults to the enclosing Git repo root.")
    state_parser.add_argument("--format", choices=("md", "json"), default="md", help="md (default) or json (the engine result).")
    state_parser.add_argument("--refresh", action="store_true", help="Run the checks again instead of reusing the saved result.")
    check_parser = subparsers.add_parser("check", help="Fail when a code file over the size budget grows.")
    check_parser.add_argument("path", nargs="?", help="Path to check. Defaults to the enclosing Git repo root.")
    check_parser.add_argument(
        "--ratchet", action="store_true", required=True, help="Compare file sizes with size_budget.json."
    )
    check_parser.add_argument(
        "--budget", default=None, help="The size_budget.json to compare with. Defaults to <path>/.srcly/size_budget.json."
    )

    refs_parser = subparsers.add_parser(
        "refs", help="List every declaration of a name and what references each one, from the symbol index."
    )
    refs_parser.add_argument("query", help="A name (every declaration with it), file#Qualified.name, or file::Qualified.name.")
    refs_parser.add_argument("path", nargs="?", help="Project folder. Defaults to the enclosing Git repo root.")
    refs_parser.add_argument("--format", choices=("md", "json"), default="md", help="md (default) or json.")
    refs_parser.add_argument("--limit", type=_positive_int, default=20, help="Referencing symbols shown per declaration (default 20).")
    refs_parser.add_argument("--no-tests", action="store_true", help="Leave references from test files out.")

    mutate_parser = subparsers.add_parser(
        "mutate",
        help="Run mutants of one function against its tests: srcly's one test run (docs/mutation.md).",
        description=(
            "Mutate one function's branches (negate, drop a guard, off-by-one, swap && and ||) in a scratch copy and "
            "run its tests on each. Survivors are leads: behavior no listed test checks. "
            "srcly picks the tests (srcly refs, or --tests); the command after -- names the runner (vitest, pytest, node --test or bun test) "
            "and its options only. --patch and --replace run mutants you write through the same checks; --replay "
            "runs one again by its ID. --undo asks another question: which edits of your change does no test notice? "
            "Example: srcly mutate --at src/lib/query.ts:compareKeys -- pnpm vitest run"
        ),
    )
    mutate_parser.add_argument("--at", action="append", help="<file>:<symbol> (or file::symbol), or <file>@<line> for the innermost function around that line; Outer.name or name@line for one of several. The file is relative to the current folder, else the Git root. Needed unless --in, --changed, --patch, --replace or --replay names the mutants. Repeat it to mutate several functions in one session.")
    mutate_parser.add_argument("--changed", action="store_true", help="Mutate every code function the diff changed under the current folder (srcly changes --mode net), in one session: one copy, one baseline, one control per function.")
    mutate_parser.add_argument("--in", dest="within", action="append", metavar="PATH", help="Mutate every function of this file or folder in one session, each with its own control, and list what it left out. Add --budget for a long one: the time is shared between the functions. Repeat it for more paths.")
    mutate_parser.add_argument("--whole-function", action="store_true", help="With a base: run every mutant of each function, not only those of the statements the change touches.")
    mutate_parser.add_argument("--undo", nargs="?", const=True, metavar="COMMIT", help="Put each edit of a change back to its old text, one at a time, and list the edits whose tests still pass. The change is the uncommitted one, --base's, or COMMIT's (whose files must be as it left them).")
    mutate_parser.add_argument("--budget", type=float, metavar="SECONDS", help="Start no new mutant this many seconds after the run began, and stop the tests with nothing changed if they haven't passed once by then; the time is shared between the functions, and the report says which mutants did not run. With --undo: time for the wider related tests that check each survivor (default 300; 0 runs none).")
    mutate_parser.add_argument("--max-functions", type=_positive_int, metavar="N", help="With --changed: only the N functions with mutants that the diff added the most lines to.")
    mutate_parser.add_argument("--patch", action="append", default=[], metavar="DIFF", help="A unified diff of one file: one mutant you wrote. Each hunk's old side must occur once in the file (its @@ line picks one of several). Repeat for more mutants, all in one file.")
    mutate_parser.add_argument("--replace", action="append", default=[], metavar="FILE:OLD::NEW", help="One mutant: OLD (exactly once in FILE) becomes NEW. FILE ends at the first ':', OLD at the next '::' that no third ':' follows (so 'if x:' reads as if x:::NEW); text holding '::' needs --patch. Repeat for more, all in one file.")
    mutate_parser.add_argument("--replay", metavar="ID", help="Run one recorded mutant again by its ID, from the folder it ran in, with its command and tests unless given.")
    mutate_parser.add_argument("--resume", nargs="?", const="last", metavar="RUN", help="Go on with a run that stopped, by the ID it printed (without one: this checkout's newest run), with its functions, command and tests. Its results are kept only when everything the tests can read is the same (files, packages, environment); else all of it runs again and the report names the change.")
    mutate_parser.add_argument("--hold-out", type=float, metavar="PERCENT", help="Set this percent of the mutants aside: they do not run, and the report gives only their number. The sample follows from the mutants' IDs, so it stays the same. Write tests from the report, then see with --held-out whether they catch what they were not written for.")
    mutate_parser.add_argument("--held-out", nargs="?", const="last", metavar="RUN", help="Run only the mutants that a run with --hold-out set aside, by its ID (without one: this checkout's newest such run), with its functions and command. Name new test files with --tests when that run did.")
    mutate_parser.add_argument("--against", nargs="?", const="last", metavar="RUN", help="Before and after: run the mutants of an earlier run again, by the ID its report ends with (without one: this checkout's newest run), with the tests as they are now, and count the newly caught, the ones that still survive, the ones no longer caught and the ones that cannot be compared. The earlier record stays as it is. Name new test files with --tests when that run named its own.")
    mutate_parser.add_argument("--receipt", metavar="FILE", help="Also write the JSON receipt (every field --format json prints) to FILE.")
    mutate_parser.add_argument("--tests", nargs="+", help="Test files to run. Default: the test files that import the file (srcly refs), else those of its callers one and then two hops up, until the control mutant dies. srcly picks the tests: the command must not.")
    mutate_parser.add_argument("--base", metavar="REF", help="The change's base (a branch or commit; srcly diffs from its merge base): srcly's own mutants run only on statements the change touches (--whole-function runs them all), and a kill by a test the change touched is claimed. With --changed, the diff whose functions run (to HEAD and the working tree); default: this branch against its base.")
    mutate_parser.add_argument("--cold", action="store_true", help="Run the command once per mutant; no warm Vitest or pytest worker.")
    mutate_parser.add_argument("--no-confirm", action="store_true", help="Leave out the cold runs, which give the verdict on each mutant that no test killed in memory: much faster when the tests are slow or the mutants many. Those mutants are listed as unconfirmed, or as in need of a cold run, and never as survived.")
    mutate_parser.add_argument("--confirm", nargs="?", const="last", metavar="RUN", help="Give the mutants that a run with --no-confirm left without a verdict their cold runs, by its ID (without one: this checkout's newest such run), with its command and tests. All of them, unless --top, --id or --needs-cold chooses. The verdicts go into that run's record.")
    mutate_parser.add_argument("--top", type=_positive_int, metavar="N", help="With --confirm: only the first N unconfirmed mutants, in the report's order (with --needs-cold: of those).")
    mutate_parser.add_argument("--id", dest="ids", action="append", metavar="ID", help="With --confirm: only this mutant. Repeat it for more.")
    mutate_parser.add_argument("--needs-cold", action="store_true", help="With --confirm: only the mutants that nothing in memory judged (refused, timed out, crashed).")
    mutate_parser.add_argument("--jobs", type=_positive_int, help="Mutants run at once by the warm pytest session, and cold runs at once (each in its own copy). Default: half the cores, at most 8.")
    mutate_parser.add_argument("--timeout", type=float, help="Seconds per mutant. Default: max(5, 10 x the unmutated run).")
    mutate_parser.add_argument("--limit", type=_positive_int, help="Run the control and the first N mutants only.")
    mutate_parser.add_argument("--probe", metavar="COMMAND", help="Show which survivors change what the code does: a command of yours, in quotes, that runs the code on many inputs and prints the results (--probe 'uv run python probe.py'). srcly runs it on clean code, where it must print the same each time, then once per survivor in a copy of the checkout, and compares standard output and the exit code. An edit of yours (--patch, --replace) shows its output before and after when a test catches it too. It runs for real: give it no side effects outside the checkout.")
    mutate_parser.add_argument("--probe-limit", type=_positive_int, metavar="N", help="With --probe: only the N survivors that are most useful to probe (leads first, one per statement before a second).")
    mutate_parser.add_argument("--probe-only", nargs="+", metavar="ID", help="With --probe: only the survivors with these IDs.")
    mutate_parser.add_argument("--judge", nargs=2, action="append", metavar=("ID", "VERDICT"), help="Remember what you decided about a survivor: matters, harmless or noise (forget takes it back), with --why. Runs nothing. Later reports show it, and list harmless and noise last, until the function's code changes. Repeat it for more survivors with the same reason.")
    mutate_parser.add_argument("--why", metavar="TEXT", help="With --judge: the reason, for the next reader.")
    mutate_parser.add_argument("--share", action="store_true", help="Keep this repository's judgments in .srcly/judgments.jsonl, which you can commit, and not in your own cache. Alone or with --judge.")
    mutate_parser.add_argument("--list", action="store_true", help="Print the mutants; run nothing. With --format json, each has the byte offsets, line and column of the text it changes and the ID --replay takes.")
    mutate_parser.add_argument("--format", choices=("md", "json"), default="md", help="md (default) or json (every mutant).")
    mutate_parser.add_argument("--", dest="_dashdash", metavar="COMMAND", help="The test runner and its options, with no test paths or filters; srcly appends the test files.")

    path_parser = subparsers.add_parser(
        "path",
        help="What an MCP tool or function calls, and the call chains a question is about.",
        description=(
            "Prints what an MCP tool (its quoted registered name, such as notes_create) or a function calls, "
            "nearest first, and with a question the call chains to the functions that best match its words. "
            "It only reads. For agents, add this line to the repo's AGENTS.md: "
            '"To answer a question about what an MCP tool does, first run `srcly path <tool name> \"<the question>\"`."'
        ),
    )
    path_parser.add_argument("name", help="A registered tool name (notes_create), a function name, or file#Qualified.name.")
    path_parser.add_argument("question", nargs="?", help="The question, in plain words. Ranks the chains to print.")
    path_parser.add_argument("path", nargs="?", help="Project folder. Defaults to the enclosing Git repo root.")
    path_parser.add_argument("--rows", type=_positive_int, default=None, help="Calls listed (default 15 with a question, 40 without).")

    cap_parser = subparsers.add_parser("capabilities", help="Lint and size the capabilities in docs/capabilities/*.yaml.")
    cap_sub = cap_parser.add_subparsers(dest="capabilities_command", required=True)
    cap_check = cap_sub.add_parser(
        "check",
        help="Fail on invalid area files, stale pointers, unclaimed new code or a built capability with no test.",
    )
    cap_check.add_argument("path", nargs="?", help="Repository root. Defaults to the enclosing Git repo root.")
    cap_check.add_argument(
        "--base", default="origin/main", help="Compare with the merge base of HEAD and this ref (default origin/main)."
    )
    cap_check.add_argument("--no-base", action="store_true", help="Skip the rules that compare with a base.")
    cap_check.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")
    cap_check.add_argument("--out", default=None, help="Write the output to this file instead of stdout.")
    cap_shape = cap_sub.add_parser(
        "shape",
        help="Label a change vertical, horizontal, local or mixed from the area × layer cells it touches (needs [layers] in srcly.toml).",
    )
    cap_shape.add_argument("path", nargs="?", help="Repository root. Defaults to the enclosing Git repo root.")
    cap_shape.add_argument(
        "--base", default="pr", help="A ref, or pr (merge base with the default branch, the default), commit (the head's parent) or week."
    )
    cap_shape.add_argument("--head", default=None, help="A ref to compare to. Defaults to the working tree.")
    cap_shape.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")
    cap_claim = cap_sub.add_parser(
        "claim",
        help="Append a folder's unclaimed code files (and a test folder's unlinked tests) to a capability as explicit paths, or one declaration (<file>::<name>) to its only: list.",
    )
    cap_claim.add_argument("id", help="The capability ID.")
    cap_claim.add_argument("folder", help="A folder (or file), from the repo root or the current folder; <file>::<name> claims one declaration through only:.")
    cap_claim.add_argument("--tests", default=None, help="Also link this folder's test files that no capability links.")
    cap_claim.add_argument("--path", default=None, help="Repository root. Defaults to the enclosing Git repo root.")
    cap_suggest = cap_sub.add_parser(
        "suggest",
        help="Propose an owner for each unclaimed code file from imports and co-change, as YAML to accept.",
    )
    cap_suggest.add_argument("path", nargs="?", help="Repository root. Defaults to the enclosing Git repo root.")
    cap_suggest.add_argument("--write", action="store_true", help="Accept every suggestion: append the paths to the area files.")
    cap_suggest.add_argument("--format", choices=("text", "json"), default="text", help="text (YAML to accept, default) or json.")

    cap_foot = cap_sub.add_parser(
        "footprint",
        help="Size a change by the code it depends on: the files, LOC, capabilities and tests that reference symbols or that capabilities claim.",
    )
    cap_foot.add_argument("path", nargs="?", help="Repository root. Defaults to the enclosing Git repo root.")
    cap_foot.add_argument("--symbols", default="", help="Comma-separated symbols: file::Name, file#Name or a bare name (every declaration with it).")
    cap_foot.add_argument("--capabilities", default="", help="Comma-separated capability IDs; each brings the code files it and its children claim.")
    cap_foot.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")

    describe_parser = subparsers.add_parser(
        "describe",
        help="Print a prompt pack of the claimed files that state no description, or store an agent's answers (--apply).",
    )
    describe_parser.add_argument("path", nargs="?", help="Repository root. Defaults to the enclosing Git repo root.")
    describe_parser.add_argument("--capability", default=None, help="Only this capability's and its children's files.")
    describe_parser.add_argument("--apply", default=None, metavar="ANSWERS_JSON", help="Store the summaries in this JSON file: [{path, hash, summary}].")
    describe_parser.add_argument("--out", default=None, help="Write the prompt pack to this file instead of stdout.")

    journeys_parser = subparsers.add_parser(
        "journeys",
        help="Read, check and stamp user flow maps (docs/journeys/*.yaml and map-shaped YAML under docs/).",
        description=(
            "User flow maps: an app's surfaces, the moves between them, and scenarios walked step by step with estimated "
            "odds. Read one with `show`, see what changed in its code with `diff`, fix what `check` reports, then `stamp` "
            "it as reviewed. Schema and authoring rules: docs/journeys/README.md."
        ),
    )
    journeys_sub = journeys_parser.add_subparsers(dest="journeys_command", required=True)
    for name, help_text in (
        ("show", "Print a map as text an agent can read in one call: scenarios with odds, what proposals need built, surfaces."),
        ("check", "List problems with the YAML that fixes each; fail when a linked file changed since the stamp, or on errors."),
        ("gestures", "List the gestures the code handles, what each writes and its `code:` link; with a map, mark the ones it lacks."),
        ("diff", "What changed in each linked file since the stamp: line counts, strings, map labels now gone, new files."),
        ("stamp", "Record each linked file's hash and the commit in <map>.lock.json, as reviewed now."),
        ("record", "Record a test result for one expectation, with the commit and the test file's hash, in <map>.results.json."),
        ("files", "Which maps and surfaces link each file (all files, or the ones named)."),
    ):
        jp = journeys_sub.add_parser(name, help=help_text, description=help_text)
        jp.add_argument("path", nargs="?", help="Repository root. Defaults to the enclosing Git repo root.")
        if name == "files":
            jp.add_argument("file", nargs="*", help="Repo-relative files to look up. Default: every linked file.")
            jp.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")
            continue
        jp.add_argument("--map", action="append", default=[], help="A map file, repo-relative (repeat it). Default: every map srcly finds.")
        if name in ("show", "check"):
            jp.add_argument("--port", type=int, default=VIEW_PORT, help=f"Port for the view URL it prints (default {VIEW_PORT}); start the view on it with `srcly <path> --port N`.")
        if name == "show":
            jp.add_argument("--scenario", default=None, help="Every step of one scenario: odds, what the person sees, why, adds, problems.")
            jp.add_argument("--surface", default=None, help="One surface: controls, files, moves in and out, the steps that stand on it.")
            jp.add_argument("--viewport", action="store_true", help="What is on screen together: findings, facts not said, routes, states and actions.")
            jp.add_argument("--route", nargs=2, metavar=("FROM", "TO"), default=None, help="The fewest moves between two surfaces, with each move's label.")
            jp.add_argument("--proposed", action="store_true", help="With --route: walk proposed moves and surfaces too.")
            jp.add_argument("--yaml", action="store_true", help="With --route: print the route as a path to paste under a scenario.")
            jp.add_argument("--proposal", default=None, help="Which proposal to read the map with: today, a proposal's id (a file in <map>/), or all (the default).")
            jp.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")
        if name == "gestures":
            jp.add_argument("--surface", default=None, help="With --map: one surface's files only.")
            jp.add_argument("--component", default=None, help="One component's gestures only.")
            jp.add_argument("--all", action="store_true", help="List hover, move, press, change and the rest too, not only clicks, keys and drags.")
            jp.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")
        if name == "check":
            jp.add_argument("--format", choices=("text", "json"), default="text", help="text (default) or json.")
            jp.add_argument("--strict", action="store_true", help="Fail on warnings too, not only errors and stale files.")
            jp.add_argument("--verbose", action="store_true", help="List hints, not only count them.")
        if name == "diff":
            jp.add_argument("--no-hunks", action="store_true", help="Leave out the diff lines; counts, strings and labels only.")
        if name == "record":
            jp.add_argument("--scenario", required=True, help="The scenario id.")
            jp.add_argument("--expect", type=int, required=True, help="Which expectation, counting from 1.")
            jp.add_argument("--result", choices=("pass", "fail"), required=True, help="What the expectation's test gave.")
        if name == "stamp":
            jp.add_argument("--reason", default=None, help="Why the map still holds when linked files changed and the map did not (kept in the lock).")

    _add_trace_parsers(subparsers)

    eval_parser = subparsers.add_parser(
        "eval", help="Replay stored hand labels (eval/labels) against this srcly's findings: precision per rule and repo."
    )
    eval_parser.add_argument("--labels", default=None, help="Labels folder. Defaults to eval/labels in the srcly checkout.")
    eval_parser.add_argument("--repo", action="append", default=[], metavar="NAME=PATH", help="Git checkout for a labelled repo. Default: ~/Projects/NAME. May be repeated.")
    eval_parser.add_argument("--format", choices=("md", "json"), default="md", help="md (default) or json.")
    eval_parser.add_argument("--write-baseline", action="store_true", help="Store this run's precision per rule as the baseline.")

    commands_parser = subparsers.add_parser("commands", help="List every command with its flags; --json for agents.")
    commands_parser.add_argument("--json", action="store_true", help="Each command, its help, its flags, and the install source.")
    return parser


def _run_headless(parser: argparse.ArgumentParser, argv: list[str]) -> None:
    # `srcly mutate ... -- <command>`: everything after the first `--` is the test command, never srcly's.
    command_words: list[str] = []
    if argv and argv[0] == "mutate" and "--" in argv:
        cut = argv.index("--")
        argv, command_words = argv[:cut], argv[cut + 1 :]
    args = parser.parse_args(argv)
    args.command_words = command_words
    try:
        _dispatch(args)
    except SystemExit as exc:
        # Every error names its command, like argparse's own ("srcly explain: error: ...").
        if isinstance(exc.code, str) and not exc.code.lower().startswith("srcly"):
            raise SystemExit(f"srcly {args.command}: {exc.code}") from None
        raise


def _run_journeys(args) -> None:
    from app.services import journeys, journeys_digest, journeys_drift, journeys_gestures, journeys_viewport

    root = _resolve_target_path(args.path)
    cmd = args.journeys_command
    if cmd == "files":
        index = journeys.file_index(root)
        picked = {f: index.get(f, []) for f in args.file} if args.file else index
        if args.format == "json":
            print(json.dumps(picked, indent=2))
            return
        for f, uses in sorted(picked.items()):
            print(f)
            if not uses:
                print("  no map links it")
            for u in uses:
                print(f"  {u['map']} · {u['surface_title']} ({u['surface']}) · {u['steps']} scenario steps · {u['state'] or 'not stamped'}")
        return
    if cmd == "gestures":
        try:
            m = journeys.load(root, args.map[0]) if args.map else None
            if args.surface and (m is None or args.surface not in {s["id"] for s in m["surfaces"]}):
                raise SystemExit(f"srcly journeys gestures: no surface {args.surface!r}; name a map with --map and one of its surfaces")
            found = journeys_gestures.listing(journeys_gestures.scan(root), m, args.surface, args.component, args.all)
        except (journeys.MapError, journeys_gestures.ScanFailed) as exc:
            raise SystemExit(f"srcly journeys gestures: {exc}")
        print(json.dumps(found, indent=2) if args.format == "json" else journeys_gestures.render_listing(found))
        return
    rels = args.map or journeys.find_maps(root)
    if not rels:
        print(f"No maps in {journeys.MAP_DIR} or elsewhere under docs/.")
        return
    try:
        if cmd == "record":
            if len(rels) != 1:
                raise SystemExit("srcly journeys record: name one map with --map")
            e = journeys.record(root, rels[0], args.scenario, args.expect, args.result)
            ev = e["evidence"]
            print(f"{rels[0]}: {args.scenario} expect {args.expect} ({e['test']}) {ev['result']} at {(ev.get('commit') or 'no commit')[:8]} → {journeys.results_path(rels[0])}" + (f"; reads as stale: {ev['why']}" if ev.get("why") else ""))
            return
        if cmd == "stamp":
            for rel in rels:
                m = journeys.stamp(root, rel, reason=args.reason)
                fr = m["freshness"]
                print(f"{rel}: stamped {len(fr['files'])} linked and cited files, {len(fr['proposals'])} proposals{' at ' + fr['commit'][:8] if fr.get('commit') else ''} → {fr['lock']}")
            return
        if cmd == "show":
            for i, rel in enumerate(rels):
                m = journeys.load(root, rel, proposal=args.proposal)
                if args.route:
                    render = journeys_digest.render_route_yaml if args.yaml else journeys_digest.render_route
                    print(render(m, args.route[0], args.route[1], args.proposed))
                elif args.format == "json":
                    print(journeys_digest.render_json(m, args.scenario, args.surface))
                elif args.scenario:
                    print(journeys_digest.render_scenario(m, args.scenario))
                elif args.surface:
                    print(journeys_digest.render_surface(m, args.surface))
                elif args.viewport:
                    print(("\n" if i else "") + journeys_viewport.render(m))
                else:
                    print(("\n" if i else "") + journeys_digest.render_map(m))
                    print(_journeys_view(root, rel, args.port))
            return
        if cmd == "diff":
            for i, rel in enumerate(rels):
                m = journeys.load(root, rel, with_hunks=not args.no_hunks)
                print(("\n" if i else "") + journeys_drift.render(m, m.get("drift")))
            return
    except (journeys.MapError, KeyError) as exc:
        print(str(exc).strip("'\""), file=sys.stderr)
        raise SystemExit(1)
    code = journeys.run_check(root, args.map, args.format, strict=args.strict, verbose=args.verbose)
    if args.format != "json":
        for rel in rels:
            print(_journeys_view(root, rel, args.port))
    raise SystemExit(code)


def _dispatch(args) -> None:
    if args.command == "commands":
        from app.services import commands

        parser = _headless_parser()
        print(commands.as_json(parser) if args.json else commands.listing(parser))
        return
    if args.command == "eval":
        from app.services.evaluate import command as evaluate

        raise SystemExit(evaluate.run(Path(args.labels) if args.labels else None, args.repo, args.format, args.write_baseline))
    if args.command in ("trace", "impact"):
        from app.services.dataflow import trace

        raise SystemExit(trace.run(args))
    if args.command == "fix":
        from app.services.findings import fixes

        print(fixes.run(_resolve_target_path(args.path), set(args.rule or ()), apply=args.write,
                        verify=args.write if args.verify is None else args.verify))
        return
    if args.command == "findings" and args.starter:
        from app.services.findings import property_starter

        print(property_starter.run(_resolve_target_path(args.path), args.starter))
        return
    if args.command == "findings":
        from app.services.findings import listing

        print(listing.run(
            _resolve_target_path(args.path), args.rule or (), args.format,
            refresh=args.refresh, summary=args.summary, top=args.top, every=args.every,
        ))
        return
    if args.command == "rules":
        from app.services.findings import rules

        print(rules.main(args.words, args.path, args.format, lambda path: _resolve_target_path(path, file_ok=True)))
        return
    if args.command == "state":
        from app.services.dataflow import state

        print(state.run(_resolve_target_path(args.path), args.format, refresh=args.refresh))
        return
    if args.command == "mutate":
        from app.services.mutate import command as mutate
        from app.services.mutate import judgments, probe

        if args.judge or args.share:
            raise SystemExit(judgments.record(args.judge or [], args.why, args.share, Path.cwd().resolve()))
        if args.why:
            raise SystemExit("srcly mutate: --why goes with --judge")
        raise SystemExit(mutate.run(
            args.at, args.command_words, tests=args.tests, cold=args.cold, timeout=args.timeout,
            limit=args.limit, fmt=args.format, list_only=args.list, patches=args.patch, replaces=args.replace,
            replay=args.replay, receipt=args.receipt, jobs=args.jobs, changed=args.changed, base=args.base,
            max_functions=args.max_functions, undo=args.undo, budget=args.budget, whole_function=args.whole_function,
            carry_on=args.resume, within=args.within, hold_out=args.hold_out, held_out=args.held_out,
            no_confirm=args.no_confirm, confirm_run=args.confirm, top=args.top, ids=args.ids, needs_cold=args.needs_cold,
            probing=probe.asked(args.probe, args.probe_limit, args.probe_only), compare=args.against,
        ))
    if args.command == "refs":
        from app.services.symbols import refs

        print(refs.run(_resolve_target_path(args.path), args.query, args.format, args.limit, tests=not args.no_tests))
        return
    if args.command == "path":
        from app.services.symbols import path as symbol_path

        question, folder = args.question, args.path
        # `srcly path notes_create ./app`: a path, not a one-word question that happens to name a folder.
        if question and not folder and (question in (".", "..") or "/" in question) and Path(question).is_dir():
            question, folder = None, question
        print(symbol_path.run(_resolve_target_path(folder), args.name, question, args.rows))
        return
    if args.command == "check":
        from app.services import size_budget

        root = _resolve_target_path(args.path)
        code, text = size_budget.check(root, Path(args.budget) if args.budget else root / ".srcly" / size_budget.FILE_NAME)
        print(text)
        raise SystemExit(code)

    if args.command == "capabilities":
        from app.services.capabilities import check as capabilities

        root = _resolve_target_path(args.path)
        if args.capabilities_command in ("claim", "suggest"):
            from app.services.capabilities import authoring

            if args.capabilities_command == "claim" and "::" in args.folder:
                if args.tests is not None:
                    raise SystemExit("--tests does not apply to <file>::<name>")
                file, name = args.folder.split("::", 1)
                print(authoring.claim_names(root, args.id, file, [name]))
            elif args.capabilities_command == "claim":
                print(authoring.claim(root, args.id, args.folder, args.tests))
            else:
                print(authoring.suggest(root, write=args.write, fmt=args.format))
            return
        if args.capabilities_command == "footprint":
            from app.services import footprint

            syms, caps = footprint.split(args.symbols), footprint.split(args.capabilities)
            if not syms and not caps:
                raise SystemExit("name at least one symbol (--symbols) or capability (--capabilities)")
            print(footprint.run(root, syms, caps, args.format))
            return
        if args.capabilities_command == "shape":
            from app.services.capabilities import lenses

            raise SystemExit(lenses.run_shape(root, args.base, args.head, args.format))
        if args.out:
            warn_if_not_ignored(Path(args.out))
        raise SystemExit(capabilities.run(root, None if args.no_base else args.base, args.format, args.out))

    if args.command == "journeys":
        from app.services.dataflow.engine import registry

        # A proposal's concepts may start the engine to bind names; this run's engine closes with it, as `srcly refs` does.
        try:
            _run_journeys(args)
        finally:
            registry.close_all()
        return

    if args.command == "describe":
        from app.services.capabilities import summaries

        raise SystemExit(summaries.run(_resolve_target_path(args.path), args.capability, args.apply, args.out))

    if args.command == "compare":
        _run_compare(args)
        return
    if args.command == "changes":
        _run_changes(args)
        return

    if args.command == "scan":
        if args.format != "json":
            raise SystemExit("--format jsonl is reserved and not implemented yet.")
        if args.include_source not in {"none", "false"}:
            raise SystemExit("--include-source snippets is reserved and not implemented yet.")
        target_path = _resolve_target_path(args.path)
        out_path = Path("-") if args.out == "-" else Path(args.out).resolve()
        if str(args.out) != "-":
            warn_if_not_ignored(out_path)
        reporting.write_scan(
            target_path, out_path, refresh=args.refresh, activity_window=args.activity_window, verbose=args.verbose
        )
        if str(args.out) != "-":
            print(f"Wrote srcly tree JSON to {out_path}")
        return

    if args.command == "report":
        if args.no_dataflow and (args.dataflow or args.dataflow_full):
            raise SystemExit("srcly report: --no-dataflow skips the data-flow engine; --dataflow needs it. Pass one.")
        target_path = _resolve_target_path(args.path)
        if args.stdout:
            payload = reporting.build_report_payload(
                target_path,
                profile=args.profile,
                metric=args.metric,
                limit=args.limit,
                refresh=args.refresh,
                tree_depth=args.tree_depth,
                tree_top=args.tree_top,
                include_tree=args.include_tree,
                include_dependencies=args.include_dependencies,
                focus_paths=args.focus,
                deprioritize_paths=_deprioritize_paths(args),
                agent_compact=args.agent_compact,
                verbose=args.verbose,
                output_format=args.format,
                activity_window=args.activity_window,
                quadrant=args.quadrant,
                quadrant_cohort=args.quadrant_cohort,
                include_classes=("code", *args.include_class),
                facts=not args.no_dataflow,
                dataflow=args.dataflow or args.dataflow_full,
                dataflow_full=args.dataflow_full,
            )
            # Static reference (metric schema, agent guide) and the findings_top prefix are artifacts,
            # not per-run evidence; `report --out` still writes them.
            bundle = {k: v for k, v in payload.items() if k not in ("metrics_schema", "agent_skill_markdown", "findings_top")}
            print(reporting._json_dumps(bundle))
        else:
            out_dir = Path(args.out).resolve()
            warn_if_not_ignored(out_dir, is_dir=True)
            output_format = "both" if args.fail_on != "none" and args.format == "markdown" else args.format
            payload = reporting.build_report_payload(
                target_path,
                profile=args.profile,
                metric=args.metric,
                limit=args.limit,
                output_format=output_format,
                refresh=args.refresh,
                tree_depth=args.tree_depth,
                tree_top=args.tree_top,
                include_tree=args.include_tree,
                include_dependencies=args.include_dependencies,
                focus_paths=args.focus,
                deprioritize_paths=_deprioritize_paths(args),
                agent_compact=args.agent_compact,
                verbose=args.verbose,
                activity_window=args.activity_window,
                quadrant=args.quadrant,
                quadrant_cohort=args.quadrant_cohort,
                include_classes=("code", *args.include_class),
                facts=not args.no_dataflow,
                dataflow=args.dataflow or args.dataflow_full,
                dataflow_full=args.dataflow_full,
            )
            written = reporting.write_artifacts(payload, out_dir, output_format=output_format)
            if args.verbose:
                print(f"Wrote srcly report artifacts to {out_dir}")
                for path in written.values():
                    print(f"- {path}")
            else:
                command = "srcly explain" + (f" {shlex.quote(args.path)}" if args.path else "")
                print(_format_quiet_report_summary(out_dir, written, payload, command=command))
        if args.fail_on != "none":
            if args.stdout:
                _enforce_fail_on_payload(payload["findings"], args.fail_on)
            else:
                _enforce_fail_on(out_dir / "findings.json", args.fail_on)
        return

    if args.command == "hotspots":
        target_path = _resolve_target_path(args.path)
        tree = reporting.scan_tree(
            target_path, activity_window=args.activity_window, verbose=args.verbose, reads=frozenset({args.metric})
        )
        result = reporting.rank_by_metric(tree, args.metric, cohort=args.cohort, root_path=target_path)
        result["ranked"] = result["ranked"][: args.limit]
        if args.format == "json":
            print(reporting._json_dumps(result))
        else:
            for item in result["ranked"]:
                location = item["path"]
                if item.get("start_line") and item.get("end_line"):
                    location = f"{location}:{item['start_line']}-{item['end_line']}"
                where = f" in {item['witness']['name']} (line {item['witness']['start_line']})" if item["witness"] else ""
                print(f"{item['rank']}. {item['value']} {item['unit']} {location}{where}")
            if not result["ranked"]:
                print(f"No {args.cohort}s measure {args.metric}.")
            if result["na_count"]:
                print(f"({result['na_count']} N/A for {args.metric}, not ranked)")
        return

    if args.command == "explain":
        target_path = _resolve_target_path(args.path, file_ok=args.packages).resolve()
        if args.packages:
            from app.services import packages
            from app.services.analysis import find_repo_root

            if args.capability or args.at:
                raise SystemExit("srcly explain: --packages lists the whole repository; leave out --at and --capability.")
            repo = find_repo_root(target_path if target_path.is_dir() else target_path.parent)
            found = packages.find_packages(target_path, repo)
            print(json.dumps(packages.as_json(found, repo), indent=2) if args.format == "json" else packages.render(found), end="")
            return
        if args.capability:
            if args.at:
                raise SystemExit("srcly explain: --capability and --at name two scopes; pass one.")
            _explain_capability(args, target_path)
            return
        at = _resolve_scope(target_path, args.at or _cwd_scope(target_path, args.path))
        tree = reporting.scan_tree(
            target_path, activity_window=args.activity_window, verbose=args.verbose, refresh=args.refresh
        )
        classes = ("code", *args.include_class)
        ranked = reporting.rank_nodes(
            tree, profile=args.profile, cohort="file", root_path=target_path, classes=classes
        )
        try:
            payload = scopes.explain(
                tree, target_path, at, {item["path"]: item for item in ranked}, limit=args.limit, classes=classes
            )
        except LookupError as exc:
            raise SystemExit(str(exc)) from None
        if args.format == "json":
            print(reporting._json_dumps(payload))
        else:
            command = "srcly explain" + (f" {shlex.quote(args.path)}" if args.path else "")
            print(scopes.render_markdown(payload, command=command), end="")
        return


def _explain_capability(args, target_path: Path) -> None:
    from app.services.capabilities import facts

    tree = reporting.scan_tree(
        target_path, activity_window=args.activity_window, verbose=args.verbose, refresh=args.refresh
    )
    ranked = reporting.rank_nodes(
        tree, profile=args.profile, cohort="file", root_path=target_path, classes=("code", *args.include_class)
    )
    try:
        payload = facts.explain(target_path, args.capability, ranked, scopes.brief)
    except LookupError as exc:
        raise SystemExit(str(exc)) from None
    payload["analysis"] = scopes.provenance(tree, target_path)
    if args.format == "json":
        print(reporting._json_dumps(payload))
    else:
        command = "srcly explain" + (f" {shlex.quote(args.path)}" if args.path else "")
        payload["analysis_line"] = scopes.provenance_line(payload["analysis"])
        print(facts.render_explain(payload, command=command), end="")


def _add_trace_parsers(subparsers) -> None:
    """``srcly trace`` and ``srcly impact``: the data-flow engine from the terminal (``services/dataflow/trace.py``)."""
    for name, help_text in (
        ("trace", "Trace a value: where it comes from, where it goes, what stops the proof. --effects: what a function touches."),
        ("impact", "What a change to a function, field or prop affects, from proven facts only."),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("target", help="path[:line[:col]] of a TypeScript, TSX, JavaScript or Python file.")
        sub.add_argument("--symbol", help="The name to anchor at (function, component, variable, parameter, field, export).")
        sub.add_argument("--format", choices=("md", "json"), default="md", help="md (compact, default) or json (the full engine result).")
        sub.add_argument("--root", help="The project folder. Defaults to the nearest folder above the file with a project file.")
        sub.add_argument("--limit", type=_positive_int, default=12, help="Maximum rows per list, ranked; the rest are counted (default 12).")
        sub.add_argument("--all", action="store_true", dest="every", help="Every row of every list.")
        if name == "trace":
            sub.add_argument("--direction", choices=("back", "forward", "both"), default="both", help="back, forward or both (default).")
            sub.add_argument("--depth", type=_positive_int, default=None, help="Hide origins, ends and stops more than N hops from the anchor.")
            sub.add_argument("--effects", action="store_true", help="The function-effects view: reads, writes, calls, pure or not.")
            sub.add_argument("--impact", action="store_true", help="Same as `srcly impact`.")


def _run_compare(args) -> None:
    from app.services.compare.git_refs import PR_REF, WORKTREE, GitError
    from app.services.compare.service import build_compare, render_markdown

    repo_path = Path(args.repo).resolve() if args.repo else Path(os.getcwd())
    # `srcly compare pr:42` alone means the whole PR.
    head = args.head or (args.base if PR_REF.match(args.base) else WORKTREE)
    try:
        payload = build_compare(
            repo_path,
            args.base,
            head,
            include_sides=args.include_sides,
            force=args.refresh,
            dataflow=args.dataflow,
            capabilities=True,
            on_phase=lambda phase: print(f"srcly compare: {phase}", file=sys.stderr, flush=True),
        )
    except GitError as exc:
        raise SystemExit(str(exc)) from exc
    timings = payload.get("timings", {})
    for group in ("phases", "base", "head"):
        steps = timings.get(group) or {}
        if steps:
            text = ", ".join(f"{name} {seconds:.2f}s" for name, seconds in steps.items())
            print(f"srcly compare: {group} timings: {text}", file=sys.stderr, flush=True)
    if args.out:
        out_path = Path(args.out).resolve()
        warn_if_not_ignored(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(reporting._json_dumps(payload), encoding="utf-8")
        print(f"Wrote compare payload to {out_path}", file=sys.stderr)
    if payload.get("dataflowChanges"):
        from app.services.compare.dataflow_changes import default_json_path

        changes_path = default_json_path(args.out)
        changes_path.parent.mkdir(parents=True, exist_ok=True)
        changes_path.write_text(reporting._json_dumps(payload["dataflowChanges"]), encoding="utf-8")
        print(f"Wrote data-flow changes to {changes_path}", file=sys.stderr)
    if args.json:
        print(reporting._json_dumps(payload))
    else:  # --out writes the file and the summary still prints (#759)
        print(render_markdown(payload, limit=args.limit), end="")


def _run_changes(args) -> None:
    from app.services.changelens import service
    from app.services.changelens.window import LensError, Params

    custom = any((args.base, args.head, args.since, args.until))
    params = Params(
        window=args.window or ("custom" if custom else "branch"),
        mode=args.mode,
        ref=args.ref,
        base=args.base,
        head=args.head,
        since=args.since,
        until=args.until,
        worktree=False if args.no_worktree else None,
    )
    try:
        payload = service.build_payload(_resolve_target_path(args.path, file_ok=True), params, capabilities=True)
    except LensError as exc:
        raise SystemExit(str(exc)) from exc
    print(reporting._json_dumps(payload) if args.json else service.render_markdown(payload), end="" if args.json else "\n")


def _deprioritize_paths(args) -> tuple[str, ...]:
    if args.no_default_deprioritize:
        return tuple(args.deprioritize or ())
    return tuple(reporting.DEFAULT_DEPRIORITIZED_PATHS) + tuple(args.deprioritize or ())


# Findings printed by a quiet `report`: enough to pick a first `explain --at` without opening an artifact.
REPORT_PRINTED_FINDINGS = 5


def _format_quiet_report_summary(
    out_dir: Path, written: dict[str, Path], payload: dict, *, command: str = "srcly explain"
) -> str:
    from app.services import scopes

    names = ", ".join(path.name for path in written.values())
    read_first = written.get("report") or written["findings_top"]
    lines = [f"Wrote {len(written)} srcly artifacts to {out_dir}: {names}", f"Read first: {read_first}"]
    findings = payload["findings"]["findings"]
    top = [f for f in findings if f["priority"] in ("high", "medium")][:REPORT_PRINTED_FINDINGS]
    if top:
        lines += ["", f"Top findings ({len(top)} of {len(findings)}):", ""]
        lines += [f"- {f['priority']} {f['score']} `{f['path']}`: {f['reason']}. Start at `{scopes.start_at(f)}`" for f in top]
    elif findings:
        lines += ["", f"No high or medium findings; {len(findings)} low ones in findings.json."]
    else:
        lines += ["", "No findings: no code files were ranked."]
    analysis = payload["manifest"].get("analysis")
    if analysis:
        lines += ["", scopes.provenance_line(analysis)]
    if top:
        lines += ["", f"Next: `{command} --at {shlex.quote(top[0]['path'])}`"]
    return "\n".join(lines)


def _enforce_fail_on(findings_path: Path, fail_on: str) -> None:
    import json

    data = json.loads(findings_path.read_text(encoding="utf-8"))
    _enforce_fail_on_payload(data, fail_on)


def _enforce_fail_on_payload(data: dict, fail_on: str) -> None:
    priorities = {"high": 2, "medium": 1, "low": 0}
    threshold = priorities[fail_on]
    offenders = [
        finding
        for finding in data.get("findings", [])
        if priorities.get(finding.get("priority", "low"), 0) >= threshold
    ]
    if offenders:
        raise SystemExit(f"srcly found {len(offenders)} findings at priority {fail_on} or higher.")


if __name__ == "__main__":
    main()
