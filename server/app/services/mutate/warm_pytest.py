"""srcly mutate's warm pytest worker: a fork server, run with the project's own interpreter.

argv: ``<root> [<root> ...] -- <module> ...``. The parent imports pytest and the given third-party
modules once, then checks that no module it holds comes from a root (the copy or the checkout): a
mutant must be imported fresh. Each stdin line ``{"args", "timeout"}`` forks a child that runs
``pytest.main(args)`` in its own process group and imports the code under test from disk.
Prints ``@@<json>`` lines: ``{ready}`` or ``{error}`` once, then ``{code, out}`` or ``{timeout}`` per job.
This file imports nothing from srcly.
"""

import importlib
import io
import json
import os
import select
import signal
import sys
import sysconfig
import time


def say(obj):
    sys.stdout.write("@@" + json.dumps(obj) + "\n")
    sys.stdout.flush()


sep = sys.argv.index("--")
roots = [os.path.realpath(r) + os.sep for r in sys.argv[1:sep]]
sys.path.insert(0, os.getcwd())
import pytest  # noqa: E402

for mod in sys.argv[sep + 1 :]:
    try:
        importlib.import_module(mod)
    except BaseException:  # noqa: BLE001 - a module that fails to load is left to the child
        pass

# The interpreter's own files (a .venv inside the checkout) are not project code. The copy's .venv is a folder
# of links to the checkout's entries (#712), so its site-packages resolve outside sys.prefix: read each path.
env = {os.path.realpath(p) + os.sep for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, *sysconfig.get_paths().values())}


def project(path):
    path = os.path.realpath(path)
    return any(path.startswith(r) for r in roots) and not any(path.startswith(e) for e in env)


held = sorted(name for name, m in list(sys.modules.items()) if getattr(m, "__file__", None) and project(m.__file__))
if held:
    say({"error": "the warm parent imported code from the project: " + ", ".join(held[:5])})
    sys.exit(2)
child = 0


def stop(signum, frame):
    # srcly is stopping: take the running child's process group down too (it has its own).
    if child:
        try:
            os.killpg(child, signal.SIGKILL)
        except OSError:
            pass
    os._exit(128 + signum)


signal.signal(signal.SIGTERM, stop)
say({"ready": True})

for line in sys.stdin:
    job = json.loads(line)
    r, w = os.pipe()
    pid = child = os.fork()
    if pid == 0:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        os.setpgid(0, 0)
        os.close(r)
        buf = io.StringIO()
        sys.stdout = sys.stderr = buf
        try:
            code = int(pytest.main(job["args"]))
        except SystemExit as e:
            code = int(e.code or 0) if isinstance(e.code, int) or e.code is None else 3
        except BaseException as e:  # noqa: BLE001
            code = 3
            buf.write(repr(e))
        os.write(w, json.dumps({"code": code, "out": buf.getvalue()[-8000:]}).encode())
        os._exit(0)
    os.close(w)
    try:
        os.setpgid(pid, pid)  # also here: the timeout may fire before the child ran setpgid
    except OSError:
        pass
    deadline = time.time() + job["timeout"]
    chunks, timed_out = [], False
    while True:
        left = deadline - time.time()
        if left <= 0:
            timed_out = True
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            break
        ready, _, _ = select.select([r], [], [], left)
        if ready:
            data = os.read(r, 65536)
            if not data:
                break
            chunks.append(data)
    os.close(r)
    os.waitpid(pid, 0)
    child = 0
    if timed_out:
        say({"timeout": True})
        continue
    try:
        say(json.loads(b"".join(chunks) or b"{}"))
    except ValueError:
        say({"code": 3, "out": "the pytest child died before it reported"})
