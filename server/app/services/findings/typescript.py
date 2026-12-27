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
from collections import Counter
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping, Optional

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


# `tsc -p tsconfig.site.json`, `tsgo --project=site`, `vue-tsc -b tsconfig.node.json` in a package.json script.
_TSC_COMMAND = re.compile(r"(?:^|[\s/])(?:tsc|tsgo|vue-tsc)(?=\s)([^&|;]*)")
_TSC_PROJECT = re.compile(r"""(?:^|\s)(?:-p|--project|-b|--build)(?:\s+|=)(["']?)([^\s"'-][^\s"']*)\1""")


def _script_commands(folder: Path) -> list[str]:
    try:
        scripts = json.loads((folder / "package.json").read_text(encoding="utf-8")).get("scripts")
        return [c for c in scripts.values() if isinstance(c, str)]
    except (OSError, ValueError, AttributeError):
        return []


def script_configs(folder: Path) -> list[Path]:
    """The tsconfigs that the scripts of ``folder``'s ``package.json`` give to tsc by name."""
    out: list[Path] = []
    for command in _script_commands(folder):
        for args in _TSC_COMMAND.findall(command):
            for _, named in _TSC_PROJECT.findall(args):
                target = (folder / named).resolve()
                target = target / "tsconfig.json" if target.is_dir() else target
                if target.is_file() and target not in out:
                    out.append(target)
    return out


# A file that a package.json script runs (`node scripts/build.mjs`), and the names in it that say it gives tsc a config.
_SCRIPT_FILE = re.compile(r"""(?:^|[\s"'])((?:[\w@.-]+/)*[\w@.-]+\.(?:[cm]?[jt]s|sh))(?=$|[\s"';&|)])""")
_NAMES_TSC = re.compile(r"\b(?:tsc|tsgo|vue-tsc)\b")
_NAMES_CONFIG = re.compile(r"(?:[\w@.-]+/)*tsconfig[\w.-]*\.json")


def unread_script_configs(root: Path, stop: Optional[Path], listed: list[Path]) -> list[tuple[Path, Path, Path]]:
    """
    (config, script file, folder that the config includes) for each tsconfig that a file run by a ``package.json`` script names beside tsc, and that
    ``listed`` lacks. srcly does not read how the file calls tsc, so it says that the config did not run: else an error
    that only this config reports reads 0.
    """
    out: dict[Path, tuple[Path, Path, Path]] = {}
    for folder in dict.fromkeys([*(c.parent for c in listed), *(p.parent for p in find_within(root, frozenset({"package.json"})))]):
        for script in dict.fromkeys((folder / name).resolve() for c in _script_commands(folder) for name in _SCRIPT_FILE.findall(c)):
            try:
                text = script.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for name in _NAMES_CONFIG.findall(text) if _NAMES_TSC.search(text) else ():
                config = (folder / name).resolve()
                if config in listed or config in out or not config.is_file() or (stop is not None and stop.resolve() not in config.parents):
                    continue
                home = _included_folder(config)
                here = home == root or root in home.parents or home in root.parents
                if here and expand_solution(config) == [config] and not _checks_nothing_new(config, listed):
                    out[config] = (config, script, home)
    return list(out.values())


def _included_folder(config: Path) -> Path:
    """The folder that holds all that ``config`` itself names in ``include`` and ``files``; its own folder when it names nothing."""
    try:
        data = read_jsonc(config)
        named = [*(data.get("include") or ()), *(data.get("files") or ())]
        return Path(os.path.commonpath([(config.parent / re.split(r"[^/]*[*?]", n)[0]).resolve() for n in named]))
    except (OSError, ValueError, TypeError):
        return config.parent


def _setting(config: Path, pick: Callable[[dict[str, Any]], Any], depth: int = 0) -> Any:
    """What ``pick`` finds in ``config``, else through its relative ``extends``; None when neither has it or a file cannot be read."""
    try:
        data = read_jsonc(config)
    except (OSError, ValueError):
        return None
    if (found := pick(data)) is not None:
        return found
    bases = data.get("extends")
    # A later base wins over an earlier one.
    for base in reversed(bases if isinstance(bases, list) else [bases]):
        if isinstance(base, str) and base.startswith(".") and depth < 8:
            target = (config.parent / base).resolve()
            found = _setting(target if target.is_file() else Path(f"{target}.json"), pick, depth + 1)
            if found is not None:
                return found
    return None


def _options(data: dict[str, Any]) -> dict[str, Any]:
    options = data.get("compilerOptions")
    return options if isinstance(options, dict) else {}


# Options that change what tsc writes and not what it reports. ``declaration``, ``composite`` and ``rootDir`` are not here:
# each makes tsc report more (TS4023, TS6307, TS6059).
_OUTPUT_OPTIONS = frozenset({
    "noEmit", "noEmitOnError", "outDir", "declarationDir", "declarationMap", "emitDeclarationOnly", "sourceMap", "inlineSourceMap",
    "inlineSources", "removeComments", "incremental", "tsBuildInfoFile"})


def _checks_nothing_new(config: Path, listed: list[Path]) -> bool:
    """Whether ``config`` only extends a listed config of its folder (``tsconfig.build.json``), adds no file and checks none
    of them differently (#1231)."""
    try:
        data = read_jsonc(config)
    except (OSError, ValueError):
        return False
    bases = data.get("extends")
    bases = bases if isinstance(bases, list) else [bases]
    if "files" in data or "include" in data or len(bases) != 1 or not isinstance(bases[0], str) or not bases[0].startswith("."):
        return False
    target = (config.parent / bases[0]).resolve()
    base = next((b for b in listed if b.parent == config.parent and target in (b, b.with_suffix(""))), None)
    if base is None:
        return False
    # Its own ``exclude`` replaces the base's: an entry it leaves out adds files.
    if "exclude" in data and not set(_setting(base, lambda d: d.get("exclude")) or ()) <= set(data["exclude"] or ()):
        return False
    return all(o in _OUTPUT_OPTIONS or v == _setting(base, lambda d: _options(d).get(o)) for o, v in _options(data).items())


def tsconfigs(root: Path, stop: Optional[Path]) -> list[Path]:
    """
    tsconfig.json files under ``root`` or, failing that, the nearest above it; solutions expanded. Then the other
    configs their packages' scripts give to tsc (``tsc -p tsconfig.site.json``), when they can add files (#1042) or check them differently (#1231).
    """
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
    folders = dict.fromkeys([*(c.parent for c in found), *(p.parent for p in find_within(root, frozenset({"package.json"})))])
    named = [p for folder in folders for config in script_configs(folder) for p in expand_solution(config)]
    for project in named:
        if project not in out and (stop is None or stop.resolve() in project.parents) and not _checks_nothing_new(project, out):
            out.append(project)
    return out


def checks_js(config: Path) -> bool:
    """Whether ``config`` turns ``checkJs`` on, itself or through a relative ``extends``; False when it cannot be read."""
    return _setting(config, lambda d: _options(d).get("checkJs")) is True


def tsc_extensions(config: Path) -> tuple[str, ...]:
    """The files a tsc run on ``config`` finds type errors in: JavaScript too with ``checkJs``."""
    return ESLINT_EXTENSIONS if checks_js(config) else TS_EXTENSIONS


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
    codes = frozenset(f"TS{n}" for n in re.findall(r"\bdiag\(\s*(\d+),", text))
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


# Which TypeScript codes a compiler option turns on: (option, its value that turns them on, codes). A code no option
# gates is on wherever tsc checks a file. The strict family reads its effective value (``getStrictOptionValue``).
# Held to what TypeScript does by ``tests/test_ts_gates.py``: each option's codes appear with it on and not off
# (``tests/fixtures/ts_gates/probe.cjs``), and every "Type Checking" option and every unused-code is sorted here.
GATED: tuple[tuple[str, bool, tuple[str, ...]], ...] = (
    ("noUnusedLocals", True, ("TS6138", "TS6192", "TS6196", "TS6199")),
    ("noUnusedParameters", True, ("TS6205",)),
    ("noImplicitReturns", True, ("TS7030",)),
    ("noFallthroughCasesInSwitch", True, ("TS7029",)),
    ("allowUnreachableCode", False, ("TS7027",)),
    ("allowUnusedLabels", False, ("TS7028",)),
    ("noImplicitOverride", True, ("TS4114", "TS4115", "TS4116", "TS4119")),
    ("noPropertyAccessFromIndexSignature", True, ("TS4111",)),
    ("exactOptionalPropertyTypes", True, ("TS2375", "TS2379", "TS2412")),
    ("noImplicitAny", True, ("TS7005", "TS7006", "TS7008", "TS7010", "TS7011", "TS7015", "TS7016", "TS7017", "TS7019",
                             "TS7022", "TS7023", "TS7024", "TS7025", "TS7031", "TS7034", "TS7052", "TS7053")),
    ("strictNullChecks", True, ("TS2454", "TS2531", "TS2532", "TS2533", "TS2722", "TS18047", "TS18048", "TS18049")),
    ("strictPropertyInitialization", True, ("TS2564",)),
    ("noImplicitThis", True, ("TS2683", "TS7041")),
    # verbatimModuleSyntax implies isolatedModules (read as the effective value below).
    ("isolatedModules", True, ("TS1205", "TS2748", "TS2865", "TS2866", "TS18055", "TS18056")),
    ("verbatimModuleSyntax", True, ("TS1282", "TS1283", "TS1284", "TS1285", "TS1286", "TS1287", "TS1288", "TS1484", "TS1485")),
    ("erasableSyntaxOnly", True, ("TS1294",)),
    ("isolatedDeclarations", True, tuple(f"TS90{n:02d}" for n in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 25, 26, 37, 38, 39))),
)
# Reported for unused locals and for unused parameters alike: on when either option is, partial when one is.
EITHER_UNUSED = ("TS6133", "TS6198")
# What tsc reports on a file it only parses. ``SYNTAX_CODES`` come from its scanner and parser alone; ``SYNTAX_PARTLY``
# come from its checker too, which does not run there. Every other code, TS1xxx or not, is the checker's (#1201).
# Held to srcly's TypeScript by ``tests/test_ts_gates.py``.
SYNTAX_CODES = tuple(f"TS{n}" for n in (
    1002, 1007, 1010, 1011, 1012, 1034, 1068, 1109, 1121, 1124, 1127, 1128, 1129, 1130, 1131, 1132, 1134, 1135, 1137, 1138,
    1139, 1140, 1144, 1145, 1146, 1160, 1161, 1177, 1178, 1179, 1180, 1181, 1209, 1260, 1351, 1352, 1353, 1357, 1381, 1382,
    1385, 1386, 1387, 1388, 1389, 1390, 1434, 1435, 1436, 1437, 1438, 1439, 1440, 1441, 1442, 1443, 1472, 1477, 1478, 1489,
    1490, 2657, 2754, 2809, 2819, 6188, 6189, 17002, 17006, 17007, 17008, 17014, 17015, 17021, 18009, 18026, 18029, 18030))
# The checker reads a regular expression with the same scanner, so the escape codes (TS1125, TS1487, ...) are here.
SYNTAX_PARTLY = tuple(f"TS{n}" for n in (
    1003, 1005, 1110, 1125, 1126, 1136, 1142, 1198, 1199, 1228, 1359, 1433, 1487, 1488, 2427, 2457, 18016))
_STRICT = ("noImplicitAny", "strictNullChecks", "strictPropertyInitialization", "noImplicitThis")
# Resolves a tsconfig with the project's own TypeScript and prints the options that gate codes, effective values.
_COVERAGE_JS = """
const ts = require(process.argv[1]);
const path = require("path");
const config = process.argv[2];
const read = ts.readConfigFile(config, ts.sys.readFile);
const parsed = ts.parseJsonConfigFileContent(read.config || {}, ts.sys, path.dirname(config), undefined, config);
const o = parsed.options;
const strict = (k) => typeof ts.getStrictOptionValue === "function" ? ts.getStrictOptionValue(o, k) : (o[k] ?? o.strict ?? false);
const out = {};
for (const k of JSON.parse(process.argv[3])) out[k] = o[k] === undefined ? null : o[k];
for (const k of JSON.parse(process.argv[4])) out[k] = !!strict(k);
console.log(JSON.stringify(out));
"""
_JS = (".js", ".jsx", ".mjs", ".cjs")
_PRAGMA = re.compile(r"^//\s*@ts-(nocheck|check)\b")


def leading_pragma(path: str) -> Optional[str]:
    """``nocheck`` or ``check`` when the file's leading comments hold ``// @ts-nocheck`` or ``// @ts-check``."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            head = fh.read(8192)
    except OSError:
        return None
    block = False
    for raw in head.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if block:
            block = "*/" not in line
            continue
        if not line or line.startswith("#!"):
            continue
        if line.startswith("/*"):
            block = "*/" not in line[2:]
            continue
        if not line.startswith("//"):
            return None
        if m := _PRAGMA.match(line):
            return m.group(1)
    return None


# As TypeScript reads them (its ``commentDirectiveRegEx``), in a JSX comment too.
_HIDES_ERRORS = re.compile(r"(?://|/\*|^[ \t]*\*)[/* \t]*@ts-(?:expect-error|ignore)\b", re.M)


def _hiding_comments(path: str) -> int:
    """How many comments in the file hide the type errors of the line after them."""
    try:
        return len(_HIDES_ERRORS.findall(Path(path).read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return 0


def _library(binary: Path) -> Optional[Path]:
    """The ``typescript.js`` behind a ``tsc`` binary; None for a checker with no JS API (``tsgo``)."""
    # npm links ``.bin/tsc`` to ``typescript/bin/tsc``; pnpm writes a shell script there instead.
    candidates = [binary.resolve().parent.parent / "lib" / "typescript.js"]
    if binary.parent.name == ".bin":
        candidates.append(binary.parent.parent / "typescript" / "lib" / "typescript.js")
    return next((c for c in candidates if c.is_file()), None)


def tsc_scopes(config: Path, binary: Path, name: str, listed: list[str]) -> Optional[list[dict]]:
    """
    Which codes a tsc run checks on each file it listed (``ToolRun.scopes``), from the tsconfig as the project's own
    TypeScript resolves it. None when srcly cannot ask that TypeScript: no Node, or no JS API.
    """
    from app.services.dataflow.availability import locate_node

    node, lib = locate_node(), _library(binary)
    if node is None or lib is None:
        return None
    plain = [o for o, _, _ in GATED if o not in _STRICT] + ["checkJs", "skipLibCheck"]
    try:
        out = subprocess.run([node, "-e", _COVERAGE_JS, str(lib), str(config), json.dumps(plain), json.dumps(list(_STRICT))],
                             capture_output=True, text=True, timeout=60, check=True)
        opts = json.loads(out.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    # ``allowUnreachableCode`` left unset only suggests (an editor hint, never a tsc error): on only when set false.
    if opts.get("verbatimModuleSyntax"):
        opts["isolatedModules"] = True
    on = lambda option, value: bool(opts.get(option)) if value else opts.get(option) is False  # noqa: E731
    off: dict[str, str] = {}
    for option, value, codes in GATED:
        if option == "strictPropertyInitialization" and not opts.get("strictNullChecks"):
            off.update({c: f"strictNullChecks is off in {name}, so tsc does not report {c}" for c in codes})
        elif not on(option, value):
            state = "off" if value else "not false"
            off.update({c: f"{option} is {state} in {name}, so tsc does not report {c}" for c in codes})
    partial: dict[str, str] = {}
    locals_, params = bool(opts.get("noUnusedLocals")), bool(opts.get("noUnusedParameters"))
    for code in EITHER_UNUSED:
        if not locals_ and not params:
            off[code] = f"noUnusedLocals and noUnusedParameters are off in {name}, so tsc does not report {code}"
        elif locals_ != params:
            have, lack = ("noUnusedLocals", "parameters") if locals_ else ("noUnusedParameters", "locals")
            partial[code] = f"Only {have} is on in {name}: unused {lack} are not reported"
    scopes: list[dict] = []
    nocheck, js, dts = [], [], []
    hiding: dict[int, list[str]] = {}
    for f in listed:
        pragma = leading_pragma(f)
        if pragma == "nocheck":
            nocheck.append(f)
        elif f.endswith(_JS) and not opts.get("checkJs") and pragma != "check":
            js.append(f)
        elif f.endswith((".d.ts", ".d.mts", ".d.cts")) and opts.get("skipLibCheck"):
            dts.append(f)
        elif n := _hiding_comments(f):
            hiding.setdefault(n, []).append(f)
    for files, why in (
        (nocheck, "The file starts with // @ts-nocheck: tsc checks only its syntax"),
        (js, f"checkJs is off in {name}: tsc checks only the syntax of JavaScript"),
        (dts, f"skipLibCheck is on in {name}: tsc checks only the syntax of declaration files"),
    ):
        if files:
            scopes.append({"files": files, "on": [*SYNTAX_CODES, *SYNTAX_PARTLY], "why": why,
                           "partial": {c: f"{why}, and its type checker reports {c} too" for c in SYNTAX_PARTLY}})
    for n, files in hiding.items():
        # Such a comment hides no parser error, and TS2578 is about the comment itself: their counts stand.
        why = f"{n} @ts-expect-error or @ts-ignore comment{'s hide' if n > 1 else ' hides'} type errors in this file, and tsc does not say which"
        scopes.append({"files": files, "on": None, "off": off, "partial": {**dict.fromkeys((*SYNTAX_CODES, "TS2578"), ""), **partial, "*": why}})
    scopes.append({"files": None, "on": None, "off": off, "partial": partial})
    return scopes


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
    def __init__(self, root: Path, config: Path, binary: Path, label_base: Path, newer_options: bool = False, home: Optional[Path] = None) -> None:
        name = rel_label(config, label_base)
        super().__init__(
            id=f"tsc:{name}",
            tool="tsc",
            label=f"tsc ({name})",
            source="project",
            root=root,
            extensions=tsc_extensions(config),
            timeout=timeout_for("tsc"),
            signature_paths=(binary, config),
            home=home,
        )
        self.config = config
        self.binary = binary
        self.label_base = label_base
        self.newer_options = newer_options

    def signature(self) -> str:
        return f"{super().signature()}|newer_options={self.newer_options}"

    def check(self):
        cwd = self.config.parent
        # A package link can lead to another version while the declarations read before stay as they were.
        note_installs(cwd)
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
        self.scopes = tsc_scopes(self.config, self.binary, rel_label(self.config, self.label_base), files)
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


def parse_eslint(stdout: str, tool_id: str) -> tuple[list[Finding], list[str], dict[str, str], dict[str, Counter[str]]]:
    """ESLint's JSON → (findings, files it linted, files it could not parse → why, files → the rules it hid findings of → how many)."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ToolFailed(f"unreadable JSON output ({exc.msg})") from exc
    if not isinstance(data, list):
        raise ToolFailed("unexpected JSON output")
    findings: list[Finding] = []
    files: list[str] = []
    unread: dict[str, str] = {}
    hidden: dict[str, Counter[str]] = {}
    for entry in data:
        path = os.path.realpath(entry.get("filePath", ""))
        files.append(path)
        if rules := Counter(m["ruleId"] for m in entry.get("suppressedMessages") or [] if m.get("ruleId")):
            hidden[path] = rules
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
    return findings, files, unread, hidden


# A relative path written in a config: `import x from "./rules/a.js"`, `require("../base.cjs")`, `extends: "./base.json"`.
_RELATIVE = re.compile(r"""["'`](\.{1,2}/[^"'`\s]+)["'`]""")
_MODULE_SUFFIXES = ("", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", "/index.js", "/index.mjs", "/index.cjs", "/index.ts")
# Files a package manager rewrites on each install: a plugin upgrade under node_modules changes one of them.
INSTALL_MARKERS = (".modules.yaml", ".package-lock.json", ".yarn-integrity", ".yarn-state.yml")


def note_installs(folder: Path) -> None:
    """
    Stamp the install markers of every ``node_modules`` that Node searches from ``folder``. A workspace package has its
    own ``node_modules``, but pnpm, npm and Yarn write the marker only at the workspace root, so a folder without one
    does not end the walk. A missing marker is stamped too: an install that creates it is a change.
    """
    from app.services import inputs

    for f in (folder, *folder.parents):
        for marker in INSTALL_MARKERS:
            inputs.note(f / "node_modules" / marker)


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
    note_installs(config.parent)


# Prints, for each file on stdin (a JSON list), the rules the project's own ESLint has on there: grouped, so files
# with the same rules share one list. ``loadESLint`` picks flat or eslintrc config as the CLI does.
_ESLINT_RULES_JS = """
const { createRequire } = require("module");
const cwd = process.argv[1];
const eslintPkg = createRequire(cwd + "/noop.js")("eslint");
(async () => {
  const ESLint = eslintPkg.loadESLint ? await eslintPkg.loadESLint({ cwd }) : eslintPkg.ESLint;
  const eslint = new ESLint({ cwd });
  const files = JSON.parse(require("fs").readFileSync(0, "utf8"));
  const sets = [], keys = new Map(), out = [];
  for (const f of files) {
    const config = await eslint.calculateConfigForFile(f);
    if (!config) { out.push(-1); continue; }
    const on = Object.entries(config.rules || {})
      .filter(([, v]) => { const s = Array.isArray(v) ? v[0] : v; return s !== 0 && s !== "off" && s !== "0"; })
      .map(([k]) => k).sort();
    const inline = !(config.linterOptions?.noInlineConfig ?? config.noInlineConfig);
    const key = `${inline} ${on.join(",")}`;
    if (!keys.has(key)) { keys.set(key, sets.length); sets.push({ on, inline }); }
    out.push(keys.get(key));
  }
  console.log(JSON.stringify({ sets, files: out }));
})().catch((e) => { console.error(String(e && e.message || e)); process.exit(3); });
"""
# Rule ids ESLint gives a message with no rule (a parse error, an unused disable directive): on wherever it lints.
_ESLINT_PSEUDO = ("parse", "eslint")


_BLOCK_COMMENT = re.compile(r"/\*(.*?)\*/", re.S)
# What may stand before a file-level comment: other comments, a shebang and directives ("use client").
_BEFORE_CODE = re.compile(r"""(?:\s+|\#![^\n]*|//[^\n]*|/\*.*?\*/|(?:"[^"\n]*"|'[^'\n]*')\s*(?:;|(?=\n)))*""", re.S)
_INLINE_OFF = re.compile(r"""(["']?)([@\w][@\w/-]*)\1\s*:\s*\[?\s*(?:0|(["']?)off\3)(?![\w.])""")


def _named_rules(comment: str, word: str) -> Optional[list[str]]:
    """The rules of an ``eslint-disable`` or ``eslint-enable`` comment, ``["*"]`` for all; None when it is another comment."""
    body = re.split(r"\s-{2,}\s", comment, maxsplit=1)[0].strip()
    if body != word and not re.match(rf"{word}\s", body):
        return None
    return [r.strip() for r in body[len(word):].split(",") if r.strip()] or ["*"]


def inline_off(path: str) -> dict[str, str]:
    """
    Rule → ``off`` or ``partial`` from a file's own comments (``*``: every rule). ``/* eslint-disable x */`` before the
    code turns ``x`` off for the file, for a part of it when a later ``eslint-enable`` names it or all;
    ``/* eslint x: off */`` turns it off wherever it stands.
    """
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    except OSError:
        return {}
    if "eslint" not in text:
        return {}
    out: dict[str, str] = {}
    code = _BEFORE_CODE.match(text).end()
    comments = [(m.start(), m.group(1)) for m in _BLOCK_COMMENT.finditer(text)]
    for at, comment in comments:
        if at < code:
            out.update({rule: "off" for rule in _named_rules(comment, "eslint-disable") or ()})
        if re.match(r"\s*eslint\s", comment):
            out.update({m[2]: "off" for m in _INLINE_OFF.finditer(re.split(r"\s-{2,}\s", comment, maxsplit=1)[0])})
    for at, comment in comments:
        for rule in (_named_rules(comment, "eslint-enable") or ()) if out else ():
            for off in (list(out) if rule == "*" else [rule] if rule in out or "*" in out else []):
                out[off] = "partial"
    return out


def eslint_scopes(
    config: Path, files: list[str], timeout: float, hidden: Mapping[str, Mapping[str, int]] = MappingProxyType({}),
) -> tuple[Optional[list[dict]], Optional[list[str]]]:
    """(``ToolRun.scopes``, the rules on somewhere) for an ESLint run, from its own config per file and the findings it hid
    (``parse_eslint``); Nones when it cannot say."""
    from app.services.dataflow.availability import locate_node

    if not files:
        return [{"files": None, "on": list(_ESLINT_PSEUDO)}], []
    node = locate_node()
    if node is None:
        return None, None
    try:
        out = subprocess.run([node, "-e", _ESLINT_RULES_JS, str(config.parent)], input=json.dumps(files),
                             capture_output=True, text=True, timeout=timeout, check=True)
        data = json.loads(out.stdout)
        sets, picks = data["sets"], data["files"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None, None
    grouped: dict[tuple, list[str]] = {}
    for f, i in zip(files, picks):
        own = tuple(sorted(inline_off(f).items())) if i >= 0 and sets[i]["inline"] else ()
        grouped.setdefault((i, own, tuple(sorted(hidden.get(f, {}).items()))), []).append(f)
    scopes: list[dict] = []
    for (i, own, hid), fs in grouped.items():
        on = sets[i]["on"] if i >= 0 else []
        # A rule with its own entry (`eslint-enable x` after `eslint-disable`) wins over the one for every rule.
        state = {r: own_state for r in on if (own_state := dict(own).get(r) or dict(own).get("*"))}
        scopes.append({
            "files": fs, "on": [*on, *_ESLINT_PSEUDO] if i >= 0 else [],
            "off": {r: f"A comment in this file turns {r} off" for r, s in state.items() if s == "off"},
            "partial": {
                # A comment on one line, or an entry of the project's ESLint suppressions file (#1230).
                **{r: f"A comment in this file, or the ESLint suppressions file, hides {n} of its {r} findings" for r, n in hid if r in on},
                **{r: f"A comment in this file turns {r} off for a part of it" for r, s in state.items() if s == "partial"},
            },
        })
    return scopes, sorted({r for s in sets for r in s["on"]})


class EslintTool(Tool):
    def __init__(
        self, root: Path, config: Path, binary: Path, label_base: Path, home: Optional[Path] = None, nested: tuple[Path, ...] = (),
    ) -> None:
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
            home=home,
            home_exclude=nested,
        )
        self.config = config
        self.binary = binary

    def check(self):
        cwd = self.config.parent
        target = str(self.root) if self.root != cwd and cwd in self.root.parents else "."
        note_config_inputs(self.config)
        skip = [arg for d in self.home_exclude for arg in ("--ignore-pattern", f"{d.relative_to(cwd).as_posix()}/**")]
        out = run_process([str(self.binary), "--format", "json", *skip, target], cwd, self.timeout)
        if out.returncode not in (0, 1):
            # ESLint's generic banner precedes the real error, which can contain
            # absolute paths. Only return fixed summaries to the Findings UI.
            if any(_ESLINT_ALL_IGNORED.search(stream) for stream in (out.stderr, out.stdout)):
                raise ToolFailed("all selected files are ignored; check ignore and file patterns in the ESLint config")
            raise ToolFailed(f"exit code {out.returncode}; run ESLint directly for details")
        findings, files, unread, hidden = parse_eslint(out.stdout or "[]", self.id)
        mine = self.meant
        self.unread = {p: why for p, why in unread.items() if mine(p)}
        files = [f for f in files if mine(f)]
        self.scopes, self.reports = eslint_scopes(self.config, files, self.timeout, hidden)
        return [f for f in findings if mine(f.path)], files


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
        # One scope per config, set here and shared by its run, its failure and its skip: the config's folder,
        # less the folders of nested flat ESLint configs, which their own run decides.
        home = home_of(config, root)
        nested = tuple(nested_flat(config, eslint)) if tool == "eslint" else ()
        if why:
            # Planned, so the skip is named wherever the results go (report, overlay, findings), and its files read
            # as not checked by it: a count there is a lower bound. A package without its dependencies, a config
            # with no binary, or one over the limit.
            name = rel_label(config, label_base)
            exts = tsc_extensions(config) if tool == "tsc" else ESLINT_EXTENSIONS
            out.append(SkippedTool(f"{tool}:{name}", tool, f"{tool} ({name})", root, exts, why, home=home, home_exclude=nested))
        else:
            out.append(
                TscTool(root, config, binary, label_base, newer, home) if tool == "tsc"
                else EslintTool(root, config, binary, label_base, home, nested)
            )
    for config, script, folder in unread_script_configs(root, stop, [c for tool, c, *_ in configured if tool == "tsc"]):
        name = rel_label(config, label_base)
        why = f"{rel_label(script, label_base)} names it, and srcly runs only the tsconfigs that a package.json script gives to tsc"
        out.append(SkippedTool(f"tsc:{name}", "tsc", f"tsc ({name})", root, tsc_extensions(config), why, home=folder if root in folder.parents else None))
    return out


def home_of(config: Path, root: Path) -> Optional[Path]:
    """The folder a config's run is meant to check under ``root``: the config's folder, or ``root`` (``None``) when
    the config sits above it."""
    folder = config.parent
    return folder if folder == root or root in folder.parents else None
