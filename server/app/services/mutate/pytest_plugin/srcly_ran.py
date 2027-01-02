"""
srcly mutate's pytest plugin (``-p srcly_ran``): appends the path of each test file that has a test that ran to the
file ``$SRCLY_RAN`` names (#718). A test ran when its body was called and did not skip (an expected failure,
``xfail``, ran): config such as ``addopts = -k ...`` deselects tests, and a ``skip`` mark or ``pytest.skip()`` skips
them. The file is ``item.path``, the one pytest collected the test from: not where an inherited method is defined,
and not parsed from the node id, which has no file part for a test outside the rootdir. One line per test, appended,
so pytest-xdist's workers do not overwrite each other; srcly reads the lines as a set. It also appends the node id of
each test that failed or errored (in setup, call or teardown) to the file ``$SRCLY_FAILED`` names, so a kill names its
tests.

Crashes: the file ``$SRCLY_NOW`` names holds the node id of the test that runs now, empty between tests, and the file
``$SRCLY_DONE`` names appears when pytest's session ends. A process that left the first and not the second died before
it gave a result, in the test the first one names.

The cache: pytest keeps its own (``.pytest_cache``) in the empty folder ``$SRCLY_PYTEST_CACHE`` names, so ``--lf`` in
the project's ``addopts`` cannot pick the tests from what another mutant's run failed.

Which tests run: when ``$SRCLY_ONLY`` holds a node id, pytest collects as it would and runs only that test. The JSON
file ``$SRCLY_LEAVE_OUT`` names maps the node ids it leaves out to why.

What the tests can import: on import, one JSON line with this Python's ``sys.path`` and its own file is appended to
the file ``$SRCLY_PATHS`` names, so ``--resume`` can tell when an installed package changed.

Kill evidence: when ``$SRCLY_EVIDENCE`` names a file, each failing test's first failure is appended to it as one JSON
line, ``{"test", "when", "kind", "exc", "where", "msg", "touched"}``, in the order the tests failed, where ``kind`` is
what `evidence` decides (``xpass`` for a strict xfail that passed: no exception to read). The
mutated function is the lines ``$SRCLY_SPAN`` (``a-b``) of the file ``$SRCLY_TARGET``, in the mutated file; the tests
the change touched come from the JSON file ``$SRCLY_TOUCHED`` names (``{real path: [changed lines]}``). The warm pytest
session imports `evidence` and `touched` from here. This file imports nothing from srcly.
"""

import inspect
import json
import os
import re
import sys

import pytest


def _python():
    """The paths of this Python: its own, each one that its links lead to (``platform`` stops before a linked folder), the real one."""
    at, found = sys.executable, []
    while at and at not in found:
        found.append(at)
        if os.path.islink(at):
            at = os.path.normpath(os.path.join(os.path.dirname(at), os.readlink(at)))
    return found + [os.path.realpath(at)] if at else []


PYTHON = _python()  # kept from the start: a test may set another ``sys.executable``
# System programs that read nothing of the project, by their full path, and the arguments they may have (None: any).
# Those with a list are what Python's own ``platform``, ``uuid`` and ``ctypes.util`` start; with others they may read a file.
HARMLESS = {
    **{folder + "/" + name: None for folder in ("/usr/bin", "/bin") for name in ("uname", "sw_vers", "nproc", "whoami")},
    "/usr/bin/file": [["-b", p] for p in PYTHON],
    **{folder + "/ifconfig": [[], ["-a"], ["-av"]] for folder in ("/sbin", "/usr/sbin")},
    **{folder + "/ip": [["link"]] for folder in ("/sbin", "/usr/sbin", "/usr/bin", "/bin")},
    "/sbin/ldconfig": [["-p"]],
}


def _harmless(exe, argv, env):
    """True when ``subprocess`` starts one of them for ``exe``: a project's own ``uname`` that comes first on PATH is not one."""
    if not os.path.dirname(exe):
        for folder in os.get_exec_path(env):
            path = os.path.join(folder, exe)
            if not os.path.isabs(folder) or os.access(path, os.X_OK):
                break
        else:
            return False
        exe = path
    name, *words = [os.fsdecode(a) for a in argv]
    if exe not in HARMLESS or os.path.basename(name) != os.path.basename(exe):  # one file may hold many tools, and go by the name
        return False
    # $MAGIC names a file that ``file`` reads too.
    return HARMLESS[exe] is None or words in HARMLESS[exe] and "MAGIC" not in map(os.fsdecode, os.environ if env is None else env)


def _watch(paths):
    """
    Says in the file ``paths`` what this Python is, and then each thing it reads that ``--resume`` has no hash of: a
    file or folder outside the copy, its imports and the system's own, a connection, a program that it starts. A
    Python cannot take an audit hook back, so ``stop`` only ends its notes.
    """
    import tempfile

    def say(**what):
        with open(paths, "a") as f:
            f.write(json.dumps(what) + "\n")

    own = [os.path.dirname(paths), sys.prefix, sys.base_prefix, sys.exec_prefix, tempfile.gettempdir(),
           os.environ.get("PYTEST_DEBUG_TEMPROOT"), "/dev", "/etc", "/proc", "/sys", "/usr", "/System", "/Library", "/private/etc",
           "/private/var/db", *(p for p in sys.path if os.path.isabs(p))]
    known = tuple({x.rstrip("/") + "/" for p in own if p and p != "/" for x in (os.path.abspath(p), os.path.realpath(p))})
    seen, busy = set(), []

    def note(kind, what):
        if (kind, what) not in seen:
            seen.add((kind, what))
            say(**{kind: what})

    def hook(event, args):
        if busy or event not in EVENTS:
            return
        busy.append(1)  # what follows opens a file itself
        try:
            if event in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.system"):
                exe = os.fsdecode(args[0])
                if event == "subprocess.Popen" and _harmless(exe, args[1], args[3]):
                    return
                if event == "os.posix_spawn" and os.path.dirname(exe) and _harmless(exe, *args[1:3]):
                    return
                note("started", os.path.basename(exe).split()[0])
            elif event == "socket.connect":
                note("reached", str(args[1])[:200])
            elif isinstance(args[0], (str, bytes, os.PathLike)):
                if event == "open":
                    writes = args[1] is not None and not set("r+") & set(args[1]) or (args[2] or 0) & os.O_ACCMODE == os.O_WRONLY
                    if writes:
                        return
                path = os.path.abspath(os.fsdecode(args[0]))
                if event == "sqlite3.connect" and os.fsdecode(args[0]) in ("", ":memory:"):
                    return
                if not (path + "/").startswith(known) and not (os.path.realpath(path) + "/").startswith(known) and os.path.lexists(path):
                    note("read", path)
        except Exception:  # noqa: BLE001 - a hook that raises would change what the test sees
            note("read", "something srcly could not name")
        finally:
            busy.clear()

    say(path=sys.path, exe=sys.executable)
    sys.addaudithook(hook)


EVENTS = {"open", "os.listdir", "os.scandir", "sqlite3.connect", "subprocess.Popen", "os.exec", "os.posix_spawn", "os.system", "socket.connect"}
if _paths := os.environ.pop("SRCLY_PATHS", None):  # popped: a Python that a test starts says nothing
    _watch(_paths)

# A test checked the result, or saw the mutated function raise: a kill with one of these is strong. "in-test" (the
# test choked on the result in its own code) is an error raised after the function returned, so it stays weak: a test
# that unpacks rows can crash on an extra row that no assertion checks.
STRONG = ("assert", "through")
CLAIM = ("assert",)  # a test asserted on the result: a touched test with this claims the kill
TIMEOUT = re.compile(r"^Timeout \(>[\d.]+s\) from pytest-timeout")
LIBRARY = re.compile(r"[\\/](?:site-packages|dist-packages|\.venv|venv)[\\/]")


def _in_repo(path, root):
    """A file of the project under pytest's rootdir: not the standard library, not an installed package."""
    real = os.path.realpath(path)
    return not os.path.relpath(real, root).startswith("..") and not LIBRARY.search(real)


def _test_file(path, item):
    """A file of the tests: the item's own, a conftest.py, a test_*.py or *_test.py, or one under a tests/ or test/
    folder of pytest's rootdir."""
    real = os.path.realpath(path)
    if real == os.path.realpath(str(item.path)):
        return True
    base = os.path.basename(real)
    if base == "conftest.py" or (base.startswith("test_") and base.endswith(".py")) or base.endswith("_test.py"):
        return True
    rel = os.path.relpath(real, os.path.realpath(str(item.config.rootpath)))
    return not rel.startswith("..") and any(p in ("tests", "test") for p in rel.split(os.sep)[:-1])


def _frames(tb):
    while tb is not None:
        yield tb.tb_frame.f_code, tb.tb_lineno
        tb = tb.tb_next


def _through(value, tb, changed, seen):
    """Whether ``value``'s traceback, the one it was raised from (``raise X from e``) or a member of an exception
    group passes through a changed function. The implicit ``__context__`` is not followed: an error raised while
    another was handled is not caused by it."""
    if value is None or id(value) in seen or len(seen) > 20:
        return False
    seen.add(id(value))
    if any(changed(c, ln) for c, ln in _frames(tb)):
        return True
    if _through(value.__cause__, getattr(value.__cause__, "__traceback__", None), changed, seen):
        return True
    return any(_through(e, e.__traceback__, changed, seen) for e in getattr(value, "exceptions", ()) or ()
               if isinstance(e, BaseException))


try:
    from _pytest.outcomes import Failed as _FAILED
except ImportError:  # pragma: no cover - a pytest without the outcomes module
    _FAILED = None


def evidence(item, excinfo, changed):
    """
    What one failure says about the mutant: ``(kind, exc, where, msg)``. ``changed(code, line)`` says whether a frame
    runs a function the mutant changed. The innermost project frame is the deepest frame in a file under pytest's
    rootdir that is not an installed package (so ``unittest``'s ``assertEqual``, a mock's ``assert_called_with``,
    ``pytest.raises`` and ``numpy.testing`` count as the test that called them).

    - ``assert``: an ``AssertionError`` or pytest's ``Failed`` (``pytest.fail``, "DID NOT RAISE") whose innermost
      project frame is a file of the tests: the test checked a value and it was wrong.
    - ``through``: another exception whose traceback (or one it was raised from, or a member of an exception group)
      passes through a changed function: the mutant crashed, or let an error out, under a test that expected none.
    - ``in-test``: another exception whose innermost project frame is a file of the tests: the test itself choked on
      the result (``None.deployment``). Weak: an error after the function returned.
    - ``timeout``: pytest-timeout stopped the test.
    - ``downstream``: an error raised by other product code after the changed function returned.
    """
    value = excinfo.value
    exc = type(value).__name__
    msg = " ".join(str(value).split())[:160]
    frames = list(_frames(excinfo.tb))
    # The copy's Git root when srcly gave it: pytest's rootdir can be a sub-project, which would make sibling product
    # code look installed.
    root = os.path.realpath(os.environ.get("SRCLY_ROOT") or str(item.config.rootpath))
    repo = [(c, ln) for c, ln in frames if _in_repo(c.co_filename, root)]
    inner = repo[-1] if repo else (frames[-1] if frames else None)
    where = f"{os.path.basename(inner[0].co_filename)}:{inner[1]}" if inner else ""
    raised = frames[-1][0].co_filename if frames else ""
    if exc == "Failed" and (TIMEOUT.match(msg) or os.path.basename(raised) == "pytest_timeout.py"):
        return "timeout", exc, where, msg
    in_test = bool(repo) and _test_file(repo[-1][0].co_filename, item)
    # pytest reports ``Failed.__module__`` as "builtins", so test the class, not its module string.
    asserted = isinstance(value, AssertionError) or (_FAILED is not None and isinstance(value, _FAILED))
    if asserted and in_test:
        return "assert", exc, where, msg
    if _through(value, excinfo.tb, changed, set()):
        return "through", exc, where, msg
    if in_test:
        return "in-test", exc, where, msg
    return "downstream", exc, where, msg


def _span(item):
    """The real path and lines of the test's function, decorators included; None when it has no source."""
    obj = getattr(item, "obj", None)
    obj = getattr(obj, "__func__", obj)
    try:
        lines, start = inspect.getsourcelines(obj)
        path = inspect.getsourcefile(obj)
    except Exception:  # noqa: BLE001 - no source (OSError, TypeError, IndexError): not a touched test
        return None
    if not path:
        return None
    return os.path.realpath(path), start, start + len(lines) - 1


def touched(item, changes):
    """Whether the change touched the test: ``changes`` maps a real path to its changed lines."""
    if not changes:
        return False
    span = _span(item)
    if span is None:
        return False
    path, a, b = span
    return any(a <= ln <= b for ln in changes.get(path, ()))


_CHANGES = None


def _changes():
    global _CHANGES
    if _CHANGES is None:
        _CHANGES = {}
        name = os.environ.get("SRCLY_TOUCHED")
        if name:
            try:
                with open(name) as f:
                    _CHANGES = {k: set(v) for k, v in json.load(f).items()}
            except (OSError, ValueError):
                pass
    return _CHANGES


def _cold_changed():
    target = os.environ.get("SRCLY_TARGET")
    span = os.environ.get("SRCLY_SPAN", "")
    try:
        a, b = (int(x) for x in span.split("-"))
    except ValueError:
        a = b = None
    real = os.path.realpath(target) if target else None
    names = {}

    def changed(code, line):
        if real is None or a is None:
            return False
        hit = names.get(code.co_filename)
        if hit is None:
            hit = names[code.co_filename] = os.path.realpath(code.co_filename) == real
        return hit and a <= line <= b

    return changed


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    only, leave = os.environ.get("SRCLY_ONLY"), {}
    if name := os.environ.get("SRCLY_LEAVE_OUT"):
        with open(name) as f:
            leave = json.load(f)
    out = [it for it in items if it.nodeid in leave or only and it.nodeid != only]
    if out:
        gone = set(map(id, out))
        items[:] = [it for it in items if id(it) not in gone]
        config.hook.pytest_deselected(items=out)


@pytest.hookimpl(tryfirst=True)  # before the cache plugin reads the folder in its own: a later plugin's goes first
def pytest_configure(config):
    cache = os.environ.get("SRCLY_PYTEST_CACHE")
    if cache and config.pluginmanager.hasplugin("cacheprovider") and hasattr(config, "_inicache"):
        config._inicache["cache_dir"] = cache
    for name in ("SRCLY_RAN", "SRCLY_FAILED"):
        if out := os.environ.get(name):
            open(out, "a").close()  # the plugin loaded: an empty file means no test ran, or none failed


def _say_now(nodeid):
    name = os.environ.get("SRCLY_NOW")
    if name:
        with open(name, "w") as f:
            f.write(nodeid)


@pytest.hookimpl(trylast=True)
def pytest_sessionstart():
    _say_now("")  # from here on pytest ends with pytest_sessionfinish


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logstart(nodeid):
    _say_now(nodeid)


@pytest.hookimpl(trylast=True)
def pytest_runtest_logfinish(nodeid):
    _say_now("")


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    done = os.environ.get("SRCLY_DONE")
    if done and not hasattr(session.config, "workerinput"):  # not one of pytest-xdist's workers
        open(done, "a").close()


_reported = set()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    out = os.environ.get("SRCLY_RAN")
    if out and report.when == "call" and (not report.skipped or hasattr(report, "wasxfail")):
        with open(out, "a") as f:
            f.write(f"{item.path}\n")
    failed = os.environ.get("SRCLY_FAILED")
    if failed and report.failed:
        with open(failed, "a") as f:
            f.write(f"{report.nodeid}\n")
    ev = os.environ.get("SRCLY_EVIDENCE")
    if ev and report.failed and report.nodeid not in _reported:
        _reported.add(report.nodeid)
        try:
            kind, exc, where, msg = (evidence(item, call.excinfo, _cold_changed()) if call.excinfo is not None
                                     else ("xpass", "", "", "a strict xfail passed"))
            row = {"test": report.nodeid, "when": report.when, "kind": kind, "exc": exc, "where": where, "msg": msg,
                   "touched": touched(item, _changes())}
        except Exception as e:  # noqa: BLE001 - evidence never breaks the run
            row = {"test": report.nodeid, "when": report.when, "kind": "unknown", "exc": type(e).__name__,
                   "where": "", "msg": str(e)[:160], "touched": False}
        with open(ev, "a") as f:
            f.write(json.dumps(row) + "\n")
