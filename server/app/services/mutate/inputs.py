"""
What the tests of a ``srcly mutate`` run can read, as hashes: two runs with the same inputs give the same verdicts, as
far as srcly can tell, so ``resume.py`` keeps a recorded result only when every one of them is the same.

- ``files``: every file of the run's copy, by its bytes, and where each link points.
- ``packages``: what the copy's links lead to outside it (installed packages, a workspace package, the interpreter),
  every folder on the tests' ``sys.path`` and every editable install. There can be 100,000 of these files, so each
  counts by its size and its times. The change time moves with every write and cannot be set, so an edit always shows;
  a reinstall of the same version shows too.
- ``programs``: what the words of the command and ``node`` are on ``PATH``.
- ``env``: each environment variable. ``system``: the operating system. ``srcly``: its code and what it runs on.
- ``tests`` (the files that ran) and ``timeout``.

A pytest run also says what else its tests read while nothing was changed (``unknown``): a file somewhere else, a
connection, a program. srcly has no hash of that, so it keeps no result of such a run.

Hashes are keyed with a random key kept beside the records, so a record that is passed on does not give away a short
value. No value of a variable and no content of a file is written.
"""

from __future__ import annotations

import collections
import functools
import hashlib
import json
import os
import platform
import secrets
import shutil
import stat
import sys
from pathlib import Path

from app.services.mutate import caller, runners

NOT_READ = {  # which terminal a run was started from, and a setting of srcly's that the tests do not get
    runners.FLOOR_VAR, "_", "SHLVL", "PWD", "OLDPWD", "TERM_SESSION_ID", "ITERM_SESSION_ID", "WINDOWID", "TMUX_PANE"}
CACHES = {".vite", ".vite-temp", ".vitest", ".cache"}  # in a node_modules folder: a tool's own cache
MOST = 1_000_000  # installed files srcly looks at
APP = Path(__file__).resolve().parents[2]


def key_file() -> Path:
    return caller.cache_dir().parent / "mutate-key"


def _key() -> bytes:
    file = key_file()
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(secrets.token_bytes(32))
    except OSError:
        pass  # there already, or a cache srcly cannot write: then there is no record either
    try:
        return file.read_bytes()[:64] or secrets.token_bytes(32)
    except OSError:
        return secrets.token_bytes(32)


class Hasher:
    def __init__(self) -> None:
        self.key = _key()

    def __call__(self, data: bytes | str) -> str:
        data = data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data
        return hashlib.blake2b(data, key=self.key, digest_size=12).hexdigest()


def files(copy: Path, h: Hasher) -> tuple[dict[str, str], list[str]]:
    """The hash of every file of the copy, by path, and the places outside it that its links name."""
    found: dict[str, str] = {}
    out: list[str] = []
    here = [str(copy), os.path.realpath(copy)]

    def scan(folder: str, rel: str) -> None:
        for e in sorted(os.scandir(folder), key=lambda e: e.name):
            name = rel + e.name
            if e.is_symlink():
                to = os.readlink(e.path)
                for root in here:
                    to = to.replace(root, "<copy>")
                found[name] = h("-> " + to)
                real = os.path.realpath(e.path)
                if not _under(real, here[1]):
                    out.append(real)
            elif e.is_dir():
                scan(e.path, name + "/")
            else:
                mode = "x" if e.stat().st_mode & stat.S_IXUSR else "-"
                found[name] = h(Path(e.path).read_bytes()) + mode if e.is_file() else "special"

    scan(str(copy), "")
    return found, out


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


class Outside:
    """Every file the tests can reach outside the copy, as one hash per package or folder (``groups``)."""

    def __init__(self, top: Path, since: float, h: Hasher):
        self.top, self.since, self.h = os.path.realpath(top), since, h
        self.lines: dict[str, list[str]] = collections.defaultdict(list)
        self.roots: set[str] = set()
        self.todo: collections.deque[str] = collections.deque()
        self.seen = 0
        self.unsure = ""  # why this list cannot stand for what the tests read

    def add(self, real: str) -> None:
        if real not in self.roots and not any(p in self.roots for p in _parents(real)) and os.path.lexists(real):
            self.roots.add(real)
            self.todo.append(real)

    def importable(self, folder: str, copy: Path) -> None:
        """
        A folder on ``sys.path``. Of one in the checkout, only what the copy has no own version of: the copy's
        folder comes first. A name that starts with a dot cannot be imported.
        """
        if _installed(folder) or not os.path.isdir(folder):
            self.add(folder)
            return
        rel = os.path.relpath(folder, self.top) if _under(folder, self.top) else None
        for e in sorted(os.scandir(folder), key=lambda e: e.name):
            own = copy / rel / e.name if rel is not None else None
            if not e.name.startswith(".") and e.name != "__pycache__" and not (own and os.path.lexists(own) and not own.is_symlink()):
                self.add(os.path.realpath(e.path))

    def walk(self) -> None:
        while self.todo:
            root = self.todo.popleft()
            if os.path.isdir(root):
                self._folder(root)
            else:
                self._file(root, os.lstat(root))

    def _folder(self, root: str) -> None:
        stack = [root]
        while stack:
            folder = stack.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError as e:
                self.lines[self.label(folder)].append(f"{folder} unreadable {e.strerror}")
                continue
            modules = os.path.basename(folder) == "node_modules"
            for e in entries:
                if e.name in ("__pycache__", ".git") or (modules and e.name in CACHES):
                    continue
                if e.is_symlink():
                    self.lines[self.label(e.path)].append(f"{e.path} -> {os.readlink(e.path)}")
                    self.add(os.path.realpath(e.path))
                elif e.is_dir():
                    if e.path not in self.roots:
                        stack.append(e.path)
                else:
                    self._file(e.path, e.stat(follow_symlinks=False))
            if self.seen > MOST:
                self.unsure = f"the tests can read more than {MOST:,} installed files, which srcly does not check"
                self.todo.clear()
                return

    def _file(self, path: str, st: os.stat_result) -> None:
        self.seen += 1
        self.lines[self.label(path)].append(f"{path} {st.st_mode} {st.st_size} {st.st_mtime_ns} {st.st_ctime_ns}")
        if st.st_ctime > self.since and not self.unsure:
            self.unsure = f"{self.label(path)} changed while that run started"

    def label(self, path: str) -> str:
        """The installed package that holds ``path``, else its folder: what a report names when it changed."""
        parts = path.split("/")
        at = max((i for i, p in enumerate(parts) if p in ("node_modules", "site-packages", "dist-packages")), default=None)
        if at is not None and at + 1 < len(parts):
            end = at + (3 if parts[at + 1].startswith("@") else 2)
            path = "/".join(parts[:end])
        else:
            path = "/".join(parts[:-1])
        return os.path.relpath(path, self.top) if _under(path, self.top) else path

    def groups(self) -> dict[str, str]:
        return {k: self.h("\n".join(sorted(v))) for k, v in sorted(self.lines.items())}


def _parents(path: str):
    while (up := os.path.dirname(path)) != path:
        yield up
        path = up


def _installed(folder: str) -> bool:
    return any(p in ("site-packages", "dist-packages") for p in folder.split("/"))


def _editable(site: str) -> list[str]:
    """The source folder of each editable install in ``site``, which an import hook may serve without a ``sys.path`` entry."""
    found = []
    for f in Path(site).glob("*.dist-info/direct_url.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if (d.get("dir_info") or {}).get("editable") and str(d.get("url", "")).startswith("file://"):
            from urllib.parse import unquote, urlparse

            found.append(os.path.realpath(unquote(urlparse(d["url"]).path)))
    return found


def pythons(paths_file: Path) -> list[dict]:
    """What each Python that loaded srcly's pytest plugin said (``srcly_ran``): its ``path`` and ``exe``, then what it ``read``."""
    try:
        return [json.loads(x) for x in paths_file.read_text().splitlines()]
    except (OSError, ValueError):
        return []


def unknown(said: list[dict], out: Outside) -> str:
    """
    What the tests read that no hash stands for, in words, or '': every program, since each needs a look of its own, and
    the first connection and the first file.
    """
    started = list(dict.fromkeys(x["started"] for x in said if "started" in x))
    why = []
    if started:
        one = len(started) == 1
        why.append(f"the tests start {'a program' if one else 'programs'} ({', '.join(started)}), and srcly cannot tell what "
                   f"{'it reads' if one else 'they read'}")
    why += [f"the tests connect to something ({x['reached']})" for x in said if "reached" in x][:1]
    for x in said:
        if "read" in x:
            real = os.path.realpath(x["read"])
            if not any(p in out.roots for p in (real, *_parents(real))):
                why.append(f"the tests read {x['read']}, which srcly does not compare")
                break
    return "; ".join(why)


def outside(top: Path, copy: Path, links: list[str], said: list[dict], since: float, h: Hasher) -> Outside:
    got = Outside(top, since, h)
    for real in sorted(set(links)):
        got.add(real)
    own = [os.path.realpath(copy.parent), str(APP / "services" / "mutate")]  # the scratch folder, and srcly's plugins
    for p in (x for x in said if "path" in x):
        entries = [os.path.realpath(x) for x in p["path"] if os.path.isabs(x) and os.path.exists(x)]
        entries += [x for e in entries if _installed(e) for x in _editable(e)]
        for real in dict.fromkeys(entries):
            if not any(_under(real, o) for o in own):
                got.importable(real, copy)
        got.add(os.path.realpath(p["exe"]))
    got.walk()
    return got


def programs(cmd: list[str], h: Hasher) -> dict[str, str]:
    """What each word of the command is, when it is a program, and ``node``: another build at the same path shows."""
    found = {}
    for word in dict.fromkeys([*cmd[runners.env_words(cmd):], "node"]):
        if not word.startswith("-") and (exe := shutil.which(word)):
            real = os.path.realpath(exe)
            st = os.stat(real)
            found[word] = h(f"{real} {st.st_size} {st.st_mtime_ns} {st.st_ctime_ns}")
    return found


@functools.lru_cache(maxsize=1)
def _srcly() -> str:
    """srcly's own code and the packages it runs on: other operators or another judge would give other rows."""
    from importlib.metadata import distributions

    code = [f"{f.relative_to(APP)} {hashlib.sha256(f.read_bytes()).hexdigest()}"
            for f in sorted([*APP.rglob("*.py"), *(APP / "services" / "mutate").glob("*.mjs")]) if "__pycache__" not in f.parts]
    packages = sorted({f"{d.name} {d.version}" for d in distributions()})
    return "\n".join([*code, *packages, sys.version])


def state(h: Hasher, copied: dict[str, str], out: Outside, cmd: list[str], tests: list[str], timeout: float | None,
          left_out: list[dict]) -> dict:
    return {"key": h("key"), "files": copied, "packages": out.groups(), "programs": programs(cmd, h),
            "env": {k: h(v) for k, v in sorted(os.environ.items()) if k not in NOT_READ},
            "system": h(f"{platform.platform()} {platform.machine()}"), "srcly": h(_srcly()),
            "tests": sorted(tests), "timeout": timeout, "unsure": out.unsure,
            "left_out": sorted([t["test"], t["runs"]] for t in left_out)}


def changed(old: dict, now: dict, receipts: set[str]) -> list[str]:
    """What differs between two states, in words; empty when a result of the one holds for the other."""
    if old.get("unsure") or now.get("unsure"):
        return [old.get("unsure") or now["unsure"]]
    if old.get("key") != now["key"]:
        return [f"srcly's key for its hashes is new ({key_file()})"]
    found = []
    for group, name in (("files", "{}"), ("packages", "{}"), ("programs", "the program {}"), ("env", "the variable {}")):
        a, b = old[group], now[group]
        for k in sorted(a.keys() | b.keys()):
            if a.get(k) != b.get(k) and not (group == "files" and k in receipts):
                found.append(f"{name.format(k)} {'is new' if k not in a else 'is gone' if k not in b else 'changed'}")
    for k, name in (("srcly", "srcly changed"), ("system", "the operating system changed"),
                    ("tests", "the list of tests changed"), ("timeout", "--timeout changed"),
                    ("left_out", "the tests left out of the runs changed")):
        if old[k] != now[k]:
            found.append(name)
    return found
