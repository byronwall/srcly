"""
``srcly mutate --undo``: which edits of a change does no test notice?

One scratch copy holds the change. Its tests run once as they are (the baseline) and once with the whole change undone
(the control: they must fail, or they say nothing about the change). Then each edit is put back to its old text alone,
or with the edits that depend on it (``edits.py``), and the same tests run. A survivor then runs the wider related
tests, a few files at a time, until the time budget ends. Only what ran is claimed: "these tests pass without this
edit", never "this edit is useless".

A test counts by name: one that already fails, or that skips, can prove nothing. When the runner's failure count and
the names of the failing tests disagree, the run stops.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from app.services.mutate import caller, callers, edits, runners
from app.services.mutate import command as mutate
from app.services.mutate import mutants as gen
from app.services.mutate.git_program import git

BUDGET = 300.0  # seconds for the wider tests
SHOWN = 2  # edits of one place that the report shows in full; the rest are listed by line
SLOW = 20.0  # seconds before a wider step is cut into its files, which run last, one at a time
CHUNK = 8  # test files per wider step: each has its own baseline, so a killed edit drops out early
LEVELS = 3  # tests that import a changed file, then a file that imports one, then one more
LOAD = re.compile(r"\b(NameError|UnboundLocalError|ImportError|ModuleNotFoundError|AttributeError|TypeError|ReferenceError|"
                  r"SyntaxError)\b:? ?(.*)", re.S)
UNPACK = re.compile(r"\bValueError: (?:too many|not enough|need more) (?:than \d+ )?values?\b")  # a call and its function disagree
NAMED = re.compile(r"['\"`]([A-Za-z_$][\w$]*)['\"`]|\b([A-Za-z_$][\w$]*)\(\)|([A-Za-z_$][\w$]*)\)? is not (?:defined|a function|a constructor)")
COMMON = frozenset({"NoneType", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "object", "module", "bytes"})
TEST_FILE = {"pytest": re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")}
JS_TEST = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")
STATUS = ("protected", "survived", "load", "timeout", "unclear")


# --- the change -------------------------------------------------------------------------------


def _git(top: Path, *args: str) -> bytes:
    p = subprocess.run([git(), "--no-optional-locks", "-c", "core.quotepath=off", *args], cwd=top, capture_output=True)
    if p.returncode:
        raise SystemExit(f"srcly mutate: --undo: git {args[0]}: {p.stderr.decode(errors='replace').strip()[:300]}")
    return p.stdout


def _blob(top: Path, ref: str, rel: str) -> bytes:
    """A file at ``ref`` as a checkout writes it: with its line endings (``core.autocrlf``, ``eol=crlf``) and filters."""
    return _git(top, "cat-file", "--filters", f"{ref}:{rel}")


def select(top: Path, cwd: Path, commit: str | None, base: str | None) -> tuple[edits.Change, dict]:
    """
    The change's edits under ``cwd``, and what they are: the uncommitted change, the change since the merge base with
    ``base`` (uncommitted edits included, as ``--changed --base``), or one commit whose files are still as it left them.
    """
    from app.services.file_classes import classify

    if commit and base:
        raise SystemExit("srcly mutate: --undo <commit> and --base each name a change; give one")
    if commit:
        sha = _git(top, "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}").decode().strip()
        if not _git(top, "rev-list", "--parents", "-n1", sha).split()[1:]:
            raise SystemExit(f"srcly mutate: --undo {commit}: the first commit has no older text to put back")
        old = _git(top, "rev-parse", "--verify", f"{sha}^").decode().strip()
        refs, what = [old, sha], f"commit {sha[:8]}"
    elif base:
        old = mutate._merge_base(top, base)
        refs, what = [old], f"the change since {base} ({old[:8]})"
    else:
        old, refs, what = "HEAD", ["HEAD"], "the uncommitted change"
    listed = _git(top, "diff", "--no-ext-diff", "-M", "--name-status", "-z", *refs).decode("utf-8", "surrogateescape").split("\0")
    found: list[tuple[str, str | None, str]] = []  # status, old path, path
    i = 0
    while i < len(listed) and listed[i]:
        s = listed[i][0]
        two = s in "RC"
        found.append((s, None if s == "A" else listed[i + 1], listed[i + 2] if two else listed[i + 1]))
        i += 3 if two else 2
    if not commit:
        new = _git(top, "ls-files", "-z", "-o", "--exclude-standard").decode("utf-8", "surrogateescape").split("\0")
        found += [("A", None, rel) for rel in new if rel]
    skipped: collections.Counter = collections.Counter()
    files, tests, moved = [], [], []
    for s, was, rel in sorted(found, key=lambda x: x[2]):
        path = top / rel
        kind = classify(rel, top)[0]
        if kind == "test":
            if s != "D" and path.is_file():
                tests.append(rel)
            continue
        reason = ("deleted" if s == "D" else "outside this folder" if not path.is_relative_to(cwd) else
                  "not Python or TypeScript" if gen.language(path) is None else f"{kind}, not code" if kind != "code" else
                  "not a plain file" if path.is_symlink() or not path.is_file() else "")
        if reason:
            skipped[reason] += 1
            continue
        src = path.read_bytes()
        if commit and _blob(top, refs[1], rel) != src:
            moved.append(rel)
            continue
        before = _blob(top, old, was) if was else None
        try:
            src.decode()
            (before or b"").decode()
        except UnicodeDecodeError:
            skipped["not UTF-8"] += 1
            continue
        hunks = []
        if before is not None:
            if before == src or not src:
                continue  # renamed, or a mode change
            diff = _git(top, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--diff-algorithm=histogram", "-M", "-U0",
                        *refs, "--", *dict.fromkeys([was, rel]))
            hunks = [tuple(int(x) if x is not None else 1 for x in m.groups()) for ln in edits.lines_of(diff)
                     if (m := caller.HUNK.match(ln))]
        files.append(edits.build_file(rel, path, before, src, hunks))
    if moved:
        raise SystemExit(f"srcly mutate: --undo {commit}: {mutate._some(moved)} changed after that commit, so its edits cannot be put "
                         "back in this checkout; check out the commit (a worktree) and run it there")
    return edits.Change(files), {"change": what, "base_sha": _git(top, "rev-parse", old).decode().strip(),
                                 "changed_tests": tests, "skipped_files": dict(skipped),
                                 "gone_files": sorted({was or rel for s, was, rel in found if s in "RD"})}


# --- one run of the tests ---------------------------------------------------------------------


@dataclass
class Tests:
    """One run of a test list, with each failing test by name."""
    outcome: str
    why: str
    passed: int
    skipped: int
    failed: dict[str, str]  # test, or "<file> (did not load)" -> its message
    secs: float


class Bench:
    """The copy, its runner, and the one place that writes an undone edit into it."""

    def __init__(self, box: mutate.Box, files: list[edits.CodeFile], top: Path, run_dir: Path):
        self.box, self.files, self.top, self.run_dir = box, files, top, run_dir
        self.clock = mutate.Clock(self.box.copy)
        self.runner: runners.Cold | None = None

    def close(self) -> None:
        if self.runner is not None:
            self.runner.close()

    @contextmanager
    def undone(self, unit):
        texts = {f: f.undone(unit) for f in self.files if any(e.file is f for e in unit)}
        for f in self.files:
            if (self.box.copy / f.rel).read_bytes() != f.new or f.path.read_bytes() != f.new:
                raise SystemExit(f"srcly mutate: {f.rel} changed in the copy or the checkout during the run; stopped")
        try:
            for f, text in texts.items():
                target = self.box.copy / f.rel
                if text is None:
                    target.unlink()
                else:
                    self.clock.write(target, text)
                    if target.read_bytes() == f.new:
                        raise SystemExit(f"srcly mutate: --undo changed no byte of {f.rel}; stopped")
            yield
        finally:
            for f in texts:
                self.clock.write(self.box.copy / f.rel, f.new)

    def run(self, tests: list[str], limit: float) -> Tests:
        """Run ``tests`` (Git-root-relative) cold; stop when the failure count and the named failures disagree."""
        r = self.runner = runners.Cold(self.box.ccwd, self.box.cmd, callers.rel_to(tests, self.top, self.run_dir),
                                       self.box.scratch, self.box.env)
        r.focus = (self.box.copy, (1, 1))  # the pytest plugin then writes each failure's exception
        t0 = time.perf_counter()
        outcome, why, passed = r.run(limit)
        secs = time.perf_counter() - t0
        if outcome == "timeout" or r.cut:  # not every test ran, so the failures it saw are no full list
            return Tests("timeout", r.cut or why, 0, 0, {}, secs)
        return Tests(outcome, why, passed, *read_failures(r, outcome, why), secs)


def read_failures(r: runners.Cold, outcome: str, why: str) -> tuple[int, dict[str, str]]:
    """The skipped count and the named failures of ``r``'s last run, checked against the runner's own count."""
    out = getattr(r, "last_output", "")
    failed: dict[str, str] = {}
    skipped, said = 0, None

    def add(name: str, text: str) -> None:
        k, n = name, 2
        while k in failed:
            k, n = f"{name} #{n}", n + 1
        failed[k] = text

    if r.kind == "vitest":
        rep = r.last_report or {}
        said, skipped = rep.get("numFailedTests", 0), rep.get("numPendingTests", 0) + rep.get("numTodoTests", 0)
        for f in rep.get("testResults", []):
            rel = os.path.relpath(f.get("name") or "", os.path.realpath(r.cwd))
            bad = [a for a in f.get("assertionResults", []) if a.get("status") == "failed"]
            for a in bad:
                add(f"{rel} > {a.get('fullName') or a.get('title', '')}", (a.get("failureMessages") or [""])[0][:400])
        named = len(failed)
        for f in rep.get("testResults", []):
            if f.get("status") == "failed" and not any(a.get("status") == "failed" for a in f.get("assertionResults", [])):
                add(f"{os.path.relpath(f.get('name') or '', os.path.realpath(r.cwd))} (did not load)", (f.get("message") or "")[:400])
    elif r.kind == "pytest":
        tail = next((ln for ln in reversed(out.strip().splitlines()) if re.search(r"\d+ (passed|failed|skipped|errors?)\b", ln)), "")
        count = {k: int(n) for n, k in re.findall(r"(\d+) (passed|failed|skipped|error)", tail)}
        skipped = count.get("skipped", 0)
        if outcome == "killed":
            said = count.get("failed", 0) + count.get("error", 0) if tail else None
            texts = {e["test"]: f"{e['exc']}: {e['msg']}" for e in r.evidence}
            names = _lines(r.failed_file) if r.plugin else r.failed
            for name in names:
                add(name, texts.get(name, "") or ("" if r.plugin else out[-2000:]))
        named = len(failed)
    else:
        for name in r.failed:
            add(name, out[-2000:])
        named = len(failed)
    if (said is not None and said != named) or (outcome == "killed" and not failed and "with every test passing" not in why):
        raise SystemExit(f"srcly mutate: --undo: the runner counted {said if said is not None else 'some'} failing tests and named "
                         f"{named} ({why}), so srcly cannot compare failures by name; stopped with no verdict. A runner option "
                         "that hides failures can do this.")
    return skipped, failed


def _lines(file: Path) -> list[str]:
    try:
        return [x for x in file.read_text().splitlines() if x]
    except OSError:
        return []


@dataclass
class Verdict:
    status: str  # one of STATUS
    why: str = ""
    test: str = ""  # the first new failure
    grow: set = field(default_factory=set)  # edits that share the name the code failed to find
    part: bool = False  # unclear because each failing test saw only a part of the undo (`blind`)
    cut: bool = False  # the time budget ended the run: it says nothing, and the edit stays as it was


def verdict(base: Tests, got: Tests, unit, others, gone=(), blind: Callable[[str], str] = lambda test: "") -> Verdict:
    """
    What a run with ``unit`` undone says against the baseline. A failure that says only that a name is gone is not a
    test's opinion: it names the edits to undo too (``grow``), or the unit does not load. ``gone`` are the files the
    change deleted or renamed, which no undo brings back: old text that imports one cannot run. Nor is the failure of a
    test that ran with only a part of ``unit`` undone: ``blind`` says why a test did (``blind_to``), "" when it saw all.
    """
    modules = {edits.module_name(Path(f)) for f in gone}
    if got.outcome == "timeout":
        return Verdict("timeout", got.why)
    if got.outcome in ("crashed", "not-run"):
        return Verdict("unclear", got.why)  # a process that died says nothing about the edit until someone looks
    new = {k: v for k, v in got.failed.items() if k not in base.failed}
    if not new:
        if got.outcome == "not-a-kill" and base.outcome != "not-a-kill":
            # The tests did not start (a collection error): the runner's words say what is missing.
            grow = {e for e in others if _shared(got.why, unit, e)}
            return Verdict("load", got.why, grow=grow)
        if got.outcome == "killed" and not got.failed and base.outcome == "survived":
            if why := blind(""):
                return Verdict("unclear", f"not certain: {why}", part=True)
            return Verdict("protected", got.why, "the whole run")
        if got.passed < base.passed:
            return Verdict("unclear", f"{got.passed} tests passed, {base.passed} did before, and none is named as failing")
        return Verdict("survived")
    grow: set = set()
    broken = part = ""
    for name, text in new.items():
        if why := blind(name):
            part = part or why
            continue
        first = text.split("\n")[0]
        if UNPACK.search(first) and (more := {e for e in others if _calls(unit, e)}):
            grow |= more
            broken = broken or f"{name}: {mutate._one_line(text, 140)}"
            continue
        if name.endswith("(did not load)") or (m := LOAD.search(first)):
            more = {e for e in others if _shared(text, unit, e)}
            if more:
                grow |= more
                broken = broken or f"{name}: {mutate._one_line(text, 140)}"
                continue
            kind = "" if name.endswith("(did not load)") else m.group(1)
            if (not kind or kind not in ("NameError", "ReferenceError") and _names(text) & _added(unit)
                    or kind in ("ModuleNotFoundError", "ImportError") and modules & set(re.findall(r"\w+", first))):
                broken = broken or f"{name}: {mutate._one_line(text, 140)}"
                continue
        return Verdict("protected", mutate._one_line(text, 140), name)
    if part and not broken:
        return Verdict("unclear", f"not certain: {part}", part=True)
    return Verdict("load", broken, grow=grow)


def _names(text: str) -> set[str]:
    return {x for m in NAMED.findall(text) for x in m if x} - COMMON


def _shared(text: str, unit, e) -> bool:
    return any(w in e.words() for w in _names(text) if any(w in u.words() for u in unit))


def _calls(unit, e) -> bool:
    """One of the two declares a name that the other uses."""
    def binds(x):
        return {n.text for n in (*x.old, *x.new) if n.binds and not n.scope}

    return any(binds(u) & e.words() or binds(e) & u.words() for u in unit)


def _added(unit) -> set[str]:
    """Names that the unit's edits declare and their old text does not."""
    return {n.text for e in unit for n in e.new if n.how not in edits.USES} - {n.text for e in unit for n in e.old}


# --- the tests to run -------------------------------------------------------------------------


def is_test_file(kind: str, rel: str) -> bool:
    return bool(TEST_FILE.get(kind, JS_TEST).search(rel))


def related(top: Path, run_dir: Path, rels: list[str], kind: str) -> list[str]:
    """Test files that import a changed file, then a file that imports it, and so on; a test named after a changed file first."""
    from app.services import affected
    from app.services.capabilities.links import imports

    graph = imports(top)
    out: dict[str, None] = {}
    front, seen = set(rels), set(rels)
    stems = {Path(r).stem for r in rels}
    for _ in range(LEVELS):
        found = [t for t in affected.importers(top, sorted(front)) if is_test_file(kind, t)]
        inside, _ = callers.in_folder(found, top, run_dir)
        out.update(dict.fromkeys(sorted(inside, key=lambda t: (not any(s in Path(t).name for s in stems), t))))
        front = {f for f, uses in graph.items() if f not in seen and uses & front and not affected._is_test(f, top)}
        seen |= front
        if not front:
            break
    return list(out)


def nearest(top: Path, tests: list[str], some) -> list[str]:
    """
    ``tests`` with those first that name what ``some`` edits change: the function or class around each edit, and what it
    declares. A name that few files hold counts for more; files with none keep their order.
    """
    names: set[str] = set()
    for n in (n for e in some for n in (*e.old, *e.new)):
        if n.scope:
            names.add(n.scope[-1][2:])
        if n.how == "declare" and not (n.scope and n.scope[-1].startswith("f:")):
            names.add(n.text)
    names.discard("")
    held = {t: names & set(re.findall(r"[\w$]+", (top / t).read_text(errors="replace"))) for t in tests}
    files = collections.Counter(n for has in held.values() for n in has)
    return sorted(tests, key=lambda t: -sum(1 / files[n] for n in held[t]))


@dataclass
class Step:
    tests: list[str]
    base: Tests | None = None
    limit: float = 0.0
    cut: bool = False  # the time budget ended one of its runs: it judged no edit after that, and counts as not run


def _not_certain(builds) -> str:
    """Why a passing run says nothing certain about an edit in a package that others load from ``builds``."""
    return f"tests of other packages load the last build, {', '.join(builds)}, which --undo does not change"


def _builds(rows) -> list[str]:
    return list(dict.fromkeys(r["built"] for r in rows if r.get("built")))


def blind_to(own: dict, unit, run_dir: Path) -> Callable[[str], str]:
    """
    For a failing test's name: why it ran with only a part of ``unit`` undone, or "" when it saw all of it. ``own`` has,
    for each edit that others load from a build, its package's folder and that build (``open_box``). Only a test of that
    package loads the edit's source. When the unit also holds an edit of another package, a test outside the first one saw
    the second edit undone and the first one not: its failure can come from that mix (a rename across both), which no
    checkout ever holds. A unit inside one package is seen whole or not at all.
    """
    built = {own[e] for e in unit if e in own}
    if not built or (len(built) == 1 and all(e in own for e in unit if not e.inert)):
        return lambda test: ""
    why = _not_certain(list(dict.fromkeys(b for _, b in sorted(built))))

    def blind(test: str) -> str:
        rel = re.split(r" > |::", test)[0].removesuffix(" (did not load)")
        path = Path(os.path.normpath(run_dir / rel))
        return "" if rel and path.is_file() and all(path.is_relative_to(p) for p, _ in built) else why

    return blind


def _mark(result: dict) -> None:
    """Say in the receipt too which survivors are not certain."""
    rows = {r["n"]: r for r in result["edits"]}
    for r in rows.values():
        if r["status"] == "survived" and r.get("built"):
            r["why"] = f"not certain: {_not_certain([r['built']])}"
    for s in result["survivors"]:
        if builds := _builds(rows[n] for n in s["edits"]):
            s["not_certain"] = _not_certain(builds)


def _files(folder: Path):
    for d, dirs, names in os.walk(folder):
        dirs[:] = [x for x in dirs if x != "node_modules" and not x.startswith(".")]
        yield from (Path(d, n) for n in names)


def _built_entry(p: Path, manifest: dict, top: Path, copy: Path) -> str | None:
    """
    The first run-time entry of the package in ``p`` that is a build: JavaScript that the checkout has and the copy does
    not (an ignored file). ``types`` and ``bin`` load in no test, and ``files`` is no entry. As in Node, the ``*`` of an
    export stands for any text, a ``/`` too.
    """
    from app.services.packages import _raw_entries

    for key, targets in _raw_entries(manifest):
        if key in ("types", "typings") or key.startswith("bin:"):
            continue
        for t in (t.removeprefix("./") for t in targets if isinstance(t, str)):
            if not re.search(r"(\.[cm]?jsx?|/\*)$", t):
                continue
            if "*" in t:
                star = re.compile(".+".join(map(re.escape, t.split("*"))))
                head = t.split("*")[0]
                found = (f for f in _files(p / head if head.endswith("/") or not head else (p / head).parent)
                         if star.fullmatch(f.relative_to(p).as_posix()))
            else:
                found = iter([p / t])
            if any(re.search(r"\.[cm]?jsx?$", f.name) and f.is_file() and not (copy / f.relative_to(top)).exists() for f in found):
                return t
    return None


def open_box(top: Path, run_dir: Path, cmd: list[str], life, change: list[edits.UndoEdit], rows: list[dict]) -> tuple[mutate.Box, dict]:
    """
    The run's copy, where a package of this repository that the tests import by name is the copy's own too, not the
    checkout's: through ``node_modules`` (with its build folders), or through an editable install in the venv. An edit
    undone in the copy would else change nothing that such a test loads. A package whose entry is a build still hides the
    undo from the others' tests, and srcly does not build: ``rows`` (one per edit of ``change``) then name it, ``built``.
    So does a package that the built one depends on, which the build can hold a copy of. Also returns, for each such
    edit, its own package's folder and that build (``blind_to``).
    """
    from app.services.findings.verify import copy_ignored

    box = mutate.open_copy(top, run_dir, cmd, life, {e.file.rel: e.file.new for e in change}, workspace_in_copy=True)
    packages: set[Path] = set()
    paths: list[str] = []
    for d in box.guard.dirs:
        if d.name == "node_modules":
            real = [Path(os.path.realpath(p)) for g in ("*", "@*/*") for p in d.glob(g) if p.is_symlink()]
            packages |= {p for p in real if p.is_relative_to(top) and "node_modules" not in p.relative_to(top).parts}
        for f in d.glob("lib/python*/site-packages/*.pth"):
            paths += [ln for ln in f.read_text(errors="replace").splitlines() if os.path.isabs(ln)]
        for f in d.glob("lib/python*/site-packages/__editable__*.py"):  # setuptools: 'name': '/path/to/name'
            paths += [os.path.dirname(p) for p in re.findall(r"""['"](/[^'"]+)['"]""", f.read_text(errors="replace"))]
    manifests: dict[Path, dict] = {}
    for p in sorted(packages):
        try:
            data = json.loads((p / "package.json").read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            manifests[p] = data
    named = {m.get("name"): p for p, m in manifests.items()}
    builds = {p: f"{p.relative_to(top).as_posix()}/{b}" for p, m in manifests.items() if (b := _built_entry(p, m, top, box.copy))}
    own: dict[edits.UndoEdit, tuple[Path, str]] = {}

    def mark(p: Path, build: str) -> None:
        for e, row in zip(change, rows):
            if e not in own and e.file.path.is_relative_to(p):
                own[e] = (p, row.setdefault("built", build))

    for p, build in builds.items():
        mark(p, build)
    for p, build in builds.items():  # then what the build can hold a copy of: its own package's build comes first
        reach, front = {p}, [p]
        while front:
            m = manifests[front.pop()]
            for name in (n for k in ("dependencies", "devDependencies", "peerDependencies") if isinstance(m.get(k), dict) for n in m[k]):
                if (q := named.get(name)) and q not in reach:
                    reach.add(q)
                    front.append(q)
        for q in sorted(reach - {p}):
            mark(q, build)
    if packages:
        copy_ignored(box.copy, top, {p.relative_to(top).as_posix() for p in packages})
    here = [p for p in dict.fromkeys(paths) if runners.Checkout(top).place(p) is not None]
    if here:
        moved = map(runners.to_copy(top, box.copy), here)
        box.env["PYTHONPATH"] = os.pathsep.join([*moved, *filter(None, [box.env.get("PYTHONPATH")])])
    return box, own


# --- the run ----------------------------------------------------------------------------------


def run(result: dict, commit: str | None, base: str | None, cmd: list[str], tests: list[str] | None, timeout: float | None,
        budget: float | None, list_only: bool, life) -> int:
    cwd = Path.cwd().resolve()
    top = mutate.git_top(cwd)
    notes: list[str] = []
    result.update(mutate._srcly_fields(), checkout=mutate._checkout(top), notes=notes)
    change, which = select(top, cwd, commit, base)
    result["undo"] = which
    budget = BUDGET if budget is None else budget
    if cmd:
        kind = (runners.runner_of(runners.expand_script(cmd, cwd)) or ("", 0))[0]
        other = [f for f in change.files if (gen.language(f.path) == "python") != (kind == "pytest")]
        if kind and other:
            which["skipped_files"][f"another language than {kind} runs"] = len(other)
            change = edits.Change([f for f in change.files if f not in other])
    status: dict[edits.UndoEdit, Verdict] = {}
    units = {e: change.unit([e]) for e in change.live}
    shown = {f.rel: os.path.relpath(f.path, cwd) for f in change.files}
    result["edits"] = [_row(e, shown) | ({"status": "skipped", "why": e.inert} if e.inert else
                                       {"with": sorted(x.n for x in units[e] if x is not e and not x.inert)}) for e in change.edits]
    if list_only:
        result["_list"] = True
        return 0
    if not cmd:
        raise SystemExit("srcly mutate: give the test command after --, such as -- pnpm vitest run")
    if not change.live:
        return _na(result, f"{which['change']} has no edit to undo under this folder: "
                   + (f"all {len(change.edits)} change only {_reasons(change)}" if change.edits else "it changes no Python or TypeScript code"))
    paths = list(dict.fromkeys(e.file.path for e in change.live))
    run_dir, cmd = mutate._prepare_command(cmd, cwd, top, paths, result, notes)
    kind = runners.kind_of(cmd)
    wide = related(top, run_dir, [f.rel for f in change.files], kind)
    if tests:
        missing = [t for t in tests if not (cwd / t).exists()]
        if missing:
            raise SystemExit(f"srcly mutate: --tests: {', '.join(missing)} not found")
        first = [(cwd / t).resolve().relative_to(top).as_posix() for t in tests]
    else:
        own = [t for t in which["changed_tests"] if is_test_file(kind, t)]
        first = callers.in_folder(own, top, run_dir)[0]
    wide = nearest(top, [t for t in wide if t not in first], change.live)
    if not first:
        first, wide = wide[:CHUNK], wide[CHUNK:]
    if not first:
        return _na(result, "no test file changed with the code or imports it; pass --tests <test file> ...")
    steps = [Step(first), *(Step(wide[i : i + CHUNK]) for i in range(0, len(wide), CHUNK))]

    records: dict[str, dict] = {}
    ran: list[Step] = []  # the steps that judged the edits
    life.planned = lambda: [r | {"tests": [os.path.relpath(top / t, cwd) for s in ran if not s.cut for t in s.tests]}
                            for r in records.values()]
    box, own = open_box(top, run_dir, cmd, life, change.edits, result["edits"])
    result["copy_s"] = box.secs
    bench = Bench(box, change.files, top, run_dir)
    life.own("runner", bench.close)
    spent, since = 0.0, None  # seconds of the wider steps that ended, and when the one that runs now began

    def left() -> float:
        return budget - spent - (time.perf_counter() - since if since is not None else 0)

    @contextmanager
    def wider(on: bool = True):
        """Count what runs inside against the budget; ``judge`` then gives no run more time than is left."""
        nonlocal spent, since
        since = time.perf_counter() if on else None
        try:
            yield
        finally:
            spent += time.perf_counter() - since if on else 0
            since = None

    def baseline(s: Step, limit: float) -> str:
        """Run the step's tests on the change as it is; "" when they can judge an edit, else why not."""
        life.to("baseline")
        try:
            got = bench.run(s.tests, limit)
            if got.outcome == "not-a-kill" and kind == "pytest":
                # One file that does not load stops the others: leave it out and run them once more.
                bad = {m.split("::")[0] for m in runners.PYTEST_FAILED.findall(bench.runner.last_output)}
                keep = [t for t in s.tests if os.path.relpath(top / t, run_dir) not in bad]
                if keep and len(keep) < len(s.tests):
                    notes.append(f"{mutate._n(len(s.tests) - len(keep), 'test file')} did not load before any undo, left out: "
                                 f"{mutate._some(sorted(bad))}")
                    s.tests = keep
                    got = bench.run(keep, max(limit - got.secs, mutate.MIN_LIMIT))
        finally:
            life.to("mutate")
        if got.outcome in ("timeout", "crashed", "not-run") or not got.passed and kind != "node":
            return got.why
        if got.failed and re.search(r"stopping after \d+ failures|--bail|(^| )(-x|--exitfirst|--maxfail)", " ".join(cmd)):
            raise SystemExit("srcly mutate: --undo: a test already fails and the command stops at the first failure, so the tests "
                             "after it never run; drop that option")
        s.base = got
        s.limit = timeout if timeout is not None else max(mutate.MIN_LIMIT, 10 * got.secs)
        return ""

    done: dict[tuple, Verdict] = {}
    main: Step | None = None  # the step whose control failed: its runs are outside the budget
    needed = dict(units)  # the names alone, before any run adds to a group

    def judge(s: Step, unit) -> Verdict:
        k = (id(s), unit)
        if k not in done:
            # A wider run gets the time that is left, and no more. When that ends it, the edit did not: no verdict.
            limit = s.limit if since is None or s is main else min(s.limit, left())
            if s.cut or limit <= 0:
                s.cut = True
                return Verdict("survived", cut=True)
            with bench.undone(unit):
                got = bench.run(s.tests, limit)
            if got.outcome == "timeout" and limit < s.limit:
                s.cut = True
                return Verdict("survived", cut=True)
            done[k] = verdict(s.base, got, unit, [e for e in change.live if e not in unit], which["gone_files"],
                              blind_to(own, unit, run_dir))
        return done[k]

    def settle(e, over: list[Step]) -> None:
        """Run ``e``'s group on each step until one notices; a name still missing adds the edits that share it, and starts again."""
        while True:
            unit = units[e]
            # A test needs an edit that needs this one: no run of its own.
            user = next((x for x in needed[e] if x is not e and x in status and status[x].status == "protected" and units[x] < unit), None)
            if user:
                status[e] = Verdict("protected", f"edit {user.n} needs it, and a test needs that one", status[user].test)
                return
            v = next((v for s in over if (v := judge(s, unit)).status != "survived"), Verdict("survived"))
            if v.status != "load" or not v.grow:
                status[e] = v
                return
            units[e] = change.unit(unit | v.grow)

    # The control: the first tests that fail with the whole change undone.
    everything = frozenset(change.edits)
    found, control, passed_all, part = None, None, [], None
    for i, s in enumerate(steps):
        if i and left() <= 0:
            break
        with wider(i > 0):
            why = baseline(s, mutate.BASELINE_LIMIT if not i else max(left(), mutate.MIN_LIMIT))
            if i == 0:
                box.guard.check()
                if why:
                    return _na(result, f"the tests did not run on the change as it is ({mutate._one_line(why, 160)})")
            if s.base:
                control = judge(s, everything)
                if control.status in ("protected", "load"):
                    found = i
                elif control.part:
                    part = i if part is None else part
                elif control.status == "survived" and not control.cut:
                    passed_all += s.tests
        if found is not None:
            break
    if found is None and part is not None:
        # No test saw the whole change undone and failed. One failed on a part of it: its step can still judge an edit
        # that it sees whole, and the run has an answer only when it needs one of those.
        found, control = part, judge(steps[part], everything)
    if found is None:
        rest = sum(len(s.tests) for s in steps if s.base is None)
        result["counts"] = {}
        more = f"; {mutate._n(rest, 'more related test file')} did not run (--budget {budget:.0f})" if rest else ""
        if not passed_all:
            return _na(result, f"with the whole change undone the tests gave no clear answer ({control.why if control else 'none ran'}), "
                       f"so no edit was judged{more}")
        result["tests"] = passed_all
        if builds := _builds(r for r in result["edits"] if r.get("status") != "skipped"):
            return _na(result, f"srcly cannot tell whether these tests cover this change: they pass with all of it undone "
                       f"({_test_list(passed_all, top, cwd)}), but {_not_certain(builds)}{more}")
        return _na(result, f"these tests do not cover this change: they pass with all of it undone "
                   f"({_test_list(passed_all, top, cwd)}){more}")
    main = steps[found]
    if passed_all:
        notes.append(f"{mutate._n(len(passed_all), 'test file')} passed with the whole change undone and were left out: "
                     f"{mutate._some(passed_all)}")
    order = lambda e: (len(units[e]), e.n)  # noqa: E731 - the smallest group first
    for e in sorted(units, key=order):
        settle(e, [main])
    if control.part and not any(v.status == "protected" for v in status.values()):
        result.update(counts={}, tests=main.tests)
        return _na(result, f"srcly cannot tell whether these tests cover this change: one fails with all of it undone "
                   f"({_test_list(main.tests, top, cwd)}), but {control.why.removeprefix('not certain: ')}")
    result["control"] = {"status": control.status, "test": control.test, "why": control.why}

    ran.append(main)
    alive = lambda: {units[e] for e in units if status[e].status == "survived"}  # noqa: E731
    skipped_steps: list[str] = []
    rest = nearest(top, [t for s in steps[found + 1 :] for t in s.tests if t not in passed_all],
                   [e for e in units if status[e].status == "survived"])
    queue = collections.deque(Step(rest[i : i + CHUNK]) for i in range(0, len(rest), CHUNK))
    while queue and alive():
        s = queue.popleft()
        if left() <= 0:
            skipped_steps += s.tests
            continue
        # The baseline, then one run for each survivor, must fit in the time that is left.
        with wider():
            share = left() / (1 + len(alive()))
            limit = min(share, SLOW) if len(s.tests) > 1 else share
            why = baseline(s, limit)
            cost = time.perf_counter() - since
            if s.base is None and cost >= limit:
                if len(s.tests) > 1:
                    queue += [Step([t]) for t in s.tests]
                else:
                    skipped_steps += s.tests
            elif s.base is None:
                notes.append(f"{mutate._some(s.tests)} did not run on the change as it is ({mutate._one_line(why, 100)}), left out")
            else:
                ran.append(s)
                for e in sorted((e for e in units if status[e].status == "survived"), key=order):
                    settle(e, ran)
    for u in alive():
        r = _record(u, top, cwd, result.get("command") or cmd)
        records[r["id"]] = r | {"gone_files": which["gone_files"]}
    # A larger group that survives says all that its parts do.
    top_units = [u for u in alive() if not any(u < v for v in alive())]
    result["survivors"] = [{"id": _uid(u), "edits": sorted(e.n for e in u if not e.inert), "place": i}
                           for i, g in enumerate(change.related(top_units)) for u in g]
    if len(top_units) > 1:
        both = change.unit(frozenset().union(*top_units))
        for s in ran:
            if s is not main and left() <= 0:
                break
            with wider(s is not main):
                v = judge(s, both)
            if v.status == "protected":
                result["together"] = {"test": v.test, "why": v.why}
                break
    for row, e in zip(result["edits"], change.edits):
        if e in status:
            v = status[e]
            row.update(status=v.status, why=v.why, test=v.test, **{"with": sorted(x.n for x in units[e] if x is not e and not x.inert)})
    _mark(result)
    skipped_steps += [t for s in ran if s.cut for t in s.tests]
    ran[:] = [s for s in ran if not s.cut]
    count = collections.Counter(r["status"] for r in result["edits"])
    result.update(counts={k: count[k] for k in (*STATUS, "skipped")}, tests=[t for s in ran for t in s.tests],
                  runs=[{"tests": s.tests, "passed": s.base.passed, "skipped": s.base.skipped, "failing_before": sorted(s.base.failed),
                         "secs": round(s.base.secs, 2)} for s in ran],
                  not_run=skipped_steps, budget_s=budget, wider_s=round(spent, 1))
    box.guard.check()
    return 0


def _na(result: dict, why: str) -> int:
    result["na"] = why
    return mutate.NA_EXIT


def _reasons(change: edits.Change) -> str:
    return "; ".join(dict.fromkeys(e.inert for e in change.edits if e.inert))


def _row(e: edits.UndoEdit, shown: dict[str, str]) -> dict:
    old = e.at.new if e.at else ""
    new = e.at.old if e.at else e.file.new.decode()
    return {"n": e.n, "file": shown[e.file.rel], "line": e.line, "old": old, "new": new}


def _test_list(tests: list[str], top: Path, cwd: Path, n: int = 3) -> str:
    return mutate._some([os.path.relpath(top / t, cwd) for t in tests], n)


# --- --replay ---------------------------------------------------------------------------------


def _uid(unit) -> str:
    return caller.mutant_id("", "undo", sorted((e.key() for e in unit), key=str))


def _record(unit, top: Path, cwd: Path, cmd: list[str]) -> dict:
    files = []
    for f in dict.fromkeys(e.file for e in sorted(unit, key=lambda e: e.n)):
        files.append({"file": f.rel, "sha": hashlib.sha256(f.new).hexdigest(), "added": f.old is None,
                      "edits": [{"find": e.at.find, "put": e.at.put, "at_line": e.at.at_line, "around": e.around}
                                for e in f.edits if e in unit and e.at]})
    return {"id": _uid(unit), "source": "undo", "kind": "undo", "top": str(top), "cwd": str(cwd), "command": cmd, "files": files}


def replay(result: dict, record: dict, cmd: list[str], tests: list[str], timeout: float | None, life) -> int:
    """Undo one recorded group again and run ``tests`` (the recorded ones, or the ones the call names)."""
    cwd = Path.cwd().resolve()
    top = mutate.git_top(cwd)
    notes: list[str] = []
    files = []
    for x in record["files"]:
        path = top / x["file"]
        src = path.read_bytes() if path.is_file() else b""
        same = hashlib.sha256(src).hexdigest() == x["sha"]
        f = edits.CodeFile(x["file"], path, None if x["added"] else b"", src)
        if x["added"]:
            if not same:
                raise SystemExit(f"srcly mutate: --replay {record['id']}: {x['file']} changed since the run; run --undo again")
            f.edits.append(edits.UndoEdit(0, f, (1, 0), (1, len(edits.lines_of(src))), None))
        for h in x["edits"]:
            at = edits.place(src, h["find"].encode(), h["put"].encode(), h["at_line"], h["around"], f"--replay {record['id']}")
            if at.by_line and not same:
                raise SystemExit(f"srcly mutate: --replay {record['id']}: {x['file']} changed and its text occurs more than once; "
                                 "run --undo again")
            f.edits.append(edits.UndoEdit(0, f, (1, 0), (at.line, at.line + at.old.count("\n") - 1), at,
                                          old=edits.read(path, at.new.encode()).names))
        f.new_facts = edits.read(path, src)
        for e in f.edits:
            e.new = [n for n in f.new_facts.names if e.new_lines[0] <= n.line <= e.new_lines[1]]
        files.append(f)
    unit = [e for f in files for e in f.edits]
    for n, e in enumerate(unit, 1):
        e.n = n
    shown = {f.rel: os.path.relpath(f.path, cwd) for f in files}
    result.update(mutate._srcly_fields(), checkout=mutate._checkout(top), notes=notes, replay=record["id"],
                  undo={"change": f"replay of {record['id']}", "skipped_files": {}}, edits=[_row(e, shown) for e in unit])
    run_dir, cmd = mutate._prepare_command(cmd, cwd, top, [f.path for f in files], result, notes)
    listed = [(cwd / t).resolve() for t in tests]
    if gone := [t for t, f in zip(tests, listed) if not f.exists()]:
        raise SystemExit(f"srcly mutate: --tests: {', '.join(gone)} not found")
    rels = [f.relative_to(top).as_posix() for f in listed]
    box, own = open_box(top, run_dir, cmd, life, unit, result["edits"])
    bench = Bench(box, files, top, run_dir)
    life.own("runner", bench.close)
    life.to("baseline")
    base = bench.run(rels, mutate.BASELINE_LIMIT)
    life.to("mutate")
    if base.outcome == "timeout" or base.outcome == "not-a-kill":
        return _na(result, f"the tests did not run on the change as it is ({mutate._one_line(base.why, 160)})")
    with bench.undone(unit):
        v = verdict(base, bench.run(rels, timeout or max(mutate.MIN_LIMIT, 10 * base.secs)), unit, (), record["gone_files"],
                    blind_to(own, unit, run_dir))
    for row in result["edits"]:
        row.update(status=v.status, why=v.why, test=v.test)
    result["survivors"] = [{"id": record["id"], "edits": [e.n for e in unit], "place": 0}] if v.status == "survived" else []
    _mark(result)
    result.update(counts={k: len(unit) if k == v.status else 0 for k in (*STATUS, "skipped")}, tests=rels, not_run=[],
                  runs=[{"tests": rels, "passed": base.passed, "skipped": base.skipped, "failing_before": sorted(base.failed),
                         "secs": round(base.secs, 2)}])
    return 0


# --- the report -------------------------------------------------------------------------------


def _sample(text: str, sign: str, n: int = 2) -> list[str]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    more = f" … {mutate._n(len(lines) - n, 'more line')}" if len(lines) > n else ""
    return [f"  {sign} {mutate._one_line(ln, 110)}{more if i == n - 1 else ''}" for i, ln in enumerate(lines[:n])]


def report(res: dict) -> str:
    rows = {r["n"]: r for r in res.get("edits", [])}
    head = f"srcly mutate --undo, {res['undo']['change']}"
    left_out = [f"{mutate._n(n, 'file')} ({why})" for why, n in res["undo"]["skipped_files"].items()]
    tail = [f"Not looked at: {', '.join(left_out)}."] if left_out else []
    tail += [f"Note: {n}" for n in res.get("notes", [])]
    if res.get("_list") or "counts" not in res and "na" not in res:
        out = [f"{head}: {mutate._n(len(rows), 'edit')}"]
        for r in rows.values():
            group = f" with {', '.join(str(n) for n in r['with'])}" if r.get("with") else ""
            out.append(f"{r['n']}. {r['file']}:{r['line']}{group}{' skipped: ' + r['why'] if r.get('status') == 'skipped' else ''}")
            out += _sample(r["old"], "-", 1) + _sample(r["new"], "+", 1)
        return "\n".join(out + tail)
    if "na" in res:
        return "\n".join([f"{head}: N/A", res["na"][0].upper() + res["na"][1:] + ".", *tail])
    top, c = Path(res["checkout"]["top"]), res["counts"]
    cwd = Path.cwd()
    live = sum(c[k] for k in STATUS)
    places: dict[int, list[dict]] = {}
    for s in res["survivors"]:
        places.setdefault(s["place"], []).append(s)
    where = f", in {mutate._n(len(places), 'place')}" if len(res["survivors"]) > 1 else ""
    out = [f"{head}: {c['survived']} of {mutate._n(live, 'edit')} not needed by any test that ran{where}", ""]
    skips = sum(r["skipped"] for r in res["runs"])
    before = sum(len(r["failing_before"]) for r in res["runs"])
    passed = sum(r["passed"] for r in res["runs"])
    for group in places.values():
        shown: dict[int, str] = {}  # each edit once, under the first id that undoes it
        for s in group:
            for n in s["edits"]:
                shown.setdefault(n, s["id"])
        for i, (n, uid) in enumerate(shown.items()):
            r = rows[n]
            if i == SHOWN:
                rest = list(shown)[SHOWN:]
                files = {rows[n]["file"]: ", ".join(str(rows[m]["line"]) for m in rest if rows[m]["file"] == rows[n]["file"]) for n in rest}
                out.append(f"also here, {mutate._n(len(rest), 'more edit')}: " + "; ".join(f"{f}:{at}" for f, at in files.items()))
                if builds := _builds(rows[m] for m in rest):
                    out.append(f"  ? not certain for some of them: {_not_certain(builds)}")
                break
            out.append(f"{r['file']}:{r['line']} [{uid}]")
            out += _sample(r["old"], "-") + _sample(r["new"], "+")
            if r.get("built"):
                out.append(f"  ? not certain: {_not_certain([r['built']])}")
        out.append("")
    unsure = sum(1 for r in rows.values() if r["status"] == "survived" and r.get("built"))
    if res["survivors"]:
        ran = f"{mutate._n(passed, 'test')} in {mutate._n(len(res['tests']), 'file')} pass without " + (
            "each of these edits" if len(res["survivors"]) > 1 else "this edit") + f": {_test_list(res['tests'], top, cwd)}."
        cannot = [f"{skips} skipped" if skips else "", f"{before} already failing" if before else ""]
        if any(cannot):
            ran += f" Not counted: {' and '.join(x for x in cannot if x)}."
        if res["not_run"]:
            ran += f" {mutate._n(len(res['not_run']), 'more related test file')} did not run (time budget; raise --budget)."
        out.append(ran)
        if t := res.get("together"):
            out.append(f"With all of them undone at once, {t['test']} fails: they protect the same behavior, so do not delete them all.")
        if any(len(s["edits"]) > 1 for s in res["survivors"]):
            out.append("Edits with one ID were undone together.")
        out.append("Add a test that fails without the edit, or delete the edit."
                   + (" Before you delete a \"not certain\" one, undo it, build again and run those tests." if unsure else ""))
    counts = [f"{c['protected']} protected", f"{c['survived']} not needed by these tests" + (f" ({unsure} not certain)" if unsure else "")]
    counts += [f"{c['load']} could not be undone alone"] if c["load"] else []
    counts += [f"{c['timeout']} timed out"] if c["timeout"] else []
    counts += [f"{c['unclear']} unclear"] if c["unclear"] else []
    why = "; ".join(dict.fromkeys(r["why"] for r in rows.values() if r.get("status") == "skipped"))
    counts += [f"{c['skipped']} skipped ({why})"] if c["skipped"] else []
    out.append(f"{mutate._n(sum(c.values()), 'edit')}: {', '.join(counts)}.")
    if res.get("replay") and c["protected"]:
        r = next(iter(rows.values()))
        out.append(f"{r['test']} fails without it: {r['why']}")
    if res["survivors"]:
        out.append(f"Again, with a new test: srcly mutate --replay {res['survivors'][0]['id']} --tests <test file>")
    return "\n".join(out + tail)
