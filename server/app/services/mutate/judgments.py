"""
What a person decided about a survivor: ``srcly mutate --judge <id> <matters|harmless|noise> --why "<text>"``.

Each judgment is one JSON line, appended, and the newest one of a mutant counts. They are kept in the user's cache, under a
name that every worktree of one repository shares, or in ``.srcly/judgments.jsonl`` when the repository has that file.
``--share`` makes it: a team shares its judgments only when somebody decides to.

A judgment belongs to the code it was made on. A mutant's ID holds its line, so an edit above the function gives the mutant
another ID. So a judgment is matched by ``code``: a hash of the function's text and the change's place in it (``place``),
with the operator and the old and new text. It survives a move inside the file, and is dropped when the function changes.
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

from app.services.mutate import caller, confirm

SHARED = ".srcly/judgments.jsonl"
VERDICTS = ("matters", "harmless", "noise")
SUNK = ("harmless", "noise")  # listed after everything else


def place(plan, m) -> dict:
    """The code a mutant changes: a hash of its function's text (its own lines outside one), and where in it the change is."""
    src = plan.src
    starts = [0, *(i + 1 for i, b in enumerate(src) if b == 10)]
    a, b = plan.lines
    end = m.line + m.old.count("\n")
    if not (0 < a <= m.line and end <= b):
        a, b = min([m.line, *getattr(m, "stmt", ())]), max([end, *getattr(m, "stmt", ())])
    first = starts[a - 1]
    text = src[first : starts[b] if b < len(starts) else len(src)]
    return {"text": hashlib.sha256(text.rstrip(b"\r\n")).hexdigest()[:16], "at": m.start - first}


def is_ours(rel: str) -> bool:
    """A path in ``git status`` that is the shared file: writing a judgment during a run is no damage to the checkout."""
    return rel in (SHARED, SHARED.split("/")[0] + "/")


def _name(symbol: str) -> str:
    return re.sub(r"@\d+$", "", symbol or "")


def _what(j: dict) -> tuple:
    return j["file"], _name(j["symbol"]), j["kind"], j["old"], j["new"]


def _key(j: dict) -> tuple:
    return *_what(j), j["code"]["text"], j["code"]["at"]


def _cached(top: Path) -> Path:
    out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=top, capture_output=True, text=True)
    repo = out.stdout.strip() if out.returncode == 0 else str(top)
    return caller.cache_dir().parent / "judgments" / (hashlib.sha256(repo.encode()).hexdigest()[:16] + ".jsonl")


def _read(file: Path) -> list[dict]:
    found = []
    try:
        lines_ = file.read_text().splitlines()
    except OSError:
        return []
    for line in lines_:
        try:
            j = json.loads(line)
            _key(j), j["verdict"], j["why"], j["when"]  # a whole judgment has them all
            found.append(j)
        except (ValueError, KeyError, TypeError):
            continue  # a merge conflict's marker, or a line somebody edited
    return found


def load(top: Path) -> dict[tuple, dict]:
    """The newest judgment of each mutant, by what it changes and the code it was made on; none that was taken back."""
    every = sorted([*_read(_cached(top)), *_read(top / SHARED)], key=lambda j: j["when"])
    now = {_key(j): j for j in every}
    return {k: j for k, j in now.items() if j["verdict"] in VERDICTS}


# --- --judge ------------------------------------------------------------------------------------


def record(pairs: list[list[str]], why: str | None, share: bool, cwd: Path) -> int:
    """Save one judgment for each ``(id, verdict)``, and say where. ``share`` alone only makes the repository's file."""
    from app.services.mutate.command import git_top

    for mid, verdict in pairs:
        if verdict not in (*VERDICTS, "forget"):
            raise SystemExit(f"srcly mutate: --judge {mid} {verdict}: a judgment is {', '.join(VERDICTS)}, or forget to take one back")
    why = " ".join((why or "").split())
    if not why and any(v != "forget" for _, v in pairs):
        raise SystemExit('srcly mutate: --judge needs --why "<text>": the next reader has only that')
    said = []
    for mid, verdict in pairs:
        rec = caller.load(mid, cwd, "--judge")
        if "code" not in rec:
            raise SystemExit(f"srcly mutate: --judge {mid}: an older srcly recorded that mutant; run or --list it again first")
        said.append((rec, {"id": mid, "verdict": verdict, "why": why, "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           **{k: rec[k] for k in ("file", "symbol", "line", "kind", "old", "new", "code")}}))
    top = git_top(cwd)
    tops = [Path(rec["top"]) for rec, _ in said] or [top]
    for t in dict.fromkeys(tops):
        mine = [j for (rec, j) in said if Path(rec["top"]) == t]
        file = t / SHARED
        if share and not file.exists():
            old = _read(_cached(t))
            _append(file, old)
            print(f"srcly mutate: made {file}" + (f" with the {len(old)} judgments of your cache" if old else "")
                  + ". Commit it to share it; delete it to go back to your own cache.")
            if subprocess.run(["git", "check-ignore", "-q", SHARED], cwd=t).returncode == 0:
                print(f"srcly mutate: Git ignores {SHARED}, so nobody else gets it until you change .gitignore")
        to = file if file.exists() else _cached(t)
        if mine:
            _append(to, mine)
        for j in mine:
            print(f"{j['file']}:{j['line']} {j['kind']} [{j['id']}]: " + ("judgment taken back" if j["verdict"] == "forget" else
                                                                         f"{j['verdict']}, {j['why']}") + f" (in {to})")
    return 0


def _append(file: Path, judgments: list[dict]) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    cut = file.exists() and file.read_bytes()[-1:] not in (b"", b"\n")
    with open(file, "a") as f:
        f.write(("\n" if cut else "") + "".join(json.dumps(j, ensure_ascii=False) + "\n" for j in judgments))


# --- in a run -----------------------------------------------------------------------------------


def apply(targets, top: Path, result: dict) -> None:
    """Put each judgment on its survivor's row, and count the ones that the code has left behind."""
    known = load(top)
    if not known:
        return
    shown = 0
    for t in targets:
        name = _name(t.plan.symbol)
        for r in t.result.get("rows", []):
            if r["kind"] == "control" or "code" not in r:
                continue
            what = (t.rel_top, name, r["kind"], r["old"], r["new"])
            j = known.get((*what, r["code"]["text"], r["code"]["at"]))
            if j is not None and r["outcome"] in ("survived", confirm.UNCONFIRMED):
                r["judgment"] = {k: j[k] for k in ("verdict", "why", "when")}
                shown += 1
    texts = collections.defaultdict(set)  # the code each function's mutants change now
    for t in targets:
        for m in t.ms:
            if m.kind != "control":
                texts[t.rel_top, _name(t.plan.symbol)].add(place(t.plan, m)["text"])
    renewed = {k[:5] for k in known if k[5] in texts.get(k[:2], ())}  # judged again since the change
    dropped = collections.Counter(f"{k[0]}:{k[1]}" for k in known if k[:2] in texts and k[5] not in texts[k[:2]] and k[:5] not in renewed)
    result["judgments"] = {"shown": shown, "dropped": dict(dropped)}


def sunk(r: dict) -> bool:
    return r.get("judgment", {}).get("verdict") in SUNK


def order(r: dict) -> int:
    """What somebody said matters comes first."""
    return 0 if r.get("judgment", {}).get("verdict") == "matters" else 1


def mark(r: dict) -> list[str]:
    j = r.get("judgment")
    return [f"judged {j['verdict']} on {j['when'][:10]}: {j['why']}"] if j else []


def lines(res: dict, sunk_: list[tuple[dict, str]]) -> list[str]:
    """After the survivors: the ones judged harmless or noise (row, line), and how many judgments no longer hold."""
    out = []
    if sunk_:
        open_ = sum(r["outcome"] != "survived" for r, _ in sunk_)
        out += ["", f"{len(sunk_)} {'mutant' if open_ else 'survivor'}{'' if len(sunk_) == 1 else 's'} judged harmless or noise before"
                    + (f", {open_} of them not confirmed" if open_ else "") + ":", *(line for _, line in sunk_)]
    if dropped := (res.get("judgments") or {}).get("dropped"):
        n = sum(dropped.values())
        out += ["", f"{n} judgment{' no longer holds' if n == 1 else 's no longer hold'}, because the code changed since: {', '.join(sorted(dropped))}."]
    return out
