"""Python: ruff, bundled with srcly, so Python findings never need setup.

With a project ruff config (``ruff.toml``, ``.ruff.toml`` or ``[tool.ruff]``
in ``pyproject.toml``) under the root or above it, ruff runs with that config,
and with the project's own ruff (``.venv/bin/ruff``) when it has one: ruff's
default rules change between versions, and a config with ``extend-select`` and
no ``select`` gets the defaults of whichever ruff runs it. The label names the
version and whose ruff ran. Otherwise srcly's ruff runs isolated with
``SRCLY_DEFAULT_RULES``, labelled "srcly defaults".
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Optional

from app.services.findings.model import Finding, rel_label
from app.services.findings.tools import MissingTool, Tool, ToolFailed, find_within, first_line, run_process, timeout_for

# Rules that point at bugs, not style: syntax errors, pyflakes (unused and
# undefined names), bugbear, a bare ``except:`` and pylint's error class.
SRCLY_DEFAULT_RULES = ("E9", "E722", "F", "B", "PLE")
# Counted as errors; everything else is a warning. Syntax errors, undefined
# names and the like stop code from running at all.
_ERROR_PREFIXES = ("E9", "F63", "F7", "F82", "PLE")
PY_EXTENSIONS = (".py", ".pyi")
_CONFIG_NAMES = frozenset({"ruff.toml", ".ruff.toml", "pyproject.toml"})


def ruff_bin() -> Optional[Path]:
    try:
        from ruff.__main__ import find_ruff_bin
    except ImportError:
        return None
    try:
        return Path(find_ruff_bin())
    except FileNotFoundError:
        return None


def project_ruff(root: Path, stop: Optional[Path] = None) -> Optional[Path]:
    """The project's own ruff: ``.venv/bin/ruff`` or ``venv/bin/ruff`` in ``root`` or a folder above it, up to ``stop``.

    Never ``uv run``: that can create or sync a venv in the user's checkout.
    """
    current = (root if root.is_dir() else root.parent).resolve()
    stop = stop.resolve() if stop else None
    while True:
        for venv in (".venv", "venv"):
            candidate = current / venv / ("Scripts/ruff.exe" if os.name == "nt" else "bin/ruff")
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
        if current == stop or current.parent == current:
            return None
        current = current.parent


@lru_cache(maxsize=16)
def _version(binary: Path, mtime: float) -> str:
    try:
        out = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    parts = out.stdout.split()
    return parts[1] if out.returncode == 0 and len(parts) > 1 else ""


def ruff_version(binary: Path) -> str:
    """``0.15.2`` from ``ruff --version``, or empty when it does not answer."""
    try:
        return _version(binary, binary.stat().st_mtime)
    except OSError:
        return ""


def _is_ruff_config(path: Path) -> bool:
    if path.name != "pyproject.toml":
        return True
    try:
        return "[tool.ruff" in path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def project_configs(root: Path, stop: Optional[Path] = None) -> list[Path]:
    """Ruff configs that apply under ``root``: inside it, or the nearest one above it."""
    inside = [p for p in find_within(root, _CONFIG_NAMES) if _is_ruff_config(p)]
    if inside:
        return inside
    current = (root if root.is_dir() else root.parent).resolve().parent
    stop = stop.resolve() if stop else None
    while True:
        for name in ("ruff.toml", ".ruff.toml", "pyproject.toml"):
            candidate = current / name
            if candidate.exists() and _is_ruff_config(candidate):
                return [candidate]
        if current == stop or current.parent == current:
            return []
        current = current.parent


def severity_for(code: Optional[str]) -> str:
    if not code or code == "invalid-syntax":
        return "error"
    return "error" if code.startswith(_ERROR_PREFIXES) else "warning"


def parse_output(stdout: str, tool_id: str) -> list[Finding]:
    try:
        data = json.loads(stdout or "[]")
    except json.JSONDecodeError as exc:
        raise ToolFailed(f"unreadable JSON output ({exc.msg})") from exc
    if not isinstance(data, list):
        raise ToolFailed("unexpected JSON output")
    findings = []
    for item in data:
        location = item.get("location") or {}
        end = item.get("end_location") or location
        code = item.get("code") or item.get("name") or "syntax"
        line = int(location.get("row") or 1)
        findings.append(
            Finding(
                path=os.path.realpath(item.get("filename", "")),
                line=line,
                end_line=max(line, int(end.get("row") or line)),
                column=int(location.get("column") or 1),
                rule=code,
                message=item.get("message", ""),
                severity=severity_for(item.get("code")),
                tool=tool_id,
            )
        )
    return findings


class RuffTool(Tool):
    def __init__(self, root: Path, binary: Path, configs: list[Path], *, own: bool = False) -> None:
        source = "project" if configs else "srcly defaults"
        if configs:
            version = ruff_version(binary)
            name = f"ruff {version}" if version else "ruff"
            label = f"{name} (project config)" if own else f"{name} (project config, srcly's ruff)"
        else:
            label = "ruff (srcly defaults)"
        super().__init__(
            id="ruff",
            tool="ruff",
            label=label,
            source=source,
            root=root,
            extensions=PY_EXTENSIONS,
            timeout=timeout_for("ruff"),
            signature_paths=(binary, *configs),
        )
        self.binary = binary
        self.configs = configs

    def command(self, *extra: str) -> list[str]:
        # No cache: srcly must not write .ruff_cache into the user's repo.
        cmd = [str(self.binary), "check", "--no-cache", "--extend-exclude", "*.ipynb", *extra]
        if not self.configs:
            cmd += ["--isolated", "--select", ",".join(SRCLY_DEFAULT_RULES)]
        return cmd + [str(self.root)]

    def check(self):
        cwd = self.root if self.root.is_dir() else self.root.parent
        # The files ruff will check (after the project's excludes), so a file
        # it skips reads N/A rather than a clean zero.
        listed = run_process(self.command("--show-files"), cwd, self.timeout)
        if listed.returncode != 0:
            raise ToolFailed(first_line(listed.stderr) or f"exit code {listed.returncode}")
        files = [os.path.realpath(line.strip()) for line in listed.stdout.splitlines() if os.path.isabs(line.strip())]
        out = run_process(self.command("--output-format", "json", "--exit-zero"), cwd, self.timeout)
        if out.returncode != 0:
            raise ToolFailed(first_line(out.stderr) or f"exit code {out.returncode}")
        files = [f for f in files if f.endswith(PY_EXTENSIONS)]
        self.scopes, self.reports = self.coverage(files, cwd)
        findings, self.unread = parse_output(out.stdout, self.id), {}
        for f in findings:
            # On a file it cannot parse, ruff runs line rules alone. Syntax too new for the target version still parses.
            if f.rule in _PSEUDO and not _NEWER_SYNTAX.search(f.message):
                self.unread.setdefault(f.path, f"parse error at line {f.line}")
        for f in findings:
            if re.match(r"F\d", f.rule):  # pyflakes reads the tree: the file did parse
                self.unread.pop(f.path, None)
        return findings, files

    def coverage(self, files: list[str], cwd: Path) -> tuple[Optional[list[dict]], Optional[list[str]]]:
        """
        (``ToolRun.scopes``, the rules on somewhere) from ``ruff check --show-settings``, once for each config that
        applies: its enabled rules, the codes its ``per-file-ignores`` turn off for each file, and the files its
        ``lint.exclude`` leaves out (``--show-files`` lists them all the same). Nones when ruff does not answer.
        """
        groups: dict[str, list[str]] = {}
        dirs = sorted((str(c.parent) for c in self.configs), key=len, reverse=True)
        for f in files:
            groups.setdefault(next((d for d in dirs if f.startswith(d + os.sep)), ""), []).append(f)
        scopes: list[dict] = []
        every: set[str] = set()
        for config_dir, members in groups.items():
            out = run_process([*self.command("--show-settings")[:-1], members[0]], cwd, self.timeout)
            if out.returncode != 0:
                return None, None
            enabled, ignores, excluded = parse_settings(out.stdout)
            if enabled is None:
                return None, None
            every |= set(enabled)
            name = next((rel_label(c, self.root) for c in self.configs if str(c.parent) == config_dir), "the ruff config")
            # A pattern srcly cannot read the way ruff does leaves its rules unknown under this config, never measured.
            unread = sorted({code for matcher, codes in ignores if matcher is None for code in codes})
            config = next((c for c in self.configs if str(c.parent) == config_dir), self.configs[0] if self.configs else None)
            left_out = _excluder(excluded, _exclude_home(config) if config else cwd)
            if left_out is None:
                return None, None
            if skipped := [f for f in members if left_out(f)]:
                scopes.append({"files": skipped, "on": [], "why": f"lint.exclude in {name} leaves this file out"})
            by_off: dict[frozenset[str], list[str]] = {}
            for f in members:
                if left_out(f):
                    continue
                off = frozenset(code for matcher, codes in ignores if matcher is not None and matcher(f) for code in codes)
                by_off.setdefault(off, []).append(f)
            for off, fs in by_off.items():
                why = f"per-file-ignores in {name} turns this rule off for this file"
                scopes.append({"files": fs, "on": [*enabled, *_PSEUDO], "off": {c: why for c in sorted(off)},
                               "unknown": {c: f"Coverage unknown: srcly cannot read a per-file-ignores pattern in {name}" for c in unread}})
        return scopes, sorted(every)


# Rule ids ruff gives a file it cannot parse: on wherever it checks.
_PSEUDO = ("syntax", "invalid-syntax")
_CODE = re.compile(r"\(([A-Z]+[0-9]+)\)")
_NEWER_SYNTAX = re.compile(r" on Python 3\.\d+ \(syntax was ")


def parse_settings(text: str) -> tuple[Optional[list[str]], list[tuple], list[str]]:
    """``ruff check --show-settings`` → (enabled codes, [(matcher of an absolute path, codes it turns off)], ``lint.exclude`` patterns)."""
    excluded: list[str] = []
    enabled: Optional[list[str]] = None
    ignores: list[tuple] = []
    lines = iter(text.splitlines())
    entry: dict = {}
    for line in lines:
        if line.startswith("linter.rules.enabled = ["):
            enabled = []
            for item in lines:
                if item.startswith("]"):
                    break
                enabled += _CODE.findall(item)
        elif line.startswith("linter.exclude = [") and not line.rstrip().endswith("]"):
            for item in lines:
                if item.startswith("]"):
                    break
                excluded.append(_unquoted(item.strip().rstrip(",")))
        elif line.lstrip().startswith("absolute_matcher = "):
            entry = {"absolute": _quoted(line)}
        elif line.startswith("basename_matcher = "):
            entry["basename"] = _quoted(line)
        elif line.startswith("negated = "):
            entry["negated"] = line.split("=", 1)[1].strip() == "true"
        elif line.startswith("data = [") and entry:
            codes = []
            for item in lines:
                if item.startswith("]"):
                    break
                codes += _CODE.findall(item)
            ignores.append((_matcher(entry), tuple(codes)))
            entry = {}
    return enabled, ignores, excluded


def _quoted(line: str) -> str:
    return _unquoted(line.split("=", 1)[1].strip())


def _unquoted(value: str) -> str:
    """The text between the quotes: ruff prints it as it is, so a backslash is one character, not an escape."""
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] == '"' else value


def _translate(pattern: str) -> str:
    """
    A ``globset`` glob as ruff compiles it (``Glob::new``: ``*`` and ``?`` cross ``/``, ``**`` as a whole path
    component matches zero or more folders, ``[..]``/``[!..]`` classes, ``{a,b}`` alternatives that may hold globs,
    ``\\`` escapes) as a regex body.
    """
    out, i, n = "", 0, len(pattern)
    while i < n:
        c = pattern[i]
        if c == "\\" and i + 1 < n:
            out, i = out + re.escape(pattern[i + 1]), i + 2
            continue
        if pattern.startswith("**", i):
            start = i == 0 or pattern[i - 1] == "/"
            end = i + 2 == n or pattern[i + 2] == "/"
            if start and end and i + 2 < n:
                # ``**/`` at the start, or ``/**/`` inside: zero or more folders.
                out, i = out + "(?:.*/)?", i + 3
                continue
            out, i = out + ".*", i + 2
            continue
        if c == "*":
            out += ".*"
        elif c == "?":
            out += "."
        elif c == "[":
            negated = pattern.startswith(("[!", "[^"), i)
            first = i + 2 if negated else i + 1
            # A ``]`` that comes first is a member (``[]]`` is how a glob names a bracket), so look past it.
            close = pattern.find("]", first + 1)
            if close < 0:
                raise ValueError(f"unclosed class in {pattern!r}")
            # Every member is literal but ``-``; escape what Python would read as more than that.
            members = re.sub(r"([\\\[\]&~|^])", r"\\\1", pattern[first:close])
            one = "[" + ("^" if negated else "") + members + "]"
            try:
                re.compile(one)
            except re.error as exc:  # a range that runs backwards
                raise ValueError(f"unsupported class in {pattern!r}") from exc
            out, i = out + one, close + 1
            continue
        elif c == "{":
            close = pattern.find("}", i)
            if close < 0 or "{" in pattern[i + 1 : close]:
                raise ValueError(f"unsupported alternatives in {pattern!r}")
            out, i = out + "(?:" + "|".join(_translate(p) for p in pattern[i + 1 : close].split(",")) + ")", close + 1
            continue
        else:
            out += re.escape(c)
        i += 1
    return out


def _glob(pattern: str) -> re.Pattern:
    """A whole-string matcher for a ``globset`` glob (``_translate``). ``ValueError`` for one it cannot read."""
    return re.compile("(?s:" + _translate(pattern) + r")\Z")


def _excluder(patterns: list[str], home: Path):
    """Whether ``lint.exclude`` leaves a file out: a pattern matches its name or its path from ``home``, never a folder
    above it. None when srcly cannot read a pattern."""
    try:
        globs = [(_glob(p), _glob(p if p.startswith("/") else f"{_escaped(home)}/{p}")) for p in patterns]
    except (ValueError, re.error):
        return None
    return lambda path: any(base.match(os.path.basename(path)) or absolute.match(path) for base, absolute in globs)


def _exclude_home(config: Path, depth: int = 0) -> Path:
    """The folder ``lint.exclude`` counts from: the config that sets it, which can be one that ``config`` extends."""
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config.parent
    if config.name == "pyproject.toml":
        data = data.get("tool", {}).get("ruff", {})
    if "exclude" in data.get("lint", {}) or not isinstance(data.get("extend"), str) or depth > 8:
        return config.parent
    return _exclude_home((config.parent / os.path.expanduser(data["extend"])).resolve(), depth + 1)


def _escaped(path: Path) -> str:
    return re.sub(r"([*?\[\]{}\\])", r"\\\1", str(path))


def _matcher(entry: dict):
    """Whether a ``per-file-ignores`` entry applies to an absolute path: its absolute pattern or its pattern on the
    file name matches (the opposite when negated)."""
    try:
        absolute, base = _glob(entry.get("absolute", "")), _glob(entry.get("basename", ""))
    except (ValueError, re.error):
        return None
    negated = entry.get("negated", False)
    return lambda path: bool(absolute.match(path) or base.match(os.path.basename(path))) != negated


def plan(root: Path, stop: Optional[Path] = None) -> list[Tool]:
    configs = project_configs(root, stop)
    # Under a project config, the project's ruff decides which default rules the config extends.
    # A venv sits beside the config it serves (`server/.venv` next to `server/pyproject.toml`) or above the root.
    own = next((b for c in configs if (b := project_ruff(c.parent, root))), None) or project_ruff(root, stop) if configs else None
    binary = own or ruff_bin()
    if binary is None:
        return [MissingTool("ruff", "ruff", "ruff", root, PY_EXTENSIONS, "ruff is not installed")]
    return [RuffTool(root, binary, configs, own=own is not None)]

