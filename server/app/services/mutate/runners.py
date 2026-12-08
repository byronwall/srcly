"""
Runners: run the listed tests once against what is on disk in the copy, and name the outcome.

- ``Cold`` runs the user's command (tests appended) as a new process group; a timeout kills the group,
  because a test pool's workers outlive their parent and keep spinning.
- ``WarmVitest`` keeps one Vitest loaded (``warm_vitest.mjs``); 0.04–0.09 s per mutant against
  0.8–1.8 s cold on Visual Notes.
- ``WarmPytest`` is a fork server (``warm_pytest.py``) that preloads pytest and third-party modules,
  never the code under test.

A run returns ``(outcome, why, passed)``: outcome is killed, survived, timeout or not-a-kill.
A warm runner that times out is killed; it starts again on the next run, which comes after the
mutant is off the disk.
"""

from __future__ import annotations

import ast
import json
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAIL_LINE = re.compile(r"^\s*(?:not ok\b.*|FAIL(?:ED)?\b.*|✖.*|×.*)$", re.M)


def _env(cwd: Path) -> dict[str, str]:
    # CI: no watch mode. UV_NO_SYNC: `uv run` in the copy must not re-install the project into the
    # checkout's linked .venv. No bytecode: a cached .pyc could stand in for a same-size mutant.
    # PYTHONPATH: the copy's folder (and its src/) before an editable install that points at the checkout.
    paths = [str(p) for p in (cwd, cwd / "src") if p.is_dir()]
    if os.environ.get("PYTHONPATH"):
        paths.append(os.environ["PYTHONPATH"])
    return {**os.environ, "CI": "1", "UV_NO_SYNC": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join(paths)}


def _kill(p: subprocess.Popen | None) -> None:
    """SIGTERM the process group (the pytest fork server then kills its child's own group), then SIGKILL."""
    if p is None or p.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, 2), (signal.SIGKILL, None)):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        try:
            p.wait(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            continue
    p.wait()


def _short(text: str, n: int = 160) -> str:
    return " ".join(text.split())[:n]


def vitest_flags(cmd: list[str]) -> list[str]:
    """Words after `vitest` other than `run`: the warm worker reads none of them, so they need the cold runner."""
    names = [Path(c).name for c in cmd]
    return [w for w in cmd[names.index("vitest") + 1 :] if w != "run"] if "vitest" in names else []


def expand_script(cmd: list[str], cwd: Path) -> list[str]:
    """
    ``pnpm test`` or ``pnpm run <name>`` whose package.json script is a plain ``vitest ...`` command
    becomes ``pnpm exec vitest ...``. srcly then reads Vitest's report and turns its cache off (the
    cache is in node_modules, which is the checkout's own). Any other command stays as it is.
    """
    if not cmd or Path(cmd[0]).name != "pnpm":
        return cmd
    rest = cmd[2:] if cmd[1:2] == ["run"] else cmd[1:]
    if not rest:
        return cmd
    try:
        script = json.loads((cwd / "package.json").read_text()).get("scripts", {}).get(rest[0])
    except (OSError, ValueError, AttributeError):
        return cmd
    if not isinstance(script, str) or any(c in script for c in "&|;$<>`"):
        return cmd
    words = shlex.split(script)
    return [cmd[0], "exec", *words, *rest[1:]] if words[:1] == ["vitest"] else cmd


# Flags whose next word is a value, not a test path.
VALUE_FLAGS = {
    "-c", "--config", "-r", "--root", "--reporter", "--outputFile", "--environment", "--pool", "--mode",
    "--maxWorkers", "--minWorkers", "--testTimeout", "--hookTimeout", "--retry", "--bail",
    "-p", "-o", "-W", "-n", "--rootdir", "--confcutdir", "--basetemp", "--tb", "--maxfail", "--durations",
    "--timeout", "--import-mode", "--log-level",
}
# Flags that pick tests. srcly owns the test list, so a command that picks its own is refused.
PICK_FLAGS = {
    "vitest": {"-t", "--testNamePattern", "--exclude", "--dir", "--project", "--shard", "--changed", "--related"},
    "pytest": {"-k", "-m", "--deselect", "--ignore", "--ignore-glob", "--lf", "--last-failed", "--sw", "--stepwise", "--pyargs"},
}
PACKAGE_MANAGERS = {"pnpm", "npm", "yarn", "bun"}


def picks_tests(cmd: list[str], cwd: Path) -> list[str]:
    """
    The words with which the command picks tests itself: a path or name filter after ``vitest run`` or
    ``pytest``, a subcommand such as ``vitest related``, ``--``, or a flag in ``PICK_FLAGS``. For any other
    command, a word that names a test file. srcly appends its own list, so two lists would both pick.
    """
    kind = kind_of(cmd)
    if kind == "other":
        from app.services.file_classes import classify

        return [w for w in cmd[1:] if (cwd / w).is_file() and classify(os.path.relpath(cwd / w, cwd))[0] == "test"]
    names = [Path(c).name for c in cmd]
    if kind == "vitest":
        start = names.index("vitest") + 1
    else:
        start = next(i + 1 for i, n in enumerate(names) if n in ("pytest", "py.test") or (i and cmd[i - 1] == "-m" and n == "pytest"))
    picked, positional = [], 0
    for i in range(start, len(cmd)):
        word = cmd[i]
        flag = word.split("=", 1)[0] if word.startswith("--") else word[:2]
        if word == "--" or flag in PICK_FLAGS[kind]:
            picked.append(word)
        elif not word.startswith("-") and cmd[i - 1] not in VALUE_FLAGS and cmd[i - 1] not in PICK_FLAGS[kind]:
            positional += 1
            # Vitest's mode comes first: `run` is the one that runs once; `related`, `watch` and filters pick.
            if not (kind == "vitest" and positional == 1 and word == "run"):
                picked.append(word)
    return picked


def script_folder(cmd: list[str], cwd: Path) -> bool:
    """
    True when a package script (``pnpm test``, ``npm run x``) would run from another folder: no
    package.json here, so the package manager runs it where one is, and srcly's paths point elsewhere.
    """
    if len(cmd) < 2 or Path(cmd[0]).name not in PACKAGE_MANAGERS or (cwd / "package.json").exists():
        return False
    name = cmd[2] if cmd[1] == "run" and len(cmd) > 2 else cmd[1]
    for folder in cwd.parents:
        try:
            scripts = json.loads((folder / "package.json").read_text()).get("scripts", {})
        except (OSError, ValueError, AttributeError):
            continue
        return cmd[1] in ("run", "test") or name in scripts
    return False


def kind_of(cmd: list[str]) -> str:
    """vitest, pytest or other, from the command's words."""
    names = {Path(c).name for c in cmd}
    if "vitest" in names:
        return "vitest"
    if names & {"pytest", "py.test"} or any(a == "-m" and b == "pytest" for a, b in zip(cmd, cmd[1:])):
        return "pytest"
    return "other"


# --- outcomes ---------------------------------------------------------------------------------


def vitest_outcome(report: dict | None, code: int) -> tuple[str, str, int]:
    if report is None:
        return "not-a-kill", f"no Vitest report (exit {code})", 0
    passed = report.get("numPassedTests", 0)
    if report.get("numFailedTests", 0):
        first = next(
            (a for r in report.get("testResults", []) for a in r.get("assertionResults", []) if a.get("status") == "failed"),
            {},
        )
        msg = (first.get("failureMessages") or [""])[0].strip().splitlines()
        name = first.get("fullName") or first.get("title", "")
        return "killed", f"{name}: {_short(msg[0]) if msg else ''}".strip(": "), passed
    broken = [r for r in report.get("testResults", []) if r.get("status") == "failed"]
    if broken:
        return "not-a-kill", "a test file failed to load: " + _short(broken[0].get("message") or ""), passed
    if not report.get("numTotalTests"):
        return "not-a-kill", "no test ran", 0
    if report.get("unhandledErrors") or code:
        # Vitest fails the run on an error outside any test (an unhandled rejection): the suite catches it.
        why = _short(report.get("unhandledError") or f"exit {code}")
        return "killed", f"Vitest failed the run with every test passing: {why}", passed
    return "survived", f"{passed} tests passed", passed


def pytest_outcome(code: int, out: str) -> tuple[str, str, int]:
    m = re.search(r"(\d+) passed", out)
    passed = int(m.group(1)) if m else 0
    tail = next((ln for ln in reversed(out.strip().splitlines()) if ln.strip()), "")
    if code == 0:
        return "survived", _short(tail.strip("= ")), passed
    if code == 1:
        m = re.search(r"^(FAILED .*)$", out, re.M)
        return "killed", _short(m.group(1) if m else tail, 200), passed
    # 2 interrupted (often a collection error), 3 internal error, 4 usage error, 5 no tests collected.
    return "not-a-kill", f"pytest exit {code}: {_short(tail)}", passed


def other_outcome(code: int, out: str) -> tuple[str, str, int]:
    if code == 0:
        return "survived", "the command passed", 0
    m = FAIL_LINE.search(out)
    tail = next((ln for ln in reversed(out.strip().splitlines()) if ln.strip()), "")
    return "killed", f"exit {code}: {_short(m.group(0) if m else tail)}", 0


# --- cold -------------------------------------------------------------------------------------


class Cold:
    name = "cold"

    def __init__(self, cwd: Path, cmd: list[str], tests: list[str], scratch: Path):
        self.cwd, self.cmd, self.tests = cwd, cmd, tests
        self.kind = kind_of(cmd)
        self.report = scratch / "vitest-report.json"
        self.proc: subprocess.Popen | None = None

    def run(self, timeout: float) -> tuple[str, str, int]:
        full = self.cmd + self.tests
        if self.kind == "vitest":
            self.report.unlink(missing_ok=True)
            # No results cache: it lives in node_modules, which is the checkout's own (linked).
            full += ["--no-cache", "--reporter=json", f"--outputFile={self.report}"]
        try:
            self.proc = subprocess.Popen(
                full, cwd=self.cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, errors="replace", env=_env(self.cwd), start_new_session=True,
            )
        except OSError as e:
            return "not-a-kill", f"the command did not start: {e}", 0
        try:
            out, _ = self.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(self.proc)
            return "timeout", f"ran past {timeout:.0f} s", 0
        finally:
            _kill(self.proc)
        code = self.proc.returncode
        self.last_output = out
        if self.kind == "vitest":
            report = json.loads(self.report.read_text()) if self.report.exists() else None
            return vitest_outcome(report, code)
        if self.kind == "pytest":
            return pytest_outcome(code, out)
        return other_outcome(code, out)

    def restored(self) -> None:
        pass

    def close(self) -> None:
        _kill(self.proc)


# --- warm -------------------------------------------------------------------------------------


class WarmError(RuntimeError):
    pass


class _Worker:
    """A warm worker process that answers ``@@<json>`` lines; killed and restarted on a timeout."""

    def __init__(self, argv: list[str], cwd: Path, start_timeout: float):
        self.argv, self.cwd, self.start_timeout = argv, cwd, start_timeout
        self.proc: subprocess.Popen | None = None
        self.restarts = 0

    def start(self) -> dict:
        self.proc = subprocess.Popen(
            self.argv, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, errors="replace", env=_env(self.cwd), start_new_session=True,
        )
        self.q: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, args=(self.proc, self.q), daemon=True).start()
        try:
            first = self._next(self.start_timeout)
        except BaseException:
            self.close()
            raise
        if first is None:
            self.close()
            raise WarmError(f"the warm worker did not start within {self.start_timeout:.0f} s")
        if "error" in first:
            self.close()
            raise WarmError(first["error"])
        return first

    @staticmethod
    def _pump(proc, q) -> None:
        for line in proc.stdout:
            if line.startswith("@@"):
                q.put(line[2:])
        q.put("")

    def _next(self, timeout: float) -> dict | None:
        try:
            line = self.q.get(timeout=timeout)
        except queue.Empty:
            return None
        if not line:
            raise WarmError("the warm worker exited")
        return json.loads(line)

    def restart(self) -> None:
        """Start again after a timeout. Call it only once the mutant is off the disk: the start runs the tests."""
        if self.proc is None:
            self.start()
            self.restarts += 1

    def ask(self, job: dict, timeout: float) -> dict | None:
        """The answer, or None on a timeout (the worker is then killed)."""
        if self.proc is None:
            raise WarmError("the warm worker was not restarted")
        self.proc.stdin.write(json.dumps(job) + "\n")
        self.proc.stdin.flush()
        answer = self._next(timeout)
        if answer is None:
            self.close()
        return answer

    def close(self) -> None:
        if self.proc is not None:
            _kill(self.proc)
            self.proc = None


class WarmVitest:
    name = "warm vitest"

    def __init__(self, cwd: Path, tests: list[str], target: Path):
        node = shutil.which("node")
        if node is None:
            raise WarmError("node is not on PATH")
        self.target = target
        self.worker = _Worker([node, str(HERE / "warm_vitest.mjs"), *tests], cwd, start_timeout=600)
        self.first = self.worker.start()

    def run(self, timeout: float) -> tuple[str, str, int]:
        answer = self.worker.ask({"file": str(self.target)}, timeout)
        if answer is None:
            return "timeout", f"ran past {timeout:.0f} s", 0
        return vitest_outcome(answer.get("report"), 0)

    def restored(self) -> None:
        self.worker.restart()

    def close(self) -> None:
        self.worker.close()


def pytest_parts(cmd: list[str], cwd: Path) -> tuple[list[str], list[str]] | None:
    """The interpreter command and pytest's own arguments: ``uv run pytest -q`` → (uv run python, -q)."""
    for i, (a, b) in enumerate(zip(cmd, cmd[1:])):
        if a == "-m" and b == "pytest":
            return cmd[:i], cmd[i + 2 :]
    for i, word in enumerate(cmd):
        if Path(word).name in ("pytest", "py.test"):
            if i:
                return cmd[:i] + ["python"], cmd[i + 1 :]
            exe = shutil.which(word, path=f"{cwd}{os.pathsep}{os.environ.get('PATH', '')}")
            if exe is None:
                return None
            with open(exe, "rb") as f:
                head = f.readline().decode(errors="replace")
            if not head.startswith("#!"):
                return None
            return head[2:].split(), cmd[i + 1 :]
    return None


def preload_modules(tests: list[Path], roots: list[Path]) -> list[str]:
    """
    Third-party modules the tests reach, read with ``ast`` (nothing is imported here). A module is
    the project's own when its file is under one of ``roots``; the walk follows those and collects
    the rest by top-level name. The worker refuses to start if it still loads project code.
    """
    found: set[str] = set()
    seen: set[Path] = set()
    todo = list(tests)

    def local(name: str, base: Path | None) -> Path | None:
        parts = name.split(".")
        for root in ([base] if base else []) + roots:
            for cand in (root.joinpath(*parts).with_suffix(".py"), root.joinpath(*parts, "__init__.py")):
                if cand.is_file():
                    return cand
        return None

    while todo and len(seen) < 3000:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            tree = ast.parse(path.read_bytes())
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            names: list[tuple[str, Path | None]] = []
            if isinstance(node, ast.Import):
                names = [(a.name, None) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = path.parent
                    for _ in range(node.level - 1):
                        base = base.parent
                    mod = node.module or ""
                    names = [(f"{mod}.{a.name}" if mod else a.name, base) for a in node.names] + ([(mod, base)] if mod else [])
                elif node.module:
                    names = [(node.module, None)] + [(f"{node.module}.{a.name}", None) for a in node.names]
            for name, base in names:
                hit = local(name, base)
                if hit is not None:
                    todo.append(hit)
                    # A package's __init__ runs when anything below it is imported.
                    for parent in hit.parents:
                        if (parent / "__init__.py").is_file() and parent / "__init__.py" not in seen:
                            todo.append(parent / "__init__.py")
                        if parent in roots:
                            break
                elif base is None and local(name.split(".")[0], None) is None:
                    found.add(name.split(".")[0])
    return sorted(n for n in found if n not in ("__future__", "conftest"))


class WarmPytest:
    name = "warm pytest"

    def __init__(self, cwd: Path, cmd: list[str], tests: list[str], roots: list[Path]):
        parts = pytest_parts(cmd, cwd)
        if parts is None:
            raise WarmError("could not find the Python interpreter in the pytest command")
        interp, self.args = parts
        self.tests = tests
        paths = [cwd, cwd / "src", *{(cwd / t.split("::")[0]).parent for t in tests}]
        named = [cwd / t.split("::")[0] for t in tests]
        files = [f for p in named for f in (sorted(p.rglob("test*.py")) if p.is_dir() else [p])]
        preload = preload_modules(files, [p for p in paths if p.is_dir()])
        argv = [*interp, str(HERE / "warm_pytest.py"), *map(str, roots), "--", *preload]
        self.worker = _Worker(argv, cwd, start_timeout=120)
        self.worker.start()

    def run(self, timeout: float) -> tuple[str, str, int]:
        answer = self.worker.ask({"args": self.args + self.tests, "timeout": timeout}, timeout + 30)
        if answer is None or answer.get("timeout"):
            return "timeout", f"ran past {timeout:.0f} s", 0
        if "code" not in answer:
            return "not-a-kill", "the pytest child gave no result", 0
        return pytest_outcome(answer["code"], answer.get("out", ""))

    def restored(self) -> None:
        self.worker.restart()

    def close(self) -> None:
        self.worker.close()
