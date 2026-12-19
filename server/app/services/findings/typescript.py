"""TypeScript: the project's own ``tsc`` and ``eslint``, when it has them.

A tool runs only when both its binary (``node_modules/.bin/<tool>`` at or
above the config) and its config exist. srcly never installs or configures
them. srcly's built-in rules (``builtin_ts.py``) run beside them.
"""

from __future__ import annotations

import functools
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Optional

from app.services.findings.model import Finding, rel_label
from app.services.findings.tools import SkippedTool, Tool, ToolFailed, find_up, find_within, first_line, run_process, timeout_for

TS_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts")
ESLINT_EXTENSIONS = TS_EXTENSIONS + (".js", ".jsx", ".mjs", ".cjs")
ESLINT_CONFIGS = frozenset({
    "eslint.config.js", "eslint.config.mjs", "eslint.config.cjs",
    "eslint.config.ts", "eslint.config.mts", "eslint.config.cts",
    ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml",
})
# Bounded so a monorepo with dozens of packages can't queue an hour of tsc.
MAX_TSC_PROJECTS = 6
MAX_ESLINT_PROJECTS = 3


# -- tsconfig ----------------------------------------------------------------

_JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.S)
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def read_jsonc(path: Path) -> dict[str, Any]:
    """tsconfig files allow comments and trailing commas."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    text = _JSONC_TOKEN.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", text)
    text = _TRAILING_COMMA.sub(r"\1", text)
    data = json.loads(text or "{}")
    return data if isinstance(data, dict) else {}


def _reference_config(base: Path, ref: str) -> Path:
    target = (base / ref).resolve()
    return target / "tsconfig.json" if target.is_dir() or not target.suffix else target


def expand_solution(config: Path, depth: int = 0) -> list[Path]:
    """
    A "solution" tsconfig (``"files": []`` plus ``references``, as Vite and
    Nx write them) checks nothing itself; check each referenced project.
    """
    try:
        data = read_jsonc(config)
    except (OSError, ValueError):
        return [config]
    refs = data.get("references") or []
    is_solution = data.get("files") == [] and not data.get("include") and refs
    if not is_solution or depth > 2:
        return [config]
    out: list[Path] = []
    for ref in refs:
        if isinstance(ref, dict) and isinstance(ref.get("path"), str):
            target = _reference_config(config.parent, ref["path"])
            if target.exists():
                out.extend(expand_solution(target, depth + 1))
    return out


def tsconfigs(root: Path, stop: Optional[Path]) -> list[Path]:
    """tsconfig.json files under ``root`` or, failing that, the nearest above it; solutions expanded."""
    found = find_within(root, frozenset({"tsconfig.json"}))
    if not found:
        start = root if root.is_dir() else root.parent
        nearest = find_up(start, "tsconfig.json", stop)
        found = [nearest] if nearest else []
    out: list[Path] = []
    for config in found:
        for project in expand_solution(config):
            if project not in out:
                out.append(project)
    return out


# -- tsc ---------------------------------------------------------------------

_TSC_DIAG = re.compile(r"^(?P<file>.+?)\((?P<line>\d+),(?P<col>\d+)\): (?P<sev>error|warning|message) (?P<code>TS\d+): (?P<msg>.*)$")
_TSC_GLOBAL = re.compile(r"^(?P<sev>error|warning) (?P<code>TS\d+): (?P<msg>.*)$")


def parse_tsc(stdout: str, cwd: Path, tool_id: str) -> tuple[list[Finding], list[str], list[str]]:
    """``tsc --pretty false --listFiles`` output → (findings, listed files, global errors)."""
    findings: list[Finding] = []
    files: list[str] = []
    global_errors: list[str] = []
    last: Optional[Finding] = None
    for raw in stdout.splitlines():
        if not raw.strip():
            continue
        if raw[:1].isspace():
            # Continuation of a multi-line message ("  Type 'x' is missing ...").
            if last is not None:
                last.message += "\n" + raw.strip()
            continue
        match = _TSC_DIAG.match(raw)
        if match:
            line = int(match["line"])
            last = Finding(
                path=os.path.realpath(os.path.join(cwd, match["file"])),
                line=line,
                end_line=line,
                column=int(match["col"]),
                rule=match["code"],
                message=match["msg"],
                severity="error" if match["sev"] == "error" else "warning",
                tool=tool_id,
            )
            findings.append(last)
            continue
        last = None
        match = _TSC_GLOBAL.match(raw)
        if match:
            global_errors.append(f"{match['code']}: {match['msg']}")
        elif os.path.isabs(raw.strip()):
            files.append(os.path.realpath(raw.strip()))
    return findings, files, global_errors


# The resolved TypeScript does not know an option (TS5023, TS5025) or an option's value (TS6046).
UNKNOWN_OPTION_CODES = frozenset({"TS5023", "TS5025", "TS6046"})
_UNKNOWN_OPTION = re.compile(r"Unknown compiler option '([^']+)'")
_BAD_VALUE = re.compile(r"Argument for '--([^']+)' option must be")
# Prints each compiler option of a TypeScript, with the values it takes when it takes a fixed set.
_OPTIONS_JS = """
const ts = require(process.argv[1]);
const values = (t) => (t instanceof Map ? [...t.keys()] : null);
const out = {};
for (const o of ts.optionDeclarations) out[o.name.toLowerCase()] = values(o.type) ?? (o.element ? values(o.element.type) : null);
console.log(JSON.stringify({ version: ts.version, options: out }));
"""


@functools.lru_cache(maxsize=1)
def _shipped_typescript() -> Optional[Path]:
    """The ``typescript.js`` srcly ships with its engine (the wheel's bundle, else a checkout's), or None."""
    from importlib import resources

    from app.services.dataflow.availability import ENGINE_DIR

    candidates = [ENGINE_DIR / "node_modules" / "typescript" / "lib" / "typescript.js"]
    try:
        candidates.insert(0, Path(os.fspath(resources.files("app") / "engine" / "node_modules" / "typescript" / "lib" / "typescript.js")))
    except (ModuleNotFoundError, TypeError):
        pass
    return next((c for c in candidates if c.is_file()), None)


@functools.lru_cache(maxsize=1)
def diagnostic_codes() -> Optional[frozenset[str]]:
    """Every ``TS<n>`` code srcly's TypeScript can report (its ``diag(<n>, …)`` table), or None without that TypeScript."""
    script = _shipped_typescript()
    try:
        text = script.read_text(encoding="utf-8", errors="replace") if script else ""
    except OSError:
        return None
    codes = frozenset(f"TS{n}" for n in re.findall(r"\bdiag\((\d+),", text))
    return codes or None


def srcly_options() -> Optional[tuple[str, dict[str, Optional[list[str]]]]]:
    """
    (version, option → the values it takes, or None for any value) of the TypeScript that srcly ships with its
    engine; None without Node or that TypeScript. It stands in for a newer checker (``tsgo``) that srcly
    cannot ask: an option it knows may be newer than the package's TypeScript; one it does not know is a typo.
    """
    from app.services.dataflow.availability import locate_node

    node = locate_node()
    script = _shipped_typescript()
    if node is None or script is None:
        return None
    try:
        out = subprocess.run([node, "-e", _OPTIONS_JS, str(script)], capture_output=True, text=True, timeout=30, check=True)
        data = json.loads(out.stdout)
        return str(data["version"]), dict(data["options"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def _newer_option(f: Finding) -> Optional[str]:
    """
    For a TS5023, TS5025 or TS6046 finding in a tsconfig: None when the option (and value) is one srcly's newer
    TypeScript knows, so the package's own checker may know it too; else a note that keeps it (a typo).
    """
    known = srcly_options()
    if known is None:
        return "srcly cannot tell a newer option from a typo here: no Node or bundled TypeScript to ask"
    version, options = known
    name = _UNKNOWN_OPTION.search(f.message) or _BAD_VALUE.search(f.message)
    if name is None:
        return f"TypeScript {version}, newer than the package's, does not know it either"
    option = name.group(1).lower()
    if option not in options:
        return f"TypeScript {version}, newer than the package's, does not know `{name.group(1)}` either: check the spelling"
    if f.rule != "TS6046":
        return None
    try:
        line = Path(f.path).read_text(encoding="utf-8", errors="replace").splitlines()[f.line - 1]
    except (OSError, IndexError):
        return None
    value = re.match(r"\s*[\"']([^\"']*)", line[f.column - 1 :])
    allowed = options[option]
    if value is None or allowed is None or value.group(1).lower() in allowed:
        return None
    return f"TypeScript {version}, newer than the package's, does not take `{value.group(1)}` for `{name.group(1)}` either: check the spelling"


def package_gate(config: Path, stop: Optional[Path]) -> tuple[str, bool]:
    """
    What the package that holds ``config`` says about checking it: (why it is
    skipped, empty when it is not; whether its config may name options the
    resolved TypeScript does not know, because it checks with ``tsgo`` or a
    newer TypeScript). A config in no package is checked as before.
    """
    from app.services import packages
    from app.services.analysis import find_repo_root

    repo = stop or find_repo_root(config.parent)
    pkg = packages.owner(packages.find_packages(config, repo), config.parent, repo)
    if pkg is None:
        return "", False
    if not pkg.is_installed:
        where = "the root package" if pkg.path == "." else pkg.path
        shown = ", ".join(pkg.missing[:3]) + (", ..." if len(pkg.missing) > 3 else "")
        return f"skipped: not installed ({where} has no node_modules; {len(pkg.missing)} dependencies missing: {shown})", False
    return "", pkg.knows_newer_options()


class TscTool(Tool):
    def __init__(self, root: Path, config: Path, binary: Path, label_base: Path, newer_options: bool = False) -> None:
        name = rel_label(config, label_base)
        super().__init__(
            id=f"tsc:{name}",
            tool="tsc",
            label=f"tsc ({name})",
            source="project",
            root=root,
            extensions=TS_EXTENSIONS,
            timeout=timeout_for("tsc"),
            signature_paths=(binary, config),
        )
        self.config = config
        self.binary = binary
        self.newer_options = newer_options

    def signature(self) -> str:
        return f"{super().signature()}|newer_options={self.newer_options}"

    def check(self):
        cwd = self.config.parent
        cmd = [str(self.binary), "--noEmit", "--pretty", "false", "--listFiles", "-p", str(self.config)]
        out = run_process(cmd, cwd, self.timeout)
        findings, listed, global_errors = parse_tsc(out.stdout, cwd, self.id)
        if self.newer_options:
            # tsc checks the files without the option. The package's own checker may know it: hide it when srcly's
            # newer TypeScript knows it too; a name that one does not know either is a typo, kept with a note.
            kept = []
            for f in findings:
                if f.rule in UNKNOWN_OPTION_CODES and f.path.endswith(".json"):
                    note = _newer_option(f)
                    if note is None:
                        continue
                    f.message = f"{f.message} ({note})"
                kept.append(f)
            findings = kept
            global_errors = [e for e in global_errors if e.split(":", 1)[0] not in UNKNOWN_OPTION_CODES]
        if out.returncode not in (0, 1, 2) or (not listed and (global_errors or out.returncode)):
            detail = global_errors[0] if global_errors else first_line(out.stderr or out.stdout)
            raise ToolFailed(detail or f"exit code {out.returncode}")
        scope = str(self.root)
        files = [f for f in listed if f.startswith(scope) and f"{os.sep}node_modules{os.sep}" not in f]
        # A project error (a `files` entry that is missing, an unknown option) while tsc still checked files: a finding
        # on the tsconfig, so its count is not a clean 0.
        for error in global_errors:
            code, _, message = error.partition(": ")
            findings.append(Finding(path=str(self.config.resolve()), line=1, end_line=1, column=1, rule=code, message=message, severity="error", tool=self.id))
        return [f for f in findings if f.path.startswith(scope)], files


# -- eslint ------------------------------------------------------------------


_ESLINT_ALL_IGNORED = re.compile(r"\ball of the files matching\s+the glob pattern [^\r\n]+ are ignored\.")


def eslint_configs(root: Path, stop: Optional[Path]) -> list[Path]:
    found = find_within(root, ESLINT_CONFIGS)
    if not found:
        start = root if root.is_dir() else root.parent
        for current in [start, *start.parents]:
            hits = sorted(current / name for name in ESLINT_CONFIGS if (current / name).exists())
            if hits:
                found = hits[:1]
                break
            if stop is not None and current == stop.resolve():
                break
    # One run per project. A legacy config nested under another config's folder
    # is part of that project, since legacy configs cascade. A nested flat config
    # is its own project: ESLint uses the flat config nearest to each file (#491).
    dirs: list[Path] = []
    out: list[Path] = []
    for config in sorted(found, key=lambda p: len(p.parts)):
        if any(config.parent == d for d in dirs):
            continue
        if not is_flat(config) and any(d in config.parents for d in dirs):
            continue
        dirs.append(config.parent)
        out.append(config)
    return out


def is_flat(config: Path) -> bool:
    return config.name.startswith("eslint.config.")


def nested_flat(config: Path, configs: list[Path]) -> list[Path]:
    """Folders under ``config``'s folder that a nested flat config owns: their files are not ``config``'s."""
    return sorted(c.parent for c in configs if is_flat(c) and config.parent in c.parent.parents)


def parse_eslint(stdout: str, tool_id: str) -> tuple[list[Finding], list[str], dict[str, str]]:
    """ESLint's JSON → (findings, files it linted, files it could not parse → why)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ToolFailed(f"unreadable JSON output ({exc.msg})") from exc
    if not isinstance(data, list):
        raise ToolFailed("unexpected JSON output")
    findings: list[Finding] = []
    files: list[str] = []
    unread: dict[str, str] = {}
    for entry in data:
        path = os.path.realpath(entry.get("filePath", ""))
        files.append(path)
        for msg in entry.get("messages") or []:
            if msg.get("fatal"):
                # No rule ran on a file ESLint could not parse: its rules' counts there are not 0.
                unread.setdefault(path, f"parse error at line {int(msg.get('line') or 1)}")
            line = int(msg.get("line") or 1)
            findings.append(
                Finding(
                    path=path,
                    line=line,
                    end_line=max(line, int(msg.get("endLine") or line)),
                    column=int(msg.get("column") or 1),
                    rule=msg.get("ruleId") or ("parse" if msg.get("fatal") else "eslint"),
                    message=msg.get("message", ""),
                    severity="error" if msg.get("severity") == 2 or msg.get("fatal") else "warning",
                    tool=tool_id,
                )
            )
    return findings, files, unread


# A relative path written in a config: `import x from "./rules/a.js"`, `require("../base.cjs")`, `extends: "./base.json"`.
_RELATIVE = re.compile(r"""["'`](\.{1,2}/[^"'`\s]+)["'`]""")
_MODULE_SUFFIXES = ("", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", "/index.js", "/index.mjs", "/index.cjs", "/index.ts")
# Files a package manager rewrites on each install: a plugin upgrade under node_modules changes one of them.
INSTALL_MARKERS = (".modules.yaml", ".package-lock.json", ".yarn-integrity", ".yarn-state.yml")


def note_config_inputs(config: Path) -> None:
    """
    Stamp what an ESLint run reads beyond its binary and config (#492), for a cached result to check: each
    local file the config names, followed through the files they name, its ignore file, and the install
    markers of the ``node_modules`` its plugins come from. A named path that does not exist is stamped
    too, so creating it is a change. Stamped before ESLint reads them.
    """
    from app.services import inputs

    if inputs.reads.get() is None:
        return
    seen: set[Path] = set()
    todo = [config]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        inputs.note(path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for rel in _RELATIVE.findall(text):
            base = (path.parent / rel).resolve()
            found = next((Path(f"{base}{s}") for s in _MODULE_SUFFIXES if Path(f"{base}{s}").is_file()), None)
            if found is None:
                inputs.note(base)
            elif "node_modules" not in found.parts and found.suffix in (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", ""):
                todo.append(found)
    inputs.note(config.parent / ".eslintignore")
    for folder in (config.parent, *config.parent.parents):
        if (folder / "node_modules").is_dir():
            for marker in INSTALL_MARKERS:
                inputs.note(folder / "node_modules" / marker)
            break


class EslintTool(Tool):
    def __init__(self, root: Path, config: Path, binary: Path, label_base: Path, nested: tuple[Path, ...] = ()) -> None:
        name = rel_label(config, label_base)
        super().__init__(
            id=f"eslint:{name}",
            tool="eslint",
            label=f"eslint ({name})",
            source="project",
            root=root,
            extensions=ESLINT_EXTENSIONS,
            timeout=timeout_for("eslint"),
            signature_paths=(binary, config),
        )
        self.config = config
        self.binary = binary
        self.nested = nested

    def check(self):
        cwd = self.config.parent
        target = str(self.root) if self.root != cwd and cwd in self.root.parents else "."
        note_config_inputs(self.config)
        skip = [arg for d in self.nested for arg in ("--ignore-pattern", f"{d.relative_to(cwd).as_posix()}/**")]
        out = run_process([str(self.binary), "--format", "json", *skip, target], cwd, self.timeout)
        if out.returncode not in (0, 1):
            # ESLint's generic banner precedes the real error, which can contain
            # absolute paths. Only return fixed summaries to the Findings UI.
            if any(_ESLINT_ALL_IGNORED.search(stream) for stream in (out.stderr, out.stdout)):
                raise ToolFailed("all selected files are ignored; check ignore and file patterns in the ESLint config")
            raise ToolFailed(f"exit code {out.returncode}; run ESLint directly for details")
        findings, files, unread = parse_eslint(out.stdout or "[]", self.id)
        scope = str(self.root)
        nested = tuple(str(d) + os.sep for d in self.nested)
        mine = lambda path: path.startswith(scope) and not path.startswith(nested)  # noqa: E731
        self.unread = {p: why for p, why in unread.items() if mine(p)}
        return [f for f in findings if mine(f.path)], [f for f in files if mine(f)]


# -- planning ----------------------------------------------------------------


def _configured(root: Path, stop: Optional[Path]) -> list[tuple[str, Path, Optional[Path], str, str, bool]]:
    """
    Every tsc and eslint config: (tool, config, binary, why it is not run,
    empty when it is; why its package skips it, empty when it does not;
    whether tsc may meet options it does not know). A tsc config in a package
    whose dependencies are not installed is skipped, and does not take one of
    the limited places.
    """
    out: list[tuple[str, Path, Optional[Path], str, str, bool]] = []
    for tool, configs, limit in (
        ("tsc", tsconfigs(root, stop), MAX_TSC_PROJECTS),
        ("eslint", eslint_configs(root, stop), MAX_ESLINT_PROJECTS),
    ):
        scheduled = 0
        for config in configs:
            skip, newer = package_gate(config, stop) if tool == "tsc" else ("", False)
            binary = find_up(config.parent, f"node_modules/.bin/{tool}")
            why = skip or (
                f"over the limit of {limit} {tool} projects" if scheduled >= limit
                else f"no node_modules/.bin/{tool}" if binary is None
                else ""
            )
            scheduled += not skip
            out.append((tool, config, binary, why, skip, newer))
    return out


def plan(root: Path, stop: Optional[Path] = None) -> list[Tool]:
    """Project tsc/eslint runs for ``root`` (none when the project has neither)."""
    label_base = stop or root
    out: list[Tool] = []
    configured = _configured(root, stop)
    eslint = [config for tool, config, *_ in configured if tool == "eslint"]
    for tool, config, binary, why, skip, newer in configured:
        if skip:
            # Planned, so the skip is named wherever the results go (report, overlay, findings).
            name = rel_label(config, label_base)
            out.append(SkippedTool(f"tsc:{name}", "tsc", f"tsc ({name})", config.parent, TS_EXTENSIONS, skip))
        elif not why:
            out.append(
                TscTool(root, config, binary, label_base, newer) if tool == "tsc"
                else EslintTool(root, config, binary, label_base, tuple(nested_flat(config, eslint)))
            )
    return out


def unscheduled(root: Path, stop: Optional[Path] = None) -> list[tuple[str, str, str]]:
    """Configured checks that ``plan`` leaves out: (tool, label, reason)."""
    label_base = stop or root
    return [
        (tool, f"{tool} ({rel_label(config, label_base)})", why)
        for tool, config, _, why, skip, _ in _configured(root, stop)
        if why and not skip
    ]
