"""
Gestures in the code beside the gestures on a map.

The engine's ``gestures`` op lists every event handler with what it writes and a fingerprint of the code it runs. An
action of a map's ``viewport:`` block links to one with ``code: <file>::<Component>`` (and ``::<handler>`` when the
component has several for one gesture). ``stamp`` records each link's fingerprint in the lock; ``check`` compares them
and names the gestures whose code changed, grouped by the function that changed them.

All of it is read from code, not seen in the app. A gesture the code list leaves out is unknown, never "nothing".
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional

from app.services.dataflow import engine as dataflow_engine
from app.services.dataflow.engine import EngineError
from app.services.dataflow.models import Gesture, GesturesResult

SEP = "::"
_KEYS = {"esc": "escape", "up": "arrowup", "down": "arrowdown", "left": "arrowleft", "right": "arrowright", "return": "enter", "del": "delete"}
_MODS = {"cmd": "cmd", "ctrl": "cmd", "shift": "shift", "alt": "alt", "option": "alt"}
# A map says what a person does; the code may handle it through another event.
_ALSO = {"drag": ("drag", "press"), "type": ("type", "change")}
_DO_RE = re.compile(r"^((?:(?:shift|cmd|ctrl|alt)-)*)(double-click|right-click|click|hover|drag|drop|type|scroll|key|[a-z]+)\b\s*(\S*)", re.I)
# What a map lists. The rest (move, press, change, ...) is counted.
_LISTED = ("click", "double-click", "right-click", "key", "drag", "drop")


class ScanFailed(Exception):
    """The code could not be read, with the reason to print."""


class Do(NamedTuple):
    """One gesture, comparable between a map (``key Cmd-K``) and the code (``key cmd-k``)."""

    gesture: str
    key: str
    mods: tuple


def parse_do(text: str) -> Optional[Do]:
    m = _DO_RE.match(" ".join(text.split()))
    if not m:
        return None
    mods = [p for p in m.group(1).lower().split("-") if p]
    gesture, key = m.group(2).lower(), ""
    if gesture == "key":
        *more, key = m.group(3).lower().split("-") if m.group(3) != "-" else ["-"]
        mods += more
        key = _KEYS.get(key, key)
    return Do(gesture, key, tuple(sorted({_MODS.get(p, p) for p in mods})))


def scan(root: Path, components: Optional[List[str]] = None, registry: Any = None) -> GesturesResult:
    """Every gesture in the repo's code, or only those of the named components."""
    try:
        raw = (registry or dataflow_engine.registry).run_once(root, "gestures", {"components": sorted(set(components))} if components else {})
    except EngineError as exc:
        raise ScanFailed(exc.message) from exc
    return GesturesResult.model_validate(raw)


def find(gestures: List[Gesture], link: str, do: str) -> List[Gesture]:
    """
    The code's gestures a map action links to. The code lists a modifier only when it changes what runs, so a
    modifier with no row of its own acts as the plain gesture.
    """
    file, _, rest = link.partition(SEP)
    component, _, handler = rest.partition(SEP)
    want = parse_do(do)
    if want is None or len(want.mods) > 1:
        return []
    mine = [
        (g, d)
        for g in gestures
        if g.file == file.strip() and g.component == component.strip() and (not handler or g.handler == handler.strip()) and (d := parse_do(g.do))
    ]
    for gesture in _ALSO.get(want.gesture, (want.gesture,)):
        # Each handler decides for itself: one button can have its own Cmd-click beside another that has none.
        handlers: Dict[tuple, Dict[tuple, List[Gesture]]] = {}
        for g, d in mine:
            if d.gesture == gesture and d.key == want.key:
                handlers.setdefault((g.line, g.element, g.words, g.handler), {}).setdefault(d.mods, []).append(g)
        if hits := [g for by_mods in handlers.values() for g in by_mods.get(want.mods) or by_mods.get((), [])]:
            return hits
    return []


def links(raw: Any) -> List[Dict[str, str]]:
    """Each ``code:`` link of a map's actions, once per gesture: ``{key, code, do}``."""
    view = raw.get("viewport") if isinstance(raw, dict) else None
    actions = view.get("actions") if isinstance(view, dict) else None
    out: Dict[str, Dict[str, str]] = {}
    for a in actions if isinstance(actions, list) else []:
        if isinstance(a, dict) and isinstance(a.get("code"), str) and a.get("do"):
            code, do = a["code"].strip(), " ".join(str(a["do"]).split())
            out[link_key(code, do)] = {"key": link_key(code, do), "code": code, "do": do}
    return list(out.values())


def link_key(code: str, do: str) -> str:
    return f"{code} {do}"


def components_of(found: List[Dict[str, str]]) -> List[str]:
    return sorted({x["code"].split(SEP)[1].strip() for x in found if SEP in x["code"]})


def _digest(prints: List[str]) -> str:
    return prints[0] if len(prints) == 1 else hashlib.sha256(" ".join(prints).encode()).hexdigest()[:12]


def _read(link: Dict[str, str], result: GesturesResult) -> Optional[Dict[str, Any]]:
    hits = find(result.gestures, link["code"], link["do"])
    if not hits:
        return None
    reached = sorted({i for g in hits for i in g.reaches})
    return {"hash": _digest(sorted({g.fingerprint for g in hits})), "functions": {result.functions[i].id: result.functions[i].hash for i in reached}}


def stamped(found: List[Dict[str, str]], result: GesturesResult) -> Dict[str, Any]:
    """The lock's ``gestures`` block: each link's fingerprint, and the hash of each function it reaches (for naming the cause)."""
    read = {x["key"]: r for x in found if (r := _read(x, result))}
    functions = dict(sorted({i: h for r in read.values() for i, h in r["functions"].items()}.items()))
    index = {name: i for i, name in enumerate(functions)}
    return {
        "fingerprints": result.fingerprints,
        "links": {k: {"hash": r["hash"], "reaches": " ".join(str(i) for i in sorted(index[f] for f in r["functions"]))} for k, r in sorted(read.items())},
        "functions": functions,
    }


def compare(found: List[Dict[str, str]], lock: Optional[Dict[str, Any]], result: GesturesResult) -> Dict[str, Dict[str, Any]]:
    """
    Each link's state against the stamp: ``current``, ``changed`` (with ``because``: the functions that changed; empty
    when only the handler did), ``gone`` (stamped, no longer in the code), ``not-found`` (never was), ``unstamped``.
    """
    was = (lock or {}).get("gestures") or {}
    if was and was.get("fingerprints") != result.fingerprints:
        was = {}  # another srcly's fingerprints cannot be compared with these
    names, old = list(was.get("functions") or {}), was.get("functions") or {}
    out: Dict[str, Dict[str, Any]] = {}
    for x in found:
        before, now = (was.get("links") or {}).get(x["key"]), _read(x, result)
        state: Dict[str, Any] = {**x, "because": []}
        if now is None:
            state["state"] = "gone" if before else "not-found"
        elif before is None:
            state["state"] = "unstamped"
        elif before["hash"] == now["hash"]:
            state["state"] = "current"
        else:
            state["state"] = "changed"
            then = {names[int(i)]: old[names[int(i)]] for i in before["reaches"].split()}
            state["because"] = sorted(f for f in then.keys() | now["functions"].keys() if then.get(f) != now["functions"].get(f))
        out[x["key"]] = state
    return out


class Compared(NamedTuple):
    """One map's links against its stamp, and the lock block that would stamp them as they are now."""

    states: Dict[str, Dict[str, Any]]
    lock: Optional[Dict[str, Any]]
    failed: Optional[str] = None

    @property
    def moved(self) -> List[Dict[str, Any]]:
        return [s for s in self.states.values() if s["state"] in ("changed", "gone")]


def _sources(root: Path) -> str:
    """One hash over every code file and tsconfig (its path aliases pick files), so a check with nothing changed starts no engine."""
    from app.services.analysis import discover_files

    h = hashlib.sha256()
    root = root.resolve()
    files = [Path(p).resolve() for p in discover_files(root).files if str(p).endswith((".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs"))]
    folders = {folder for path in files for folder in path.parents if folder.is_relative_to(root)}
    configs = {c for folder in folders for c in folder.glob("[jt]sconfig*.json")}
    # A config can extend one with any name in any folder.
    more = list(configs)
    while more:
        config = more.pop()
        named = re.search(r'"extends"\s*:\s*(\[[^\]]*\]|"[^"]*")', config.read_text(encoding="utf-8", errors="replace"))
        for name in re.findall(r'"(\.[^"]*)"', named.group(1)) if named else []:
            for base in ((config.parent / name).resolve(), (config.parent / f"{name}.json").resolve()):
                if base.is_file() and base.is_relative_to(root) and base not in configs:
                    configs.add(base)
                    more.append(base)
    for path in sorted({*files, *configs}):
        h.update(str(path.relative_to(root)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()[:16]


def compare_all(root: Path, maps: List[tuple], registry: Any = None) -> Dict[str, Compared]:
    """``(map, its links, its lock)`` → each map's links compared, with one scan for all of them."""
    if not maps:
        return {}
    now = _sources(root)
    blocks = {rel: (lock or {}).get("gestures") or {} for rel, _, lock in maps}
    if all(blocks[rel].get("sources") == now and {x["key"] for x in found} <= set(blocks[rel]["links"]) for rel, found, _ in maps):
        return {rel: Compared({x["key"]: {**x, "state": "current", "because": []} for x in found}, blocks[rel]) for rel, found, _ in maps}
    try:
        result = scan(root, components_of([x for _, found, _ in maps for x in found]), registry)
    except ScanFailed as exc:
        # Not compared is not current: the states are unknown and the file rule stands. The old stamp is kept.
        return {rel: Compared({x["key"]: {**x, "state": None, "because": []} for x in found}, blocks[rel] or None, str(exc)) for rel, found, _ in maps}
    return {rel: Compared(compare(found, lock, result), {"sources": now, **stamped(found, result)}) for rel, found, lock in maps}


def render_states(states: Dict[str, Dict[str, Any]], failed: Optional[str] = None) -> List[str]:
    """``check``'s lines: the changed gestures, one group for each cause."""
    if failed:
        return [f"  gestures: {len(states)} linked, not compared ({failed}); their files are checked instead"]
    by: Dict[str, int] = {}
    for s in states.values():
        by[s["state"]] = by.get(s["state"], 0) + 1
    out = [f"  gestures: {len(states)} linked to code · " + ", ".join(f"{n} {k}" for k, n in sorted(by.items()))]
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for s in states.values():
        if s["state"] in ("changed", "gone"):
            groups.setdefault((s["state"], tuple(s["because"])), []).append(s)
    for (state, because), rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        why = "no such gesture in the code any more" if state == "gone" else ", ".join(because[:3]) + (f" and {len(because) - 3} more" if len(because) > 3 else "") if because else "the handler itself"
        out.append(f"  {state:<8} {why}")
        out += [f"             {r['do']} · {r['code']}" for r in rows]
    return out


def _short(text: str, most: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= most else text[: most - 1] + "…"


# How a write is kept, not what a person sees: listed only when a gesture does nothing else.
_PLUMBING = re.compile(r"Storage\.|history\.(push|replace)State|\.focus$|\.scrollIntoView$")


# A value that says itself what is written.
_LITERAL = re.compile(r"""["'`{]|=>|^(null|true|false|undefined|-?\d.*)$""")


def _effects(g: Gesture, most: int = 3) -> str:
    if not g.effects:
        return "not read"
    # The same write under several conditions is one write.
    seen: Dict[str, List[str]] = {}
    for e in [e for e in g.effects if not _PLUMBING.search(e.target)] or g.effects:
        # `location = next` says less than the call that led to it, `go({ code })`.
        text = _short(e.via, 60) if e.via and not _LITERAL.search(e.value) else f"{e.target} = {_short(e.value, 40)}" if e.value else e.target
        when = " & ".join(e.when)
        if when not in seen.setdefault(text, []):
            seen[text].append(when)
    parts = [text + (f" [{_short(when[0], 60)}]" if len(when) == 1 and when[0] else f" [{len(when)} cases]" if len(when) > 1 else "") for text, when in seen.items()]
    more = len(parts) - most
    return "; ".join(parts[:most]) + (f"; +{more} more" if more > 0 else "")


def listing(result: GesturesResult, m: Optional[Dict[str, Any]] = None, surface: Optional[str] = None, component: Optional[str] = None, everything: bool = False) -> Dict[str, Any]:
    """
    The code's gestures by component. With a map: only those in its surfaces' files, each marked ``on_map`` when the
    map has that gesture there, and ``unlinked``, the map's actions with no ``code``, each with the links that could be it.
    """
    surfaces = [s for s in (m or {}).get("surfaces", []) if surface is None or s["id"] == surface]
    owners: Dict[str, List[str]] = {}
    for s in surfaces:
        for f in s["files"]:
            owners.setdefault(f, []).append(s["id"])
    actions = ((m or {}).get("viewport") or {}).get("actions", [])
    dos = [(a, parse_do(a["do"]), {id(g) for g in find(result.gestures, a["code"]["link"], a["do"])} if a.get("code") else None) for a in actions]
    # The board draws the surfaces that have an action. The others are counted, not listed, unless one is asked for.
    drawn = {a["in"] for a in actions if a["in"]} if surface is None and component is None and not everything else set()
    other: Dict[str, int] = {}
    groups: Dict[tuple, Dict[str, Any]] = {}
    left_out: Dict[str, int] = {}
    for g in result.gestures:
        if m is not None and g.file not in owners or component and g.component != component:
            continue
        d = parse_do(g.do)
        if d is None or not everything and d.gesture not in _LISTED:
            kind = d.gesture if d else g.do
            left_out[kind] = left_out.get(kind, 0) + 1
            continue
        if drawn and not drawn & set(owners[g.file]):
            for s_id in owners[g.file]:
                other[s_id] = other.get(s_id, 0) + 1
            continue
        on_map = None
        if m is not None:
            on_map = any(ad == d and (id(g) in linked if linked is not None else a["in"] in owners[g.file] or a["in"] is None) for a, ad, linked in dos)
        group = groups.setdefault((g.file, g.component), {"code": f"{g.file}{SEP}{g.component}", "surfaces": owners.get(g.file, []), "gestures": []})
        group["gestures"].append({**g.model_dump(by_alias=True, exclude={"reaches"}), "on_map": on_map})
    unlinked = []
    for a in actions:
        if a.get("code") or a["dead"] or surface is not None and a["in"] != surface:
            continue
        files = {f for s in surfaces if a["in"] in (None, s["id"]) for f in s["files"]}
        could = {f"{g.file}{SEP}{g.component}" for g in result.gestures if g.file in files}
        unlinked.append({"id": a["id"], "in": a["in"], "object": a["object"], "do": a["do"], "could_be": sorted(c for c in could if find(result.gestures, c, a["do"])), "elsewhere": []})
        if not unlinked[-1]["could_be"]:
            others = {f"{g.file}{SEP}{g.component}" for g in result.gestures if not g.global_ and g.file not in files}
            unlinked[-1]["elsewhere"] = sorted(c for c in others if find(result.gestures, c, a["do"]))
    return {"components": list(groups.values()), "left_out": left_out, "other_surfaces": other, "unlinked": unlinked, "read_from": "code, not seen in the app"}


def _rows(gestures: List[Dict[str, Any]]) -> List[str]:
    """One line a gesture. Keys of one handler with one result share a line, and a modifier with no known effect is only counted."""
    rows: Dict[tuple, List[str]] = {}
    unread: Dict[tuple, int] = {}
    for g in gestures:
        about = " ".join(x for x in (f"on a {_short(g['item'], 30)}" if g["item"] else "", f'"{_short(g["words"], 36)}"' if g["words"] else "", "anywhere" if g["global"] else "") if x)
        at = (g["line"], about)
        if not g["effectCount"] and g["modifiers"]:
            unread[at] = unread.get(at, 0) + 1
            continue
        does = _effects(Gesture.model_validate(g | {"reaches": []}))
        rows.setdefault((*at, does, g["on_map"]), []).append(g["do"])
    out = []
    for (line, about, does, on_map), dos in rows.items():
        keys = [d.removeprefix("key ") for d in dos if d.startswith("key ")]
        what = ", ".join([d for d in dos if not d.startswith("key ")] + ([f"key {' / '.join(keys)}"] if keys else []))
        more = unread.pop((line, about), 0)
        out.append(f"  {'+ ' if on_map is False else ''}{what}" + (f" {about}" if about else "") + f" :{line} → {does}" + (f"  ({more} more with a modifier, not read)" if more else ""))
    out += [f"  {n} with a modifier{f' {about}' if about else ''} :{line} → not read" for (line, about), n in unread.items()]
    return out


def render_listing(data: Dict[str, Any]) -> str:
    marked = any(g["on_map"] is False for c in data["components"] for g in c["gestures"])
    out = ["Read from code, not seen in the app. A gesture that is not listed is unknown, not dead." + (" + = not on the map." if marked else "")]
    for c in data["components"]:
        out.append(f"\n{c['code']}" + (f"  ({', '.join(c['surfaces'])})" if c["surfaces"] else ""))
        out += _rows(c["gestures"])
    if data["left_out"]:
        out.append("\nLeft out (--all lists them): " + ", ".join(f"{n} {k}" for k, n in sorted(data["left_out"].items(), key=lambda kv: -kv[1])))
    if data["other_surfaces"]:
        out.append("\nSurfaces with no viewport action (--surface lists one): " + ", ".join(f"{s} {n}" for s, n in data["other_surfaces"].items()))
    if data["unlinked"]:
        out.append("\nMap actions with no `code:` link, and what each could be:")
        by: Dict[tuple, List[str]] = {}
        for u in data["unlinked"]:
            by.setdefault((u["in"] or "anywhere", u["do"], tuple(u["could_be"]), tuple(u["elsewhere"])), []).append(u["id"])
        for (where, do, could, away), ids in by.items():
            out.append(f"  {', '.join(ids)}  {where} · {do}  → " + (" or ".join(could) or "nothing in the surface's files handles it" + (f"; elsewhere {', '.join(away[:6])}" + (f" and {len(away) - 6} more" if len(away) > 6 else "") if away else "")))
    return "\n".join(out)
