"""
Which lines of the mutated files a ``--probe`` command runs: Python loads this file at the start of every process that
has its folder on ``PYTHONPATH``, behind ``uv run`` and in child processes too. It imports nothing from srcly and prints
nothing.

``SRCLY_REACH`` names a folder and ``SRCLY_REACH_FILES`` the mutated files (real paths, ``os.pathsep`` between them).
Each process appends to a file of its own, as things happen, so a crash or ``os._exit`` loses nothing:

- ``L <n> <line>``: line <line> of file <n> ran;
- ``O <n> <path>``: another file with the same name and folder as file <n> was loaded (an installed copy);
- ``X <word>``: the process started a program this file cannot watch.
"""

import os
import sys


def _watch(folder, files):
    names = {}  # a code object's file name -> the index of the mutated file it is, or -1
    wanted = {path: n for n, path in enumerate(files)}
    tails = {os.path.join(*path.split(os.sep)[-2:]): n for n, path in enumerate(files)}
    seen = set()
    out = {}  # pid -> this process's file: a forked child opens its own

    def say(line):
        pid = os.getpid()
        if pid not in out:
            out[pid] = os.open(os.path.join(folder, "%d.txt" % pid), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.write(out[pid], (line + "\n").encode("utf-8", "surrogateescape"))

    def which(name):
        if name not in names:
            real = os.path.realpath(name)
            names[name] = n = wanted.get(real, -1)
            tail = os.path.join(*real.split(os.sep)[-2:]) if name.endswith(".py") else ""
            if n < 0 and tail in tails:
                say("O %d %s" % (tails[tail], real))
        return names[name]

    def ran(name, line):
        if (name, line) not in seen:
            seen.add((name, line))
            say("L %d %d" % (which(name), line))

    def audit(event, args):
        # A child that is Python loads this file again, unless its flags leave the environment or `site` out.
        try:
            if event == "subprocess.Popen":
                words = args[1] if isinstance(args[1], (list, tuple)) else [args[1]]
                words = [os.fsdecode(w) for w in words] or [os.fsdecode(args[0])]
                env = args[3]
                python = os.path.basename(words[0]).lower().startswith("python")
                flags = [w for w in words[1:3] if w.startswith("-") and not w.startswith("--") and w not in ("-c", "-m")]
                if not python or any(set(w) & set("IES") for w in flags) or (env is not None and "SRCLY_REACH" not in env):
                    say("X %s" % os.path.basename(words[0]).replace("\n", " "))
            elif event in ("os.system", "os.exec", "os.posix_spawn"):
                say("X %s" % event)
        except Exception:
            say("X a program")

    say("P")
    sys.addaudithook(audit)
    mon = getattr(sys, "monitoring", None)
    tool = next((t for t in (4, 3, 5) if mon.get_tool(t) is None), None) if mon is not None else None
    if tool is not None:
        mon.use_tool_id(tool, "srcly probe")
        on = mon.events

        def start(code, offset):
            if which(code.co_filename) >= 0:
                mon.set_local_events(tool, code, on.LINE)
            return mon.DISABLE

        def line(code, number):
            ran(code.co_filename, number)
            return mon.DISABLE

        mon.register_callback(tool, on.PY_START, start)
        mon.register_callback(tool, on.LINE, line)
        mon.set_events(tool, on.PY_START)
        return
    import threading

    def local(frame, event, arg):
        if event == "line":
            ran(frame.f_code.co_filename, frame.f_lineno)
        return local

    def call(frame, event, arg):
        return local if which(frame.f_code.co_filename) >= 0 else None

    sys.settrace(call)
    threading.settrace(call)


if os.environ.get("SRCLY_REACH"):
    _watch(os.environ["SRCLY_REACH"], os.environ["SRCLY_REACH_FILES"].split(os.pathsep))

# The environment may have a sitecustomize of its own, which this one hid. This folder leaves ``sys.path``: a child process
# finds it through the environment again.
_here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != _here]
_mine = sys.modules.pop("sitecustomize", None)
try:
    import sitecustomize  # noqa: F401
except ImportError:
    if _mine is not None:
        sys.modules["sitecustomize"] = _mine
