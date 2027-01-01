"""
srcly mutate's warm pytest session, run with the project's own interpreter.

argv: ``<config.json>``: ``{"args", "targets", "jobs", "dir", "log"}`` (``targets``: the files whose functions the
mutants change; a whole-diff run names several, and an older config's ``target`` names one). The worker runs ``pytest.main(args)`` with a
plugin that takes over pytest's run loop once the tests are collected, so the project loads the way pytest loads it
(``conftest.py``, plugins, the test modules), once. Then each stdin line is a job, answered by one ``@@<json>`` line
with the job's ``id``, in the order the jobs finish:

- ``{"id", "op": "baseline", "timeout", "leave", "stall"}`` runs every collected test but the node ids in ``leave`` in
  a forked child: a row per test (outcome and
  seconds), the test files that ran, and which tests ran each line of each target file (coverage.py, when the
  interpreter has it; no data file is written).
- ``{"id", "op": "mutant", "file", "src", "tests", "stop", "timeout", "stall"}`` forks a child that swaps the code object of
  each function the mutated source of ``file`` (a target; the first when left out) changes, runs the listed node ids in that order (every test when null) and stops at
  the first failure when ``stop``. The file on disk is never read or written. It answers ``{"refused": why}``
  instead when the swap would not give the mutant's behaviour: module-level or class-level code differs, a changed
  function ran before the tests (at import or collection, so values it computed then would not change), a changed
  function has no live object or was rewritten at import (its code differs from a fresh compile of the file), or
  the target file was not imported before the tests ran. Each failing test's ``evidence`` (what kind of failure it
  was: see ``pytest_plugin/srcly_ran.py``) comes back with it.

A child that dies before it answers comes back as ``{"error", "crash": {"exit", "test", "output"}}``: its exit code
(negative for a signal), the test that was running and the last lines of Python's fault handler.

At most ``jobs`` children run at once, each in its own process group, killed at its timeout (``{"timeout": true,
"test", "secs"}``, with the test that was running), or when one test runs longer than ``stall`` seconds (``"stalled": true``).
Each child has a temp folder of its own (``TMPDIR`` and pytest's ``tmp_path``) in the config's ``temp``, removed when it
ends. A job with a ``floor`` does not start, or is killed, while the disk has fewer free bytes: ``{"disk": true}``.
Prints ``{ready}`` or ``{error}`` once, after collection. This file imports nothing from srcly.
"""

import ast
import collections
import faulthandler
import gc
import json
import os
import pathlib
import select
import shutil
import signal
import sys
import tempfile
import time
import types

CONFIG = json.load(open(sys.argv[1]))
# The kill evidence rule is shared with the cold runs' plugin, which sits beside this file.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pytest_plugin"))
from srcly_ran import evidence, touched  # noqa: E402

CHANGES = {k: set(v) for k, v in (CONFIG.get("touched") or {}).items()}  # real path -> lines the change touched
TOUCHED: set[str] = set()  # node ids of the collected tests the change touched
CHANGED: set = set()  # in a mutant's child: the code objects whose behaviour the mutant changed
NAMED = list(CONFIG.get("targets") or [CONFIG["target"]])
TARGETS = [os.path.realpath(t) for t in NAMED]
TARGET_SET = set(TARGETS)
JOBS = max(1, int(CONFIG.get("jobs") or 1))
DIR = CONFIG["dir"]

# The protocol keeps its own copies of stdin and stdout; pytest and the tests get /dev/null and a log file.
IN, OUT = os.dup(0), os.dup(1)
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
os.dup2(os.open(CONFIG["log"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 1)
sys.path.insert(0, os.getcwd())
said = False


def say(obj):
    data = ("@@" + json.dumps(obj) + "\n").encode()
    while data:
        data = data[os.write(OUT, data) :]


SOURCES = {}
for _t in TARGETS:
    with open(_t, "rb") as f:
        SOURCES[_t] = f.read()

_same: dict[str, str | None] = {}


def target_of(name):
    """The target file (its real path) that a code object's file name is, or None."""
    if name not in _same:
        real = os.path.realpath(name)
        _same[name] = real if real in TARGET_SET else None
    return _same[name]


def is_target(name):
    return target_of(name) is not None


# --- which of the target's functions run before the tests: at import or collection ---------------------------------

CO_OPTIMIZED = 0x0001  # a function's code; a module or class body has no CO_OPTIMIZED
ran_before: list[types.CodeType] = []
MON = getattr(sys, "monitoring", None)
TOOL = next((t for t in (4, 3, 5) if MON.get_tool(t) is None), None) if MON is not None else None
WATCHED = "sys.monitoring" if TOOL is not None else "sys.setprofile"
if TOOL is not None:
    MON.use_tool_id(TOOL, "srcly mutate")

    def _start(code, offset):
        if is_target(code.co_filename):
            ran_before.append(code)
        return MON.DISABLE

    MON.register_callback(TOOL, MON.events.PY_START, _start)
    MON.set_events(TOOL, MON.events.PY_START)
    PROFILE = False
else:
    # Before 3.12, or no free sys.monitoring tool: a profile hook sees every call until the tests are collected.
    import threading

    def _profile(frame, event, arg):
        if event == "call" and is_target(frame.f_code.co_filename):
            ran_before.append(frame.f_code)

    sys.setprofile(_profile)
    threading.setprofile(_profile)
    PROFILE = True


def _stop_watching():
    global TOOL, PROFILE
    if TOOL is not None:
        MON.set_events(TOOL, 0)
        MON.register_callback(TOOL, MON.events.PY_START, None)
        MON.free_tool_id(TOOL)
        TOOL = None
    if PROFILE:
        import threading

        sys.setprofile(None)
        threading.setprofile(None)
        PROFILE = False


import pytest  # noqa: E402

# --- the swap plan -------------------------------------------------------------------------------------------------


def _codes(code):
    """``(qualname, n) -> code`` for every code object nested in ``code``; n tells same-named ones apart (a property's
    getter and setter), in source order."""
    out, seen = {}, collections.Counter()

    def walk(c):
        for k in c.co_consts:
            if isinstance(k, types.CodeType):
                key = (k.co_qualname, seen[k.co_qualname])
                seen[k.co_qualname] += 1
                out[key] = k
                walk(k)

    walk(code)
    return out


def _body(c):
    """A code object's behaviour without its line numbers: instructions, names and constants, nested code included."""
    return (c.co_code, c.co_names, c.co_varnames, c.co_freevars, c.co_cellvars, c.co_flags, c.co_argcount,
            c.co_kwonlyargcount, c.co_posonlyargcount,
            tuple(_body(k) if isinstance(k, types.CodeType) else (type(k).__name__, repr(k)) for k in c.co_consts))


class _Strip(ast.NodeTransformer):
    """What runs at import: each function's body emptied; its defaults, decorators and annotations kept."""

    def _fn(self, node):
        node.body = []  # first: what the body holds is dropped, so it is not visited
        self.generic_visit(node)
        node.body = [ast.Pass()]
        return node

    visit_FunctionDef = visit_AsyncFunctionDef = _fn


def _outline(src):
    return ast.dump(_Strip().visit(ast.parse(src)))


def _keep_closures(src, filename, old, new):
    """
    ``new`` (the mutant's code objects), compiled again when a function lost a name of its closure: Python refuses a
    code object whose free variables are not the live function's. Deleting a method's only ``super()`` call does this
    (``super()`` reads ``__class__``), as does deleting a nested function's only use of an outer name. An ``if False:``
    that names them at the end of the body puts them back in the closure and adds no instruction that runs.
    """
    lost = {}
    for key, was in old.items():
        now = new.get(key)
        if now is not None and set(now.co_freevars) < set(was.co_freevars):
            lost[now.co_name, now.co_firstlineno] = sorted(set(was.co_freevars) - set(now.co_freevars))
    if not lost:
        return new
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            for name in lost.get((node.name, first), ()):
                keep = ast.If(ast.Constant(False), [ast.Expr(ast.Name(name, ast.Load()))], [])
                for n in ast.walk(ast.copy_location(keep, node.body[-1])):
                    ast.copy_location(n, keep)
                node.body.append(keep)
    return _codes(compile(tree, filename, "exec", dont_inherit=True))


class Swap:
    """One target file's code as compiled from disk, and the live functions that run it."""

    def __init__(self, target, functions):
        live = [o for o in functions if target_of(o.__code__.co_filename) == target]
        self.target = target
        self.filename = live[0].__code__.co_filename if live else None
        self.code = _codes(compile(SOURCES[target], self.filename or target, "exec", dont_inherit=True))
        self.outline = _outline(SOURCES[target])
        by_qual = collections.defaultdict(list)
        for key in self.code:
            by_qual[key[0]].append(key)
        self.live = collections.defaultdict(list)  # key -> the live functions that run that code
        self.rewritten = set()  # qualnames whose live code is not a fresh compile of the file
        for fn in live:
            key = next((k for k in by_qual.get(fn.__code__.co_qualname, []) if self.code[k] == fn.__code__), None)
            if key is None:
                self.rewritten.add(fn.__code__.co_qualname)
            else:
                self.live[key].append(fn)
        self.ran = set()
        for c in ran_before:
            if c.co_flags & CO_OPTIMIZED and target_of(c.co_filename) == target:
                self.ran.update(k for k in by_qual.get(c.co_qualname, []) if self.code[k] == c)
        self.count = len(live)

    def plan(self, src):
        """``(swaps, None)``: (function, new code) pairs; or ``(None, why)`` when a swap would not be the mutant."""
        if self.filename is None:
            return None, "the tests import the file only while they run, so there is no loaded code to swap"
        try:
            if _outline(src) != self.outline:
                return None, "the mutant changes module-level or class-level code, which ran at import"
            new = _keep_closures(src, self.filename, self.code,
                                 _codes(compile(src, self.filename, "exec", dont_inherit=True)))
        except (SyntaxError, ValueError) as e:
            return None, f"the mutant does not compile: {e}"
        swaps = []
        for key, old in self.code.items():
            b = new.get(key)
            if b is None or b == old or not old.co_flags & CO_OPTIMIZED:
                continue
            if _body(old) != _body(b):
                qual = key[0]
                if key in self.ran:
                    return None, f"{qual} ran before the tests (at import or collection): what it computed then stays"
                if qual in self.rewritten:
                    return None, f"{qual} was rewritten at import (its live code is not the file's)"
                if not self.live.get(key) and "<locals>" not in qual:
                    return None, f"{qual} has no live function to swap"
            if old.co_freevars != b.co_freevars:
                return None, f"{key[0]} changes its free variables"
            swaps += [(fn, b) for fn in self.live.get(key, [])]
        return swaps, None


# --- one child -----------------------------------------------------------------------------------------------------


def _changed(code, line):
    return code in CHANGED


class Probe:
    """Per-test rows in a child: outcome, seconds, the first failure's message and evidence, whether the body ran."""

    def __init__(self):
        self.rows = {}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = (yield).get_result()
        if report.failed and CHANGED:
            r = self.rows.setdefault(report.nodeid, {"o": "passed", "s": 0.0, "ran": False})
            if "e" not in r:
                if call.excinfo is None:  # a strict xfail that passed, as the cold plugin reports it
                    kind, exc, where, msg = "xpass", "", "", "a strict xfail passed"
                else:
                    try:
                        kind, exc, where, msg = evidence(item, call.excinfo, _changed)
                    except Exception as e:  # noqa: BLE001 - evidence never breaks the run
                        kind, exc, where, msg = "unknown", type(e).__name__, "", str(e)[:160]
                r["e"] = {"test": report.nodeid, "when": report.when, "kind": kind, "exc": exc, "where": where,
                          "msg": msg, "touched": item.nodeid in TOUCHED}

    @pytest.hookimpl
    def pytest_runtest_logreport(self, report):
        r = self.rows.setdefault(report.nodeid, {"o": "passed", "s": 0.0, "ran": False})
        r["s"] += report.duration
        if report.when == "setup":
            r["setup"] = report.duration
        if report.when == "call" and (not report.skipped or hasattr(report, "wasxfail")):
            r["ran"] = True
        # What pytest's own summary counts as passed, xpassed or xfailed: an expected failure can also come from the
        # setup (`xfail(run=False)`, a fixture that fails) or the teardown, and each phase counts once.
        if (report.passed and report.when == "call") or (report.skipped and hasattr(report, "wasxfail")):
            r.setdefault("ok", set()).add(report.when)
        if report.failed and r["o"] != "failed":
            r["o"] = "failed"
            crash = getattr(report.longrepr, "reprcrash", None)
            msg = crash.message if crash is not None else " ".join(str(report.longrepr).strip().splitlines()[-1:])
            r["m"] = ("FAILED " if report.when == "call" else "ERROR ") + report.nodeid + (f" - {msg}" if msg else "")
        elif report.skipped and report.when != "teardown" and r["o"] == "passed" and not r["ran"]:
            r["o"] = "skipped"


    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logstart(self, nodeid):
        _say_now(nodeid)

    @pytest.hookimpl(trylast=True)
    def pytest_runtest_logfinish(self, nodeid):
        _say_now("")


PROBE = Probe()
NOW = None  # in a child: the file that holds the node id of the test that runs now


def _say_now(nodeid):
    if NOW is not None:
        os.ftruncate(NOW, 0)
        os.pwrite(NOW, nodeid.encode(errors="replace"), 0)


def _take(name):
    """The text of one of a child's files in ``DIR``, '' when it has none; the file goes."""
    path = os.path.join(DIR, name)
    try:
        with open(path, errors="replace") as f:
            text = f.read()
        os.unlink(path)
    except OSError:
        return ""
    return text


def _run_items(session, items, stop):
    for i, item in enumerate(items):
        nxt = items[i + 1] if i + 1 < len(items) else None
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=nxt)
        if stop and nxt is not None and PROBE.rows.get(item.nodeid, {}).get("o") == "failed":
            try:
                session._setupstate.teardown_exact(None)  # the fixtures still come down
            except Exception:  # noqa: BLE001 - the child exits next
                pass
            break


def _coverage():
    try:
        import coverage
    except ImportError:
        lib = CONFIG.get("coverage_lib")
        if not lib:
            return None, "coverage.py is not installed in the test environment"
        # srcly's own coverage.py, in this child only: its folder holds nothing else.
        sys.path.append(lib)
        try:
            import coverage
        except Exception as e:  # noqa: BLE001
            return None, f"coverage.py is not installed in the test environment, and srcly's does not load here ({e})"
    if getattr(coverage.Coverage, "current", lambda: None)() is not None:
        return None, "coverage is already measuring this run (pytest-cov), so srcly cannot measure each test"
    names = sorted(set(TARGETS) | set(NAMED) | {s.filename for s in SWAPS.values() if s.filename})
    cov = coverage.Coverage(data_file=None, config_file=False, include=names, branch=False)
    # The map needs every test that ran a line. The sys.monitoring core (the default from 3.14) records a line once,
    # under the first test's context only, so ask for the C tracer; coverage.py uses its Python tracer when the C
    # one does not load here. An older coverage.py has no core setting: it traces unless COVERAGE_CORE says sysmon.
    try:
        cov.set_option("run:core", "ctrace")
    except Exception:  # noqa: BLE001
        if os.environ.get("COVERAGE_CORE") == "sysmon":
            os.environ.pop("COVERAGE_CORE")
    return cov, None


def child(session, job):
    PROBE.rows.clear()
    by_id = {it.nodeid: it for it in session.items}
    leave = set(job.get("leave") or ())
    if job["op"] == "baseline":
        items = [it for it in session.items if it.nodeid not in leave]
        cov, why = _coverage()
        if cov is None:
            _run_items(session, items, False)
            covmap = {"none": why}
        else:
            cov.start()
            for i, item in enumerate(items):
                cov.switch_context(item.nodeid)
                item.config.hook.pytest_runtest_protocol(item=item, nextitem=items[i + 1] if i + 1 < len(items) else None)
            cov.stop()
            data = cov.get_data()
            index = {it.nodeid: i for i, it in enumerate(items)}
            files = {t: collections.defaultdict(set) for t in TARGETS}
            for name in data.measured_files():
                t = target_of(name)
                if t is not None:
                    for line, ctxs in (data.contexts_by_lineno(name) or {}).items():
                        files[t][line].update(index[c] for c in ctxs if c in index)
            # Per target file: which tests ran each line. "lines" keeps the first target's map for an older reader.
            by_file = {t: {str(k): sorted(v) for k, v in lines.items()} for t, lines in files.items()}
            covmap = {"tests": list(index), "files": by_file, "lines": by_file[TARGETS[0]]}
        return _answer(items) | {
            "coverage": covmap,
            "secs_by_test": {k: round(v["s"], 4) for k, v in PROBE.rows.items()},
            "longest_setup": round(max((v.get("setup", 0.0) for v in PROBE.rows.values()), default=0.0), 4),
            "ok_by_test": {k: len(v.get("ok", ())) for k, v in PROBE.rows.items()},
            "whys": {k: v["m"] for k, v in PROBE.rows.items() if v["o"] == "failed" and "m" in v},
            "files": sorted({str(by_id[k].path) for k, v in PROBE.rows.items() if v["ran"] and k in by_id}),
        }
    if job.get("src") is not None:  # no source: the same tests, unmutated (a check of a kill, or a parallel probe)
        swap = SWAPS.get(os.path.realpath(job["file"])) if job.get("file") else SWAPS[TARGETS[0]]
        if swap is None:
            return {"error": f"{job['file']} is not a target of this session"}
        swaps, why = swap.plan(job["src"])
        if swaps is None:
            return {"refused": why}
        for fn, code in swaps:
            if _body(fn.__code__) != _body(code):  # not a function the mutant only moved down a line
                CHANGED.update([code, *_codes(code).values()])
        for fn, code in swaps:
            fn.__code__ = code
    items = [it for it in session.items if it.nodeid not in leave] if job.get("tests") is None else [by_id[t] for t in job["tests"] if t in by_id]
    _run_items(session, items, job.get("stop", True))
    return _answer(items)


def _answer(items):
    rows = PROBE.rows
    failed = [k for k, v in rows.items() if v["o"] == "failed"]
    out = {"failed": failed, "why": rows[failed[0]].get("m", failed[0]) if failed else "",
           "passed": sum(len(v.get("ok", ())) for v in rows.values()),
           "ran": sum(1 for v in rows.values() if v["ran"]), "tests_run": len(rows), "listed": len(items)}
    if CHANGED and failed:
        out["evidence"] = [rows[k]["e"] for k in failed if "e" in rows[k]]
    return out


# --- the loop ------------------------------------------------------------------------------------------------------

SWAPS = {}  # target file -> Swap
running = {}  # pid -> (job, deadline)


def _family(pids):
    """Every descendant of ``pids``, in any process group or session: a test's helper that called ``setsid`` is still
    its child. Read before the kill, since a killed child's children move to init."""
    try:
        import subprocess

        out = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=10).stdout
    except Exception:  # noqa: BLE001 - the process groups still die
        return set()
    kids = collections.defaultdict(list)
    for line in out.splitlines():
        try:
            pid, ppid = map(int, line.split())
        except ValueError:
            continue
        kids[ppid].append(pid)
    found, todo = set(), list(pids)
    while todo:
        for kid in kids[todo.pop()]:
            if kid not in found:
                found.add(kid)
                todo.append(kid)
    return found


def _kill(pids):
    extra = _family(pids)
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    for pid in extra:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _kill_children(signum=None, frame=None):
    _kill(list(running))
    if signum is not None:
        os._exit(128 + signum)


def _temp(job):
    return os.path.join(CONFIG["temp"], f"w{job['id']}") if CONFIG.get("temp") else None


def _own_temp(session, path):
    """In a child: its own temp folder, unless the project set ``tempfile.tempdir`` itself."""
    if tempfile.tempdir in (None, os.path.abspath(os.environ.get("TMPDIR") or "/")):
        tempfile.tempdir = None
    os.environ["TMPDIR"] = path
    factory = getattr(session.config, "_tmp_path_factory", None)
    if factory is not None and hasattr(factory, "_given_basetemp"):
        factory._given_basetemp, factory._basetemp = pathlib.Path(path, "pt"), None


def _clear(path):
    shutil.rmtree(path, ignore_errors=True)
    if os.path.isdir(path):  # a test made a folder read-only
        for at, _, _ in os.walk(path):
            try:
                os.chmod(at, 0o700)
            except OSError:
                pass
        shutil.rmtree(path, ignore_errors=True)


def _size(path):
    total = 0
    for at, _, names in os.walk(path):
        for name in names:
            try:
                total += os.lstat(os.path.join(at, name)).st_blocks * 512
            except OSError:
                pass
    return total


def _low(job):
    if not job.get("floor"):
        return False
    st = os.statvfs(DIR)
    return st.f_bavail * st.f_frsize < job["floor"]


def _full(job, wrote=0):
    say({"id": job["id"], "disk": True, "wrote": wrote, "error": "the disk is almost full"})


def _own_group():
    """
    In a new child: lead a process group. Its parent asks for the same at the same moment, and about one time in 200 macOS
    then refuses one of them (EPERM) though the group is made.
    """
    try:
        os.setpgid(0, 0)
    except OSError:
        if os.getpgrp() != os.getpid():
            raise


class Ends:
    """
    Wakes the loop as soon as a child ends, where a look every 20 ms leaves its place empty for 10 ms on average. Off
    (the loop then only looks) when the project's own code already watches its children or its signals.
    """

    def __init__(self):
        self.fd = self._in = None
        was = signal.getsignal(signal.SIGCHLD)
        if was not in (signal.SIG_DFL, signal.SIG_IGN):
            return
        out, self._in = os.pipe()
        os.set_blocking(out, False)
        os.set_blocking(self._in, False)
        try:
            before = signal.set_wakeup_fd(self._in, warn_on_full_buffer=False)
        except ValueError:  # not the main thread
            before = None
        if before != -1:
            if before is not None:
                signal.set_wakeup_fd(before)
            os.close(out)
            os.close(self._in)
            return
        self.was = was
        signal.signal(signal.SIGCHLD, lambda *_: None)
        self.fd = out

    def seen(self):
        try:
            os.read(self.fd, 4096)
        except BlockingIOError:
            pass

    def off(self):
        """In a child: the tests see the signals as the project left them."""
        if self.fd is not None:
            signal.set_wakeup_fd(-1)
            signal.signal(signal.SIGCHLD, self.was)
            os.close(self.fd)
            os.close(self._in)


def _launch(session, job, ends):
    global NOW
    path = os.path.join(DIR, f"{job['id']}.json")
    if _temp(job):
        os.makedirs(_temp(job), exist_ok=True)
    pid = os.fork()
    if pid == 0:
        try:
            _own_group()
            ends.off()
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            null = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(null, fd)
            os.close(IN)
            os.close(OUT)
            NOW = os.open(os.path.join(DIR, f"{job['id']}.now"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            if faulthandler.is_enabled():  # as pytest sets it; its stack goes to this child's own file
                faulthandler.enable(open(os.path.join(DIR, f"{job['id']}.fault"), "w"))  # noqa: SIM115 - open until exit
            if _temp(job):
                _own_temp(session, _temp(job))
            t = time.perf_counter()
            res = child(session, job)
            res["secs"] = round(time.perf_counter() - t, 3)
        except BaseException as e:  # noqa: BLE001
            res = {"error": f"{type(e).__name__}: {e}"}
        try:
            with open(path + ".tmp", "w") as f:
                json.dump(res, f)
            os.replace(path + ".tmp", path)
        finally:
            os._exit(0)
    try:
        os.setpgid(pid, pid)  # also here: the timeout may fire before the child ran setpgid
    except OSError:
        pass
    job["_began"] = time.monotonic()
    running[pid] = (job, job["_began"] + float(job.get("timeout") or 600))


def _end_group(pid):
    """Kill what a reaped child left in its group (``reaper.left_group``'s rule: no process has the group's id now)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        try:
            os.killpg(pid, signal.SIGKILL)  # a test's helpers, and pool workers that `os._exit` never joined
        except OSError:
            pass


def _stalled(job, now):
    """Whether the job's child has been in one test longer than ``stall``: it writes each test's start and end."""
    try:
        st = os.stat(os.path.join(DIR, f"{job['id']}.now"))
    except OSError:
        return False
    if st.st_mtime_ns != job.get("_seen"):
        job["_seen"], job["_since"] = st.st_mtime_ns, now
    return st.st_size > 0 and now - job["_since"] > float(job["stall"])


def _forget(job):
    for name in ("now", "fault"):
        _take(f"{job['id']}.{name}")
    if _temp(job):
        _clear(_temp(job))


def _reap(pid, status):
    _end_group(pid)
    job, _ = running.pop(pid)
    path = os.path.join(DIR, f"{job['id']}.json")
    try:
        with open(path) as f:
            res = json.load(f)
        os.unlink(path)
    except (OSError, ValueError):
        code = os.waitstatus_to_exitcode(status)
        res = {"error": f"the pytest child died before it reported (exit {code})",
               "crash": {"exit": code, "test": _take(f"{job['id']}.now"), "output": _take(f"{job['id']}.fault")[-4000:]}}
    _forget(job)
    say({"id": job["id"], **res})


def serve(session):
    global JOBS
    signal.signal(signal.SIGTERM, _kill_children)
    pending, buf, open_in = collections.deque(), b"", True
    looked = 0.0
    ends = Ends()
    while open_in or running:
        while pending and len(running) < JOBS:
            if _low(pending[0]):
                if running:
                    break  # what ends soon gives its temp folder back
                _full(pending.popleft())
                continue
            _launch(session, pending.popleft(), ends)
        wait = 0.02 if running else None
        listen = [fd for fd in (IN if open_in else None, ends.fd) if fd is not None]
        if listen:
            ready, _, _ = select.select(listen, [], [], wait)
            if ends.fd in ready:
                ends.seen()
            if open_in and IN in ready:
                data = os.read(IN, 1 << 20)
                if not data:  # srcly closed the pipe: it is done, or gone
                    open_in = False
                    pending.clear()
                    _kill_children()
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    job = json.loads(line)
                    if job.get("op") == "jobs":  # srcly found the tests unsafe to run side by side
                        JOBS = max(1, int(job["n"]))
                        say({"id": job["id"], "jobs": JOBS})
                    else:
                        pending.append(job)
        else:
            time.sleep(wait)
        while running:
            pid, status = os.waitpid(-1, os.WNOHANG)
            if pid == 0:
                break
            if pid in running:
                _reap(pid, status)
        now = time.monotonic()
        if now - looked > 0.2:
            looked = now
            watched = [pid for pid, (job, _) in running.items() if job.get("floor")]
            if watched and _low(running[watched[0]][0]):
                # Stop the child that wrote the most: the others can go on when that frees enough.
                wrote = {pid: _size(_temp(running[pid][0]) or "") for pid in watched}
                pid = max(wrote, key=wrote.get)
                _kill([pid])
                os.waitpid(pid, 0)
                job, _ = running.pop(pid)
                _forget(job)
                _full(job, wrote[pid])
        for pid, (job, deadline) in list(running.items()):
            stalled = bool(job.get("stall")) and _stalled(job, now)
            if stalled or now > deadline:
                _kill([pid])
                os.waitpid(pid, 0)
                running.pop(pid)
                test = _take(f"{job['id']}.now")
                _forget(job)
                say({"id": job["id"], "timeout": True, "stalled": stalled, "test": test, "secs": round(now - job["_began"], 3)})


class Session:
    @pytest.hookimpl(tryfirst=True)
    def pytest_runtestloop(self, session):
        global SWAPS, said
        _stop_watching()
        said = True
        config = session.config
        if getattr(config.option, "numprocesses", None) or getattr(config.option, "dist", "no") != "no":
            say({"error": "pytest-xdist runs the tests in its own workers; the warm session cannot fork them"})
            return True
        if session.testsfailed:
            reports = config.pluginmanager.get_plugin("terminalreporter")
            errs = (reports.stats.get("error", []) if reports else [])[:1]
            text = getattr(errs[0], "longreprtext", "") if errs else ""
            say({"error": f"{session.testsfailed} errors while pytest collected the tests: " + text.strip()[-1500:]})
            return True
        functions = [o for o in gc.get_objects() if isinstance(o, types.FunctionType) and is_target(o.__code__.co_filename)]
        SWAPS = {t: Swap(t, functions) for t in TARGETS}
        if CHANGES:
            TOUCHED.update(it.nodeid for it in session.items if touched(it, CHANGES))
        say({"ready": True, "collected": len(session.items), "live": sum(s.count for s in SWAPS.values()),
             "imported": all(s.filename is not None for s in SWAPS.values()),
             "ran_before": sorted({k[0] for s in SWAPS.values() for k in s.ran}),
             "rewritten": sorted({q for s in SWAPS.values() for q in s.rewritten}),
             "watched": WATCHED, "python": sys.version.split()[0], "touched": sorted(TOUCHED)})
        serve(session)
        return True


code = pytest.main(CONFIG["args"], plugins=[Session(), PROBE])
_stop_watching()
if not said:
    try:
        with open(CONFIG["log"], errors="replace") as f:
            tail = f.read()[-1500:]
    except OSError:
        tail = ""
    say({"error": f"pytest exited with {int(code)} before it ran a test: {tail.strip()}"})
