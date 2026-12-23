"""
What a viewport block says about an app's controls, read three ways from the same stated facts (`journeys_viewport.py`).

- ``controls``: every object against every pane that shows it, gesture by gesture, view by view. A cell says what the
  gesture does there, that it does nothing, or that nobody has said: the grid shows where a context menu or a key
  that works in one pane is missing in the next.
- ``changes``: the open findings grouped by the one change that would close them, most findings first, each with a
  brief to hand on.
- ``evidence``: the states that show a finding, in the order it happens, so a reader sees it on the screenshots.

Nothing here is a new finding, and an empty cell is never a fault: it is a gesture to try in the app.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

EVERYWHERE = "everywhere"


def _key(x: Any) -> str:
    return " ".join(str(x or "").split()).casefold()


def listed(xs: List[str]) -> str:
    """"A", "A and B", "A, B and C": each once."""
    xs = list(dict.fromkeys(xs))
    return xs[0] if len(xs) == 1 else f"{', '.join(xs[:-1])} and {xs[-1]}" if xs else ""


def view_names(v: Dict[str, Any], titles: Dict[str, str]) -> Dict[str, str]:
    """Each state's view by a name short enough for a column: its main panes, or with more than two its first state."""
    mains = [p["id"] for p in v["panes"] if p["at"] == "main"]
    names: Dict[tuple, str] = {}
    out = {}
    for s in v["states"]:
        on = [s["shows"][p] for p in mains if p in s["shows"]]
        out[s["id"]] = names.setdefault(tuple(on), listed([titles[x] for x in on]) if 0 < len(on) < 3 else s["title"])
    return out


def controls(v: Dict[str, Any], titles: Dict[str, str]) -> Dict[str, Any]:
    """
    ``{views, rows, single, untried}``. A view is what the main pane holds, with one column per pane surface beside it;
    what is on every screen stands in columns of its own. An object on one surface with one gesture (a button), and
    whatever an overlay offers for the one thing it opened on, has nothing to be compared with: ``single`` lists it.
    """
    at = {p["id"]: p["at"] for p in v["panes"]}
    states = {s["id"]: s for s in v["states"]}
    mains = [p for p, where in at.items() if where == "main"]
    view_of = {sid: "|".join(s["shows"].get(p, "") for p in mains) for sid, s in states.items()}
    floats = {sid: {x for p, x in s["shows"].items() if at[p] == "over"} for sid, s in states.items()}
    overlays = {x for xs in floats.values() for x in xs}
    placed = {x for s in states.values() for x in s["shows"].values()}

    names = view_names(v, titles)
    views: Dict[str, Dict[str, Any]] = {}
    for sid, s in states.items():
        view = views.setdefault(view_of[sid], {"id": view_of[sid], "title": names[sid], "surfaces": []})
        # The main pane last: a side pane reads beside the view it stands next to.
        for p in sorted((p for p in s["shows"] if at[p] != "over"), key=lambda p: at[p] == "main"):
            if s["shows"][p] not in view["surfaces"]:
                view["surfaces"].append(s["shows"][p])

    def column(a: Dict[str, Any], sid: str) -> tuple:
        if a["in"] is None or a["in"] not in placed:
            return (EVERYWHERE, a["in"])
        return (view_of[sid], a["in"])

    cells: Dict[tuple, List[Dict[str, Any]]] = {}
    gestures: Dict[str, List[str]] = {}
    homes: Dict[str, set] = {}
    name: Dict[str, Optional[str]] = {}
    for a in v["actions"]:
        if a["in"] in overlays:
            continue
        obj = _key(a["object"])
        name.setdefault(obj, a["object"])
        homes.setdefault(obj, set()).add(a["in"])
        if a["do"] not in gestures.setdefault(obj, []):
            gestures[obj].append(a["do"])
        for col in dict.fromkeys(column(a, sid) for sid in a["states"]):
            cells.setdefault((obj, a["do"], *col), []).append(a)
    loose = list(dict.fromkeys(k[3] for k in cells if k[2] == EVERYWHERE))
    if loose:
        views[EVERYWHERE] = {"id": EVERYWHERE, "title": "On every screen", "surfaces": loose}

    def answers(cells: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The row by what the gesture does, for a window with too many panes for a column each: ``[{does, kind, places, actions, silent}]``."""
        by: Dict[tuple, Dict[str, Any]] = {}
        columns_of: Dict[Any, int] = {}
        for c in cells:
            columns_of[c["in"]] = columns_of.get(c["in"], 0) + bool(c["actions"] or c["untried"])
        for c in cells:
            said = [("works", d) for d in c["does"]] + ([("dead", "nothing")] if c["dead"] else []) + ([("untried", "?")] if c["untried"] else [])
            for kind, does in said:
                g = by.setdefault((kind, _key(does)), {"does": does, "kind": kind, "at": {}, "actions": [], "silent": []})
                g["at"].setdefault(c["in"], []).append(c["view"])
                g["silent"] += [{"in": c["in"], "states": c["silent"]}] if c["silent"] else []
                g["actions"] += [i for i in c["actions"] if i not in g["actions"] and by_id[i]["dead"] == (kind == "dead") and (kind == "dead" or _key(by_id[i]["does"]) == _key(does))]
        order = ("works", "dead", "untried")
        out = []
        for g in sorted(by.values(), key=lambda g: order.index(g["kind"])):
            # The view is named only when the pane answers in another way elsewhere.
            places = [
                (titles[on] if on else "Any screen") + ("" if len(at) == columns_of[on] or EVERYWHERE in at else f" ({listed([views[x]['title'] for x in at])})")
                for on, at in g["at"].items()
            ]
            out.append({"does": g["does"], "kind": g["kind"], "places": places, "actions": g["actions"], "silent": g["silent"]})
        return out

    by_id = {a["id"]: a for a in v["actions"]}
    compared = [o for o in gestures if o and (len(homes[o]) > 1 or len(gestures[o]) > 1)]
    columns = [(view["id"], on) for view in views.values() for on in view["surfaces"]]
    used = {(k[2], k[3]) for k in cells if k[0] in compared}
    rows, untried = [], []
    for obj in sorted(compared, key=lambda o: -sum(1 for k in cells if k[0] == o)):
        for do in gestures[obj]:
            row = {"object": name[obj], "do": do, "cells": []}
            for vid, on in columns:
                if (vid, on) not in used:
                    continue
                acts = cells.get((obj, do, vid, on), [])
                # The view's own states where the map says nothing of this gesture, though it does in others.
                own = [sid for sid in states if view_of[sid] == vid and not floats[sid] and on in states[sid]["shows"].values()]
                silent = [sid for sid in own if not any(sid in a["states"] for a in acts)] if acts else []
                cell = {"view": vid, "in": on, "actions": [a["id"] for a in acts], "does": list(dict.fromkeys(a["does"] for a in acts if not a["dead"])), "dead": any(a["dead"] for a in acts), "silent": silent}
                cell["untried"] = not acts and on in homes[obj] and vid != EVERYWHERE
                if cell["untried"]:
                    untried.append({"object": name[obj], "do": do, "in": on, "view": vid})
                row["cells"].append(cell)
            row["answers"] = answers(row["cells"])
            rows.append(row)
    for view in views.values():
        view["surfaces"] = [on for on in view["surfaces"] if (view["id"], on) in used]
    return {
        "views": [view for view in views.values() if view["surfaces"]],
        "rows": rows,
        "single": [a["id"] for a in v["actions"] if a["in"] in overlays or _key(a["object"]) not in compared],
        "untried": untried,
    }


def evidence(f: Dict[str, Any], v: Dict[str, Any], titles: Dict[str, str]) -> List[Dict[str, str]]:
    """``[{state, say}]``: what to look at, in order. An action with a result shows the state it leads to."""
    states = {s["id"]: s for s in v["states"]}
    acts = [a for a in v["actions"] if a["id"] in f["actions"]]
    out: List[Dict[str, str]] = []

    def show(sid: str, say: str) -> None:
        # Two results on one state share its picture, and both are said.
        e = next((e for e in out if e["state"] == sid), None)
        say = say[:1].upper() + say[1:]
        if e is None:
            out.append({"state": sid, "say": say})
        elif say not in e["say"].split("; "):
            e["say"] += f"; {say}"

    if not acts:
        for sid in f["states"]:
            show(sid, f"{states[sid]['pick']} is picked" if states[sid]["pick"] else states[sid]["title"])
        return out
    if f["rule"] == "pick-lost":
        for sid in f["states"][:1]:
            show(sid, f"before: {states[sid]['pick']} is picked")
        show(acts[0]["to"], f"after {acts[0]['do']}{' ' + acts[0]['object'] if acts[0]['object'] else ''}: nothing is picked")
        return out
    # One result is one picture, however many views give it: the state it leads to, where an action names one.
    by: Dict[str, List[Dict[str, Any]]] = {}
    for a in acts:
        by.setdefault(_key(a["does"]), []).append(a)
    says: Dict[Any, set] = {}
    for a in acts:
        says.setdefault(a["in"], set()).add(_key(a["does"]))
    for same in by.values():
        # A pane that always gives this result shows it better than one that gives two of them.
        a = min(same, key=lambda a: (len(says[a["in"]]), not a["to"]))
        here = next((s for s in a["states"] if s in f["states"]), a["states"][0])
        where = f" in {titles[a['in']]}" if a["in"] else ""
        if a["dead"]:
            show(here, f"{a['do']}{where}: nothing happens")
        else:
            # A missing hint is missing before the gesture, so that is the state to look at.
            show(here if f["rule"] == "unhinted" else a["to"] or here, f"{a['do']}{where}: {a['does']}")
    return out


# The one change that closes a kind of finding: ``(what it is grouped by, what to do)``. Said as what the screen would
# then do; how to build it is the reader's.
def _changes() -> Dict[str, tuple]:
    first = lambda g: g["acts"][0]  # noqa: E731
    place = lambda a, t: t[a["in"]] if a["in"] else "any screen"  # noqa: E731
    by_place: Callable = lambda f, acts, states: (acts[0]["in"], _key(acts[0]["do"]))  # noqa: E731
    what = lambda g: listed([a["object"] for a in g["acts"] if a["object"]])  # noqa: E731
    dos = lambda g: listed([a["do"] for a in g["acts"]])  # noqa: E731
    on = lambda g: f" on {what(g)}" if what(g) else ""  # noqa: E731
    return {
        "pick-lost": (lambda f, acts, states: acts[0]["in"], lambda g, t: f"Keep the pick when {place(first(g), t)} opens {listed([g['states'][a['to']]['title'] for a in g['acts']])}"),
        "two-results": (by_place, lambda g, t: f"Give {first(g)['do']} in {place(first(g), t)} one result in every view{on(g)}"),
        # An object's gestures should mean one thing each wherever it is drawn: one change for the object.
        "panes-differ": (lambda f, acts, states: _key(acts[0]["object"]), lambda g, t: f"Give {dos(g)} one result in every pane{on(g)}"),
        "one-pane-only": (
            lambda f, acts, states: _key(acts[0]["do"]),
            lambda g, t: f"Make {first(g)['do']} work in {listed([place(a, t) for a in g['acts'] if a['dead']])} too{on(g)}",
        ),
        # One line of help, or one shortcuts dialog, can name them all.
        "unhinted": (lambda f, acts, states: "hints", lambda g, t: f"Say on screen that {dos(g)} work{'' if len({_key(a['do']) for a in g['acts']}) > 1 else 's'}"),
        "unclear-result": (by_place, lambda g, t: f"Show which result {first(g)['do']} gives before it runs"),
        "no-way-back": (by_place, lambda g, t: f"Add a way back from {first(g)['do']} in {place(first(g), t)}{on(g)}"),
        "pick-ignored": (by_place, lambda g, t: f"Make {first(g)['do']} act on the pick when there is one"),
        "pick-not-marked": (lambda f, acts, states: "main", lambda g, t: f"Mark the pick in the main view in {listed([g['states'][s]['title'] for f in g['findings'] for s in f['states']])}"),
        "panes-disagree": (lambda f, acts, states: "panes", lambda g, t: f"Make every pane show one pick in {listed([g['states'][s]['title'] for f in g['findings'] for s in f['states']])}"),
    }


def changes(v: Dict[str, Any], titles: Dict[str, str], map_file: str) -> List[Dict[str, Any]]:
    """``[{text, rule, findings, brief}]``: the open findings by the change that would close them, most first, hints last."""
    states = {s["id"]: s for s in v["states"]}
    actions = {a["id"]: a for a in v["actions"]}
    kinds = _changes()
    groups: Dict[tuple, Dict[str, Any]] = {}
    for f in v["findings"]:
        if f["meant"]:
            continue
        acts = [actions[i] for i in f["actions"]]
        g = groups.setdefault((f["rule"], kinds[f["rule"]][0](f, acts, states)), {"rule": f["rule"], "findings": [], "acts": [], "states": states})
        g["findings"].append(f)
        g["acts"] += [a for a in acts if a not in g["acts"]]
    out = []
    for g in groups.values():
        text = kinds[g["rule"]][1](g, titles)
        seen = list(dict.fromkeys(e["state"] for f in g["findings"] for e in f["evidence"]))
        shots = [f"{states[s]['title']} ({x['src']})" for s in seen for x in states[s]["shots"][:1]]
        cites = list(dict.fromkeys(c["cite"] for a in g["acts"] for c in a["cites"]))
        brief = [f"# {text}", "", "On screen today:", *[f"- {f['text']}" for f in g["findings"]]]
        brief += ["", f"Screenshots, beside {map_file}: {'; '.join(shots)}"] if shots else []
        brief += ["", f"Code: {', '.join(cites)}"] if cites else []
        brief += ["", f"Done when the app does it, `{map_file}` says so, and `srcly journeys show --viewport --map {map_file}` no longer lists {'it' if len(g['findings']) == 1 else 'these'}."]
        out.append({"text": text, "rule": g["rule"], "findings": [f["id"] for f in g["findings"]], "brief": "\n".join(brief)})
    # A missing hint costs less than a wrong or lost result, so hints come last.
    return sorted(out, key=lambda c: (c["rule"] == "unhinted", -len(c["findings"])))


def render(v: Dict[str, Any], titles: Dict[str, str]) -> List[str]:
    """The CHANGES and CONTROLS blocks of ``show --viewport``."""
    c = v["controls"]
    out = []
    if v["changes"]:
        n = sum(len(x["findings"]) for x in v["changes"])
        out += ["", f"CHANGES, {len(v['changes'])} that would close the {n} finding{'' if n == 1 else 's'}"]
        out += [f"  {len(x['findings'])}  {x['text']}" for x in v["changes"]]
    if c["rows"]:
        out += ["", "CONTROLS, one gesture on one object, pane by pane; ? is not tried yet, so try it in the app"]
        last = None
        for r in c["rows"]:
            if r["object"] != last:
                out.append(f"  {r['object']}")
                last = r["object"]
            out.append(f"    {r['do']}")
            out += [f"      {x['does']}: {', '.join(x['places'])}" for x in r["answers"]]
    return out
