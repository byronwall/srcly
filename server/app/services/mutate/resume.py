"""
``--resume <run>``: the recorded rows of a run that did not finish.

Each session of a run stores what its tests could read (``inputs.state``). A row is kept when the session that wrote it
had the same inputs as this one; then running the mutant again would say the same. When any input differs, every row
runs again and the report names the input: a wrong result that is kept is worse than one that runs again, and srcly
cannot prove which results a changed helper, fixture or package leaves alone. Controls always run again.

``docs/mutation.md`` lists what srcly cannot see.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
from pathlib import Path

from app.services.mutate import confirm, inputs

EXTRA = ("file", "symbol", "session", "since")  # a stored row's fields that a receipt's row does not have


class Old:
    """The rows of a run's earlier sessions, and which of them still hold."""

    def __init__(self, folder: Path, asked: dict, rows: dict[tuple[str, str], dict], states: dict[int, dict]):
        self.folder, self.asked, self.rows, self.states = folder, asked, rows, states
        self.receipts: set[str] = set()  # files in the checkout that srcly wrote itself (--receipt)
        self.counts: dict = {"reused": 0, "again": 0, "new": 0, "changed": []}
        self._changed: dict[tuple[int, bool], list[str]] = {}
        self._lock = None
        self.put_off = False  # this run leaves its cold runs out too, so a row without one is as good as it gets

    def lock(self, how: int = fcntl.LOCK_EX) -> None:
        """
        One session at a time goes on with a run: two would take the same session number and mix their rows. Any number
        may read its record at once (``LOCK_SH``), while none goes on with it.
        """
        try:
            self._lock = open(self.folder / "lock", "r" if how == fcntl.LOCK_SH else "w")  # a reader makes none
        except OSError:
            return  # nor can this session write its rows there, and without a lock nobody went on with that run
        try:
            fcntl.flock(self._lock, how | fcntl.LOCK_NB)  # the system lets go of it when srcly dies
        except BlockingIOError:
            self.close()
            raise SystemExit(f"srcly mutate: {self.folder.name}: another srcly mutate that goes on with that run is still running")
        except OSError:
            pass  # a file system without locks

    def close(self) -> None:
        if self._lock is not None:
            self._lock.close()

    def tests(self) -> set[str]:
        """The test files of the run's sessions, Git-root-relative."""
        return {t for s in self.states.values() for t in s["tests"]}

    def _since(self, session: int, now: dict, cold: bool = False) -> list[str]:
        if (session, cold) not in self._changed:
            old = self.states.get(session)
            if old and cold:  # a cold run has the tests that only the warm session leaves out, whatever they are today
                old, now = ({**s, "left_out": [t for t in s["left_out"] if t[1] == "none"]} for s in (old, now))
            self._changed[session, cold] = inputs.changed(old, now, self.receipts) if old else ["that run kept no list of its inputs"]
        return self._changed[session, cold]

    def since(self, now: dict) -> None:
        """What changed since the sessions that wrote the rows, for a run that reuses none of them (``--confirm``)."""
        for session in sorted({r["session"] for r in self.rows.values()}):
            self.counts["changed"] = list(dict.fromkeys([*self.counts["changed"], *self._since(session, now, cold=True)]))

    def moved(self, mid: str, symbol: str, now: dict) -> list[str]:
        """What changed between the run in memory that left this mutant without a verdict and the cold run that gave one."""
        row = self.rows.get((mid, symbol))
        return self._since(row["session"], now, cold=True) if row else []

    def take(self, fresh: dict, symbol: str, now: dict) -> dict | None:
        """The stored row for a planned mutant when it holds, with the fields that only the plan knows taken from it."""
        row = self.rows.get((fresh["id"], symbol))
        if row is None:
            self.counts["new"] += 1
            return None
        if why := self._since(row["session"], now, cold=row.get("runner") == "cold"):
            self.counts["again"] += 1
            self.counts["changed"] = list(dict.fromkeys([*self.counts["changed"], *why]))
            return None
        if row["outcome"] in confirm.PUT_OFF and not self.put_off:
            self.counts["unconfirmed"] = self.counts.get("unconfirmed", 0) + 1
            return None
        self.counts["reused"] += 1
        plan = {k: v for k, v in fresh.items() if k not in ("outcome", "why", "secs", "failed")}
        return {**{k: v for k, v in row.items() if k not in EXTRA}, **plan, "reused": True}


def load(name: str, here: Path, held: bool = False, no_verdict: bool = False, flag: str | None = None) -> Old:
    """
    The record of run ``name`` (``last``: the newest one of this checkout; with ``held``, that set mutants aside; with
    ``no_verdict``, for ``--confirm``, that has mutants without one). ``flag`` is the one that only reads the record
    (``--against``), so the folder the run was made in may be gone.
    """
    from app.services.mutate import progress
    from app.services.mutate.command import git_top
    from app.services.mutate.lifecycle import _alive

    only_read = flag is not None
    flag = flag or ("--held-out" if held else "--confirm" if no_verdict else "--resume")
    runs = progress.runs_dir()
    if name == "last":
        top = str(git_top(here))
        ours = [d for d in progress.newest() if (r := _json(d / "run.json")).get("top") == top and (r.get("held") or not held)
                and (r.get("order") or not no_verdict)]
        if not ours:
            raise SystemExit(f"srcly mutate: {flag}: no run of this checkout {'with --hold-out ' if held else 'with --no-confirm ' if no_verdict else ''}in {runs}")
        folder = ours[0]
    else:
        folder = runs / name
        if not re.fullmatch(r"r\d{8}-\d{6}-[0-9a-f]{4}", name) or not (folder / "run.json").is_file():
            raise SystemExit(f"srcly mutate: {flag} {name}: no record of that run in {runs} (a report ends with its run's ID; "
                             f"the newest {progress.KEEP} are kept)")
    asked = _json(folder / "run.json")
    if held and not asked.get("held"):
        raise SystemExit(f"srcly mutate: --held-out {folder.name}: that run set no mutant aside (--hold-out)")
    if (pid := asked.get("pid")) and pid != os.getpid() and _alive(pid):
        raise SystemExit(f"srcly mutate: {flag} {folder.name}: that run is still running (process {pid})")
    if not only_read and not Path(asked["cwd"]).is_dir():
        raise SystemExit(f"srcly mutate: {flag} {folder.name}: the folder it ran from is gone: {asked['cwd']}")
    old = Old(folder, asked, {}, {})
    if not held:
        old.lock(fcntl.LOCK_SH if only_read else fcntl.LOCK_EX)  # before its rows are read
    old.rows = read_rows(folder, late=not only_read)
    old.states = {int(f.stem.split("-")[1]): s for f in folder.glob("state-*.json") if (s := _json(f))}
    if only_read:
        old.close()  # the record is in memory now
    return old


def read_rows(folder: Path, late: bool = True) -> dict[tuple[str, str], dict]:
    """The newest row of each mutant; without ``late``, of those that no cold run wrote after the tests or the code changed."""
    from app.services.mutate import progress

    rows, last = {}, None
    for line in (folder / progress.ROWS).read_bytes().splitlines() if (folder / progress.ROWS).exists() else []:
        try:
            row = json.loads(line)
        except ValueError:  # a line cut by a crash: it may have been the newer result of any row before it
            for k in [k for k, r in rows.items() if r["session"] != last]:
                del rows[k]
            continue
        last = row["session"]
        if row["kind"] != "control" and (late or not row.get("since")):
            rows[row["id"], row["symbol"]] = row  # the newest wins; two functions may read one constant, and share its mutants
    return rows


def _json(file: Path) -> dict:
    try:
        return json.loads(file.read_text())
    except (OSError, ValueError):
        return {}


def line(res: dict) -> list[str]:
    """What the report says of a resumed run."""
    r = res.get("resumed")
    if not r:
        return []
    if not (r["reused"] or r["again"] or r["new"] or r.get("unconfirmed")):
        return [f"Resumed {r['run']}: srcly did not get to the recorded results. They are still there."]
    new = f"{r['new']} had not run." + (f" {r['unconfirmed']} had no cold run (--no-confirm) and ran again." if r.get("unconfirmed") else "")
    if not r["again"]:
        return [f"Resumed {r['run']}: {r['reused']} result{'' if r['reused'] == 1 else 's'} reused; {new}"]
    why = r["changed"]
    more = f" and {len(why) - SHOW} more" if len(why) > SHOW else ""
    kept = f"{r['reused']} results reused" if r["reused"] else "no result reused"
    return [f"Resumed {r['run']}: {kept}; {r['again']} must run again, since the tests may read something else now: "
            f"{', '.join(why[:SHOW])}{more}. {new}"]


SHOW = 6  # changed inputs named in the report; the receipt has them all
