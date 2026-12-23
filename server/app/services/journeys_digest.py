"""
What a user flow map adds up to, computed once for the view and the CLI: each path's odds and hardest step, each
scenario's verdict (best path today against the proposal), the build list the proposals imply, and which moves
no scenario walks. ``srcly journeys show`` prints it as text an agent can read in one call.

Odds are the author's estimates: ``p`` is the chance a read-in person (uses the app regularly, told about each
feature once) gets a step right, and a path's odds are the product of its steps' estimates. A path with any step left
unestimated has no odds (``None``), never 0.

Moving to a new feature is its own figure, not part of ``p``: a step's ``uptake`` is P(aware) × P(chooses it over the
way they know). A path's ``launch`` is the share who take it right after launch (the product of its steps' ``aware ×
chooses``) and the share who take it and land (that times the path's odds).

A step's ``outcome`` says why it fails when the odds alone do not: ``friction`` (hard to find or do; the odds say how
hard), ``blocked`` (the app cannot do it) or ``wrong-result`` (it does it and the result is wrong). A path with a
blocked or wrong-result step gets nobody to the expected result, so its odds are 0 whatever the estimates, and it reads
"not possible" or "wrong result", not a percentage. Such a step cites the code that breaks it (``journeys_cite``).
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.services import journeys_viewport as viewport

THINK = "think"
# Who walks a path: a regular user, or a power user who knows the shortcuts. The two are never compared with each other.
REGULAR, POWER = "regular", "power"
# The lift that makes a proposal worth building: 15 points.
WORTH = 0.15
EXISTS_TODAY = "exists today"
OUTCOMES = ("blocked", "wrong-result", "friction")
# The outcomes that end a job: the app cannot do it, or it does it and the result is wrong.
BREAKS = ("blocked", "wrong-result")
OUTCOME_TEXT = {"blocked": "not possible", "wrong-result": "wrong result"}
# Which zero-odds path is the better of two: one that ends with a wrong result got further than one that cannot start.
_OUTCOME_RANK = {"blocked": 0, "wrong-result": 1, None: 2}


def pct(p: Optional[float]) -> str:
    """An estimate as a share a person reads: ``<1%`` rather than ``0%`` for a path that almost never works."""
    if p is None:
        return "—"
    if 0 < p < 0.01:
        return "<1%"
    return f"{round(p * 100)}%"


def step_break(st: Dict[str, Any]) -> Optional[str]:
    """``blocked`` or ``wrong-result`` when the step ends the job, else None. Reads raw YAML and loaded steps alike."""
    o = str(st.get("outcome") or "").strip().lower()
    return o if o in BREAKS else None


def path_odds(steps: Iterable[Any]) -> Tuple[Optional[float], Optional[str], Optional[int]]:
    """
    A path's ``(odds, outcome, outcome_step)``. A blocked step anywhere makes the path blocked, else a wrong-result step
    makes it a wrong result; either way the odds are 0 and ``outcome_step`` is the first such step (1-based). Otherwise
    the odds are the product of the estimates, or None when a step has none. A ``check: true`` step is an observer's
    checkpoint, not something the person does: it is left out, so it neither lowers the odds nor leaves them unscored.
    """
    steps = [st for st in steps if isinstance(st, dict)]
    acts = [(i, st) for i, st in enumerate(steps) if not st.get("check")]
    breaks = [(i + 1, b) for i, st in acts if (b := step_break(st))]
    for kind in BREAKS:
        hit = next((i for i, b in breaks if b == kind), None)
        if hit is not None:
            return 0.0, kind, hit
    ps = [st.get("p") for _, st in acts]
    if not acts or not all(isinstance(p, (int, float)) for p in ps):
        return None, None, None
    odds = 1.0
    for p in ps:
        odds *= float(p)
    return odds, None, None


def odds_text(odds: Optional[float], outcome: Optional[str] = None, unscored: Optional[List[int]] = None) -> str:
    """A path's result as a person reads it: "not possible", "wrong result", "unscored" (a step has no estimate), or its odds."""
    if odds is None and unscored and not outcome:
        return "unscored"
    return OUTCOME_TEXT.get(outcome or "", None) or pct(odds)


def unscored_text(path: Dict[str, Any]) -> str:
    """"step 2 needs an estimate (p)" for an unscored path, else ""."""
    steps = path.get("unscored_steps") or []
    if not steps:
        return ""
    return f"step{'s' if len(steps) > 1 else ''} {', '.join(map(str, steps))} need{'s' if len(steps) == 1 else ''} an estimate (p)"


def _best(paths: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The path that gets the most people there; between two at 0, a wrong result beats not possible."""
    return max(paths, key=lambda p: (p["odds"], _OUTCOME_RANK.get(p.get("outcome"), 2)), default=None)


def _power(paths: List[Dict[str, Any]], today: Optional[Dict[str, Any]], proposed: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    The same job for a person who knows the shortcuts: their best path today against the proposal's. A side with no
    power path uses the regular one, which they can walk too. A power user mostly gains steps, not odds, so equal odds
    in fewer steps is better. None when the scenario has no scored power path.
    """
    mine = [p for p in paths if p["user"] == POWER and p["odds"] is not None]
    if not mine:
        return None

    def best(pool: List[Dict[str, Any]], other: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        return min(pool, key=lambda p: (-p["odds"], -_OUTCOME_RANK.get(p["outcome"], 2), p["steps"]), default=other)

    now = best([p for p in mine if p["kind"] != "proposed"], today)
    then = best([p for p in mine if p["kind"] == "proposed"], proposed)
    lift = round(then["odds"] - now["odds"], 4) if now and then else None
    said = lambda p: f"{odds_text(p['odds'], p['outcome'])} in {_plural(p['steps'], 'step')}"  # noqa: E731
    text = " → ".join([f"{said(now)} today ({now['name']})"] if now else []) + (f"{' → ' if now else ''}{said(then)} proposed ({then['name']})" if then else "")
    return {
        "today": now["id"] if now else None,
        "proposed": then["id"] if then else None,
        "lift": lift,
        "steps_saved": now["steps"] - then["steps"] if now and then else None,
        "better": lift is not None and not then["outcome"] and (lift >= WORTH or (lift >= 0 and then["steps"] < now["steps"])),
        "text": text,
    }


def _state(p: Optional[Dict[str, Any]]) -> Optional[str]:
    """What a scenario's best path of one kind comes to: blocked, wrong-result, possible, or None with no path."""
    return None if p is None else (p.get("outcome") or "possible")


def path_launch(steps: Iterable[Any], odds: Optional[float]) -> Optional[Dict[str, Any]]:
    """
    Right after launch: ``take``, the share who take the path (the product of its steps' ``aware × chooses``), and
    ``land``, the share who take it and get there (``take`` times the path's odds; None when the odds are). None when
    no step carries ``uptake``. ``measured`` only when every such step names the launch events it was measured from.
    """
    ups = [st["uptake"] for st in steps if isinstance(st, dict) and isinstance(st.get("uptake"), dict)]
    if not ups:
        return None
    take = 1.0
    for u in ups:
        take *= u["aware"] * u["chooses"]
    launch = {
        "take": round(take, 4),
        "land": None if odds is None else round(take * odds, 4),
        "steps": len(ups),
        "measured": all(u.get("measured") for u in ups),
        "sources": sorted({u["source"] for u in ups if u.get("measured")}),
    }
    # The view prints this text as it is, so show and the view never word the figures differently.
    launch["text"] = launch_text(launch)
    return launch


def launch_text(launch: Optional[Dict[str, Any]]) -> str:
    """"after launch 20% take it, 9% take it and land (estimates)", or "" for a path with no uptake."""
    if not launch:
        return ""
    land = f", {pct(launch['land'])} take it and land" if launch["land"] is not None else ""
    basis = f"measured: {', '.join(launch['sources'])}" if launch["measured"] else "estimates"
    return f"after launch {pct(launch['take'])} take it{land} ({basis})"


def _path(path: Dict[str, Any], verbs: Dict[str, str], unmapped: int) -> Dict[str, Any]:
    steps = path["steps"]
    odds, outcome, outcome_step = path_odds(steps)
    hardest = None
    biggest = None
    # The share of people still on the path after each step: the path's funnel. None from the first step with no
    # estimate on, since nobody knows how many get past it. A blocked or wrong-result step counts as 0: nobody gets
    # past it to the expected result, whatever came before.
    left: Optional[float] = 1.0
    survival: List[Optional[float]] = []
    unscored: List[int] = []
    for i, st in enumerate(steps):
        if st.get("check"):
            # An observer's checkpoint: everyone still on the path passes it.
            survival.append(None if left is None else round(left, 4))
            continue
        brk = step_break(st)
        p = 0.0 if brk else st.get("p")
        if not isinstance(p, (int, float)):
            unscored.append(i + 1)
            left = None
            survival.append(None)
            continue
        if p < 1 and (hardest is None or p < hardest["p"]):
            hardest = {"step": i + 1, "p": p, "at": st.get("at"), **({"outcome": brk} if brk else {})}
        if left is not None:
            lost = left * (1 - p)
            if lost > 0 and (biggest is None or lost > biggest["lost"]):
                biggest = {"step": i + 1, "lost": round(lost, 4), "at": st.get("at")}
        left = 0.0 if brk else None if left is None else left * p
        survival.append(None if left is None else round(left, 4))
    if outcome:
        # The step that decides the path's outcome is its hardest, even when an earlier step also breaks.
        st = steps[outcome_step - 1]
        hardest = {"step": outcome_step, "p": 0.0, "at": st.get("at"), "outcome": outcome}
        biggest = None  # nobody gets the expected result, so "where most stop" would only repeat the outcome
    think = sum(1 for st in steps if any(verbs.get(v) == THINK for v in st.get("verbs", [])))
    return {
        "id": path["id"],
        "name": path["name"],
        "kind": path["kind"],
        "user": path.get("user") or REGULAR,
        "steps": len(steps),
        "odds": odds,
        "outcome": outcome,
        "outcome_step": outcome_step,
        "launch": path_launch(steps, odds),
        "hardest": hardest,
        "biggest_loss": biggest,
        "think_steps": think,
        "unmapped_moves": unmapped,
        "survival": survival,
        # The steps that still need an estimate (p) when they leave the path unscored (odds None); else [].
        "unscored_steps": unscored if odds is None else [],
        "estimates": sum(1 for st in steps if not st.get("check") and isinstance(st.get("p"), (int, float))),
        "reasons": sum(1 for st in steps if not st.get("check") and isinstance(st.get("p"), (int, float)) and str(st.get("why") or "").strip()),
    }


def analyze(m: Dict[str, Any]) -> Dict[str, Any]:
    """The derived facts of a loaded map (``journeys.load``)."""
    verbs = m["verbs"]
    surfaces = {s["id"]: s for s in m["surfaces"]}
    unmapped: Dict[tuple, int] = {}
    for p in m["problems"]:
        if p.get("code") == "missing-move":
            key = (p.get("scenario"), p.get("path"))
            unmapped[key] = unmapped.get(key, 0) + 1

    scenarios = []
    walked = set()
    walked_ids = set()
    stood: Dict[str, List[Dict[str, Any]]] = {}
    build: Dict[str, Dict[str, Any]] = {}
    # The screens a scenario's regular paths need: its lift is theirs, not a power-only screen's.
    regular_needs = set()

    def need(at: str, scen_id: str, power: bool) -> Dict[str, Any]:
        """A new screen the scenario needs built, with its page (``part_of``) when the page is new too."""
        entry = build.setdefault(
            at, {"surface": at, "title": surfaces[at]["title"], "scenarios": [], "steps": 0, "adds": [], "effort": surfaces[at].get("effort"), "page": _page(at, surfaces)}
        )
        if scen_id not in entry["scenarios"]:
            entry["scenarios"].append(scen_id)
        if not power:
            regular_needs.add((at, scen_id))
        return entry
    for scen in m["scenarios"]:
        paths = [_path(p, verbs, unmapped.get((scen["id"], p["id"]), 0)) for p in scen["paths"]]
        regular = [p for p in paths if p["user"] != POWER]
        today = [p for p in regular if p["kind"] != "proposed" and p["odds"] is not None]
        proposed = [p for p in regular if p["kind"] == "proposed" and p["odds"] is not None]
        best_today = _best(today)
        best_proposed = _best(proposed)
        # Each kind's best scored path, else its first path (unscored): the comparison's cell for that kind.
        best_by_kind = {}
        for p in regular:
            if p["kind"] not in best_by_kind:
                best_by_kind[p["kind"]] = (_best([x for x in regular if x["kind"] == p["kind"] and x["odds"] is not None]) or p)["id"]
        needs: List[Dict[str, Any]] = []
        for raw in scen["paths"]:
            prev = None
            for i, st in enumerate(raw["steps"]):
                at = str(st.get("at") or "")
                hops = [*st.get("via", []), at]
                for j, a in enumerate(hops):
                    if prev and a and prev != a:
                        # A `via` label picks one move into `at` (journeys.resolve_via): count that one, or none.
                        if j == len(hops) - 1 and "move" in st:
                            walked_ids.add(st["move"])
                        else:
                            walked.add((prev, a))
                    prev = a or prev
                if at:
                    stood.setdefault(at, []).append({"scenario": scen["id"], "path": raw["id"], "step": i + 1})
                if raw["kind"] != "proposed":
                    continue
                adds = str(st.get("adds") or "").strip()
                new_surface = surfaces.get(at, {}).get("status") == "proposed"
                if adds and adds.lower().rstrip(".") != EXISTS_TODAY or new_surface:
                    needs.append({"step": i + 1, "at": at, "adds": adds or None, "new_surface": new_surface, **({"power": True} if raw.get("user") == POWER else {})})
                if new_surface:
                    entry = need(at, scen["id"], raw.get("user") == POWER)
                    entry["steps"] += 1
                    if adds and adds not in entry["adds"]:
                        entry["adds"].append(adds)
                    # A part cannot ship without its page: a new page is needed by every scenario that needs a part.
                    for page in _new_pages(at, surfaces):
                        need(page, scen["id"], raw.get("user") == POWER)
        best_click = _best([p for p in today if p["kind"] == "click"])
        stale = set(m["freshness"].get("stale_surfaces") or [])
        # A step also goes stale when code it cites changed: its outcome may no longer hold.
        cited = {(c["path"], c["step"]) for c in m["freshness"].get("stale_cites") or [] if c["scenario"] == scen["id"]}
        stale_steps = [
            {"path": raw["id"], "step": i + 1, "at": st.get("at")}
            for raw in scen["paths"]
            for i, st in enumerate(raw["steps"])
            if st.get("at") in stale or any(v in stale for v in st.get("via", [])) or (raw["id"], i + 1) in cited
        ]
        flags = []
        if best_today and best_proposed and best_proposed["odds"] <= best_today["odds"]:
            flags.append("proposal-not-better")
        if best_today and best_today["odds"] >= 0.5:
            flags.append("works-today")
        scenarios.append(
            {
                "id": scen["id"],
                "title": scen["title"],
                "question": scen.get("question"),
                "paths": paths,
                "best_today": best_today["id"] if best_today else None,
                "best_proposed": best_proposed["id"] if best_proposed else None,
                "best_by_kind": best_by_kind,
                # Paths left out of the comparison because a step has no estimate: the best is the best scored path.
                "unscored": [p["id"] for p in paths if p["unscored_steps"]],
                # blocked, wrong-result or possible: what the best path today (and the best proposed path) comes to.
                "today_outcome": _state(best_today),
                "proposed_outcome": _state(best_proposed),
                "lift": round(best_proposed["odds"] - best_today["odds"], 4) if best_today and best_proposed else None,
                "best_click": best_click["id"] if best_click else None,
                "click_lift": round(best_proposed["odds"] - best_click["odds"], 4) if best_click and best_proposed else None,
                "power": _power(paths, best_today, best_proposed),
                "needs": needs,
                "flags": flags,
                "stale_steps": stale_steps,
            }
        )

    # What each proposed screen is worth: each scenario's lift split evenly among the new screens it needs, so the
    # screens' lifts add up to the proposals' total and a scenario needing three screens is not counted three times.
    for b in build.values():
        share = 0.0
        for s in scenarios:
            if (b["surface"], s["id"]) in regular_needs:
                screens = [x for x in build.values() if (x["surface"], s["id"]) in regular_needs]
                share += max(s["lift"] or 0, 0) / max(len(screens), 1)
        b["lift"] = round(share, 4)
        # Points a unit of work buys (an S is one unit, M two, L four, XL eight). None when the screen has no size.
        b["value"] = round(share * 100 / b["effort"]["units"], 1) if b.get("effort") else None
    # A proposed path works only once the proposals its own proposal uses are built: their screens are part of its cost.
    of_path = {(scen["id"], p["id"]): p.get("proposal") for scen in m["scenarios"] for p in scen["paths"]}
    closures = m.get("closures") or {}
    for s in scenarios:
        pid = of_path.get((s["id"], s["best_proposed"] or (s["power"] or {}).get("proposed")))
        uses = set(closures.get(pid) or []) - {pid}
        s["decision"] = _for_power(s, _decision(s, build, [x for x in m["surfaces"] if x.get("proposal") in uses], surfaces))

    unused = [t["id"] for t in m["transitions"] if (t["from"], t["to"]) not in walked and t["id"] not in walked_ids]
    # Ranking by value for cost mixes badly with unsized screens (an unsized +40 would sink under a sized +3), so the
    # list ranks by points per unit only once every screen has a size, and says which ones still need one.
    # A screen only a power walk needs adds no points, so its missing size does not change how the rest rank.
    regular_screens = {at for at, _ in regular_needs}
    unsized = [b["surface"] for b in build.values() if b["value"] is None and b["surface"] in regular_screens]
    rank = "value" if build and not unsized else "lift"
    with_both = [s for s in scenarios if s["lift"] is not None]
    works = sum(1 for s in scenarios if "works-today" in s["flags"])
    lifted = sum(1 for s in with_both if s["lift"] > 0)
    headline = None
    if scenarios:
        headline = _today_line(scenarios, works)
        if with_both:
            even = sum(1 for s in with_both if next((p["odds"] or 0) for p in s["paths"] if p["id"] == s["best_proposed"]) >= 0.5)
            headline += f"; the proposed paths beat the best path today in {lifted} of {len(with_both)}, and reach even odds in {even}"
            still = sum(1 for s in with_both if s["proposed_outcome"] in BREAKS)
            if still:
                headline += f"; {still} {'is' if still == 1 else 'are'} still not possible or wrong with the proposal"
        headline += "."
    ranked = sorted(build.values(), key=lambda b: (-((b["value"] or 0) if rank == "value" else b["lift"]), -b["lift"], -len(b["scenarios"]), b["title"]))
    return {
        "headline": headline,
        "scenarios": scenarios,
        "build": ranked,
        # Each page whose parts are in the build list, with the page's own row (when it is new) and its parts.
        "pages": _pages(ranked, surfaces),
        # "value" when every screen has an effort size, so the list ranks by points per unit of work; else "lift".
        "build_rank": rank,
        "unsized": unsized,
        "unused_moves": unused,
        "stood_on": stood,
        "counts": {
            "surfaces": len(m["surfaces"]),
            "proposed_surfaces": sum(1 for s in m["surfaces"] if s["status"] == "proposed"),
            "moves": len(m["transitions"]),
            "proposed_moves": sum(1 for t in m["transitions"] if t["status"] == "proposed"),
            "scenarios": len(m["scenarios"]),
            "paths": sum(len(s["paths"]) for s in m["scenarios"]),
        },
    }


def _today_line(scenarios: List[Dict[str, Any]], works: int) -> str:
    """The headline's first clause: jobs counted by what today's best path comes to, when any step has an outcome."""
    n = len(scenarios)
    blocked = sum(1 for s in scenarios if s["today_outcome"] == "blocked")
    wrong = sum(1 for s in scenarios if s["today_outcome"] == "wrong-result")
    if not (blocked or wrong):
        return f"{works} of {n} scenarios work today at even odds or better"
    bits = [f"{blocked} not possible"] if blocked else []
    if wrong:
        bits.append(f"{wrong} {'gives' if wrong == 1 else 'give'} a wrong result")
    bits.append(f"{works} {'works' if works == 1 else 'work'} at even odds or better")
    return f"Today, of {n} scenarios: {', '.join(bits)}"


def _plural(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _page(sid: str, surfaces: Dict[str, Dict[str, Any]]) -> Optional[str]:
    """The page at the top of a part's ``part_of`` chain; None for a surface that is no part."""
    page = surfaces.get(sid, {}).get("part_of")
    seen = {sid}
    while page and surfaces.get(page, {}).get("part_of") and page not in seen:
        seen.add(page)
        page = surfaces[page]["part_of"]
    return page


def _new_pages(sid: str, surfaces: Dict[str, Dict[str, Any]]) -> List[str]:
    """The proposed pages a surface is a part of, nearest first: they must be built with it."""
    out: List[str] = []
    page = surfaces.get(sid, {}).get("part_of")
    while page and page in surfaces and page not in out and page != sid:
        if surfaces[page].get("status") == "proposed":
            out.append(page)
        page = surfaces[page].get("part_of")
    return out


def _pages(ranked: List[Dict[str, Any]], surfaces: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    The build list rolled up by page: each page with parts in the list, in the order its best row ranks, with the
    rows it holds (the page's own row first when the page is new), and their points and units together.
    """
    tops = list(dict.fromkeys(b["page"] or b["surface"] for b in ranked))
    out = []
    for top in tops:
        rows = [b for b in ranked if b["page"] == top]
        if not rows:
            continue
        rows = [b for b in ranked if b["surface"] == top] + rows
        sized = all(b.get("effort") for b in rows)
        units = sum(b["effort"]["units"] for b in rows if b.get("effort"))
        lift = round(sum(b["lift"] for b in rows), 4)
        out.append(
            {
                "surface": top,
                "title": surfaces.get(top, {}).get("title", top),
                "status": surfaces.get(top, {}).get("status"),
                "rows": [b["surface"] for b in rows],
                "lift": lift,
                "units": units,
                "unsized": [b["surface"] for b in rows if not b.get("effort")],
                "value": round(lift * 100 / units, 1) if sized and units else None,
            }
        )
    return out


def _decision(s: Dict[str, Any], build: Dict[str, Dict[str, Any]], used: List[Dict[str, Any]], surfaces: Optional[Dict[str, Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """
    Should the proposal be built, in one sentence: the odds it buys against the best path today, what it costs in
    new screens and changes (and the screens of the proposals it uses, which must be built first), and whether other
    scenarios share those screens. None without a proposed path.
    """
    paths = {p["id"]: p for p in s["paths"]}
    prop = paths.get(s["best_proposed"] or "")
    if not prop:
        return None
    today = paths.get(s["best_today"] or "")
    click = paths.get(s["best_click"] or "")
    # The cost of what a regular user gets: a screen only the power walk needs is not part of it.
    needs = [n for n in s["needs"] if not n.get("power")]
    screens = list(dict.fromkeys(x for n in needs if n["new_surface"] for x in [*reversed(_new_pages(n["at"], surfaces or {})), n["at"]]))
    changes = list(dict.fromkeys(n["at"] for n in needs if not n["new_surface"]))
    sizes = [(build.get(at, {}).get("effort") or {}).get("size") for at in screens]
    sized = f" ({' + '.join(sizes)})" if screens and all(sizes) else ""
    cost = f"{_plural(len(screens), 'new screen')}{sized} and {_plural(len(changes), 'change')}"
    used = [x for x in used if x["id"] not in screens]
    if used:
        used_sizes = [(x.get("effort") or {}).get("size") for x in used]
        cost += f", plus {_plural(len(used), 'screen')} from what it uses" + (f" ({' + '.join(used_sizes)})" if all(used_sizes) else "")
    others = sorted({o for at in screens for o in build.get(at, {}).get("scenarios", []) if o != s["id"]})
    shared = f"; {_plural(len(others), 'other scenario')} need{'s' if len(others) == 1 else ''} those screens too" if screens and others else ""
    if prop.get("outcome"):
        return {
            "verdict": "no",
            "sentence": f"Not on its own: the proposed path ({prop['name']}) is still {OUTCOME_TEXT[prop['outcome']]} at step {prop['outcome_step']}, for {cost}{shared}.",
        }
    if not today:
        return {"verdict": "unknown", "sentence": f"No path today has estimates; the proposal gets {pct(prop['odds'])} for {cost}{shared}."}
    lift = s["lift"] or 0
    where = f"{today['name']}, step {today['outcome_step']}" if today.get("outcome") else today["name"]
    head = f"{odds_text(today['odds'], today.get('outcome'))} today ({where}) → {pct(prop['odds'])} proposed"
    if lift >= WORTH:
        return {"verdict": "build", "sentence": f"Worth building: {head}, +{round(lift * 100)} points for {cost}{shared}."}
    if lift > 0:
        return {"verdict": "weak", "sentence": f"Small gain: {head}, +{round(lift * 100)} points for {cost}{shared}."}
    sentence = f"Not on its own: {pct(prop['odds'])} proposed is no better than {pct(today['odds'])} with {today['name']} today"
    if click and click["id"] != today["id"] and (s["click_lift"] or 0) > 0:
        sentence += f"; it lifts clicking from {pct(click['odds'])} to {pct(prop['odds'])}"
    return {"verdict": "no", "sentence": sentence + f", for {cost}{shared}."}


def _for_power(s: Dict[str, Any], decision: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A proposal that does not lift regular users can still be worth building for power users: the decision says so."""
    if not (s["power"] and s["power"]["better"]):
        return decision
    if decision is None:
        return {"verdict": "power", "sentence": f"For power users only: {s['power']['text']}. No path is proposed for a regular user."}
    if decision["verdict"] != "no":
        return decision
    return {"verdict": "power", "sentence": f"For power users only: {s['power']['text']}. For a regular user: {decision['sentence'].removeprefix('Not on its own: ')}"}


# ---- `srcly journeys show` --------------------------------------------------------------------------------


def _problem_counts(m: Dict[str, Any]) -> str:
    counts: Dict[str, int] = {}
    for p in m["problems"]:
        counts[p["severity"]] = counts.get(p["severity"], 0) + 1
    return ", ".join(f"{counts.get(k, 0)} {k}{'s' if counts.get(k, 0) != 1 else ''}" for k in ("error", "warning", "hint"))


def _freshness_line(m: Dict[str, Any]) -> str:
    fr = m["freshness"]
    if fr["status"] == "no-files":
        return "Freshness: not linked to code (no surface names files), so srcly cannot tell when it goes stale"
    line = f"Freshness: {fr['status']}"
    if fr.get("stamped"):
        line += f", stamped {fr['stamped'][:10]}"
        if fr.get("commit"):
            line += f" at {fr['commit'][:8]}"
    changed = [f for f in fr["files"] if f["state"] in ("changed", "missing")]
    linked = [f["path"] for f in changed if f["surfaces"]]
    cited = [f for f in changed if not f["surfaces"]]
    if linked:
        line += f"; {len(linked)} linked files changed since (srcly journeys diff)"
    for f in cited:
        steps = ", ".join(f"{c['scenario']} · {c['path']} step {c['step']}" for c in f.get("steps", []))
        line += f"; cited code {f['path']} {f['state']} (cited by {steps})"
    moved = [x for x in fr.get("proposals") or [] if x["state"] != "current"]
    if moved:
        line += "; proposals " + ", ".join(f"{x['file']} {x['state']}" for x in moved)
    elif fr.get("map_edited"):
        line += "; the map was edited since the stamp"
    if fr.get("coverage") == "incomplete":
        line += "; stamped before proposals and cited code were recorded: stamp again"
    return line


def _cell(p: Optional[Dict[str, Any]]) -> str:
    return f"{p['steps']:>2} st {odds_text(p['odds'], p.get('outcome'), p.get('unscored_steps')):>12}" if p else "—".rjust(18)


def measured_text(fp: Dict[str, Any]) -> str:
    """A measured footprint in one line: code files, LOC, tests and capabilities, and what it was measured from."""
    loc = "LOC not measured" if fp["loc"] is None else f"{fp['loc']:,} LOC" + (f" ({_plural(fp['unmeasured'], 'file')} not measured)" if fp["unmeasured"] else "")
    of = f" of {fp['capability_count']}" if fp.get("capability_count") is not None else ""
    src = []
    if fp["concepts"]:
        src.append(_plural(len(fp["concepts"]), "concept"))
    if fp["touches"]:
        src.append(f"{len(fp['touches'])} {'capability' if len(fp['touches']) == 1 else 'capabilities'}")
    missing = [c["query"] for c in fp["concepts"] if not c["found"]] + [c["id"] for c in fp["touches"] if not c["found"]]
    # Without the checker, a concept's references are the files that name it, not those that read its members.
    names = f"; tree-sitter names, {fp.get('binder_reason') or 'no checker'}" if fp["concepts"] and fp.get("binder") not in (None, "checker") else ""
    return (
        f"{_plural(fp['files'], 'code file')}, {loc} · {_plural(fp['tests'], 'test file')} · {len(fp['capabilities'])}{of} capabilities"
        f" (from {' and '.join(src)}{'; not found: ' + ', '.join(missing) if missing else ''}{names})"
    )


def render_map(m: Dict[str, Any]) -> str:
    a = m["analysis"]
    c = a["counts"]
    out = [f"{m['title']} · {m['file']}"]
    if m.get("subtitle"):
        out.append(str(m["subtitle"]))
    out.append(
        f"{c['surfaces']} surfaces ({c['proposed_surfaces']} proposed) · {c['moves']} moves ({c['proposed_moves']} proposed; "
        f"{len(a['unused_moves'])} no scenario walks) · {c['scenarios']} scenarios"
    )
    out.append(_freshness_line(m))
    out.append(f"Problems: {_problem_counts(m)} (srcly journeys check --map {m['file']})")
    rows = [r for r in m.get("proposals") or []]
    if rows:
        names = {r["id"]: r["title"] for r in rows}
        sel = m.get("proposal")
        out.append(f"Showing: {'today only' if sel == 'today' else names.get(sel, sel)} (--proposal today|all|<id>; proposal files in {m.get('proposal_folder')}/)")
        out.append("")
        out.append("PROPOSALS, each against today on its own; points are the lift summed over the scenarios it improves")
        for r in rows:
            size = "+".join(s["effort"]["size"] for s in r["surfaces"] if s.get("effort")) or "—"
            per = f"{r['value']:.1f}/unit" if r.get("value") is not None else ("size?" if r["unsized"] else "—")
            uses = f" · uses {', '.join(r['uses'])}" if r.get("uses") else ""
            cost = f"{r['units']} units with what it uses" if r.get("uses") else f"{_plural(r['units'], 'unit')}"
            out.append(
                f"  {r['id']:<18} {r['title'][:34]:<34} lifts {r['lifted']} of {r['covered']} scenarios, +{round(r['points']):>3} points · "
                f"{_plural(len(r['surfaces']), 'new screen')} ({size}), {cost} · {per}{uses}"
            )
            for x in r.get("power") or []:
                out.append(f"      power user, {x['scenario']}: {x['text']}")
            if r.get("closes") and r["id"] != "all":
                out.append(f"      closes: {'; '.join(r['closes'])}")
            if r.get("work"):
                items = ", ".join(f"{w['title']} ({(w.get('effort') or {}).get('size') or 'no size'}{'' if w['own'] else ', from ' + w['proposal']})" for w in r["work"])
                out.append(f"      work: {items}")
            fp = r.get("measured") or {}
            if fp.get("own"):
                out.append(f"      measured: {measured_text(fp['own'])}")
            if fp.get("with_uses"):
                out.append(f"      measured with {', '.join(r['uses'])}: {measured_text(fp['with_uses'])}")
        order = m.get("build_order") or []
        if sel == "all" and len(order) > 1:
            out.append("")
            out.append("BUILD ORDER, each proposal after the proposals it uses; units are its own screens and work (S 1, M 2, L 4, XL 8), then the running total")
            measured = any(b.get("measured") for b in order)
            for i, b in enumerate(order, 1):
                sizes = "+".join(x["size"] or "?" for x in [*b["screens"], *b.get("work", [])]) or "nothing new"
                after = f" · after {', '.join(b['uses'])}" if b["uses"] else ""
                cycle = " · ! uses form a cycle" if b["cycle"] else ""
                unsized = f" · {_plural(len(b['unsized']), 'item')} without a size: {', '.join(b['unsized'])}" if b["unsized"] else ""
                out.append(
                    f"  {i}. {b['proposal']:<18} {b['title'][:34]:<34} {sizes} = {_plural(b['units'], 'unit')} ({b['total_units']} in all) · +{round(b['points'])} points{after}{unsized}{cycle}"
                )
                if measured:
                    fp = b.get("measured")
                    own = f"reaches {_plural(fp['files'], 'code file')}, {'LOC not measured' if fp['loc'] is None else format(fp['loc'], ',') + ' LOC'}" if fp else "names no touches or concepts"
                    if b["reached_files"] is None:
                        out.append(f"       {own}")
                        continue
                    if b["reached_loc"] is None:
                        loc = "LOC not measured"
                    else:
                        loc = f"{b['reached_loc']:,} LOC" + (f" ({_plural(b['reached_unmeasured'], 'file')} not measured)" if b.get("reached_unmeasured") else "")
                    out.append(f"       {own} · {_plural(b['reached_files'], 'file')}, {loc} with the steps above")
    if a["scenarios"]:
        out.append("Odds are the author's estimates of a read-in person getting each step right, multiplied along a path.")
        out.append("")
        if a["headline"]:
            out.append(a["headline"])
        kinds = [k for k in m["modalities"] if k != "proposed"] + ["proposed"]
        out.append("  ".join(["SCENARIO".ljust(44)] + [k.upper().ljust(18) for k in kinds] + ["HARDEST STEP TODAY"]))
        titles = {s["id"]: s["title"] for s in m["surfaces"]}
        for s in a["scenarios"]:
            by_id = {p["id"]: p for p in s["paths"]}
            best = {k: by_id[pid] for k, pid in s["best_by_kind"].items()}
            today = next((p for p in s["paths"] if p["id"] == s["best_today"]), None)
            hard = ""
            if today and today["hardest"]:
                h = today["hardest"]
                gets = OUTCOME_TEXT[h["outcome"]] if h.get("outcome") else f"{pct(h['p'])} get past it"
                hard = f"{today['name']} step {h['step']} {titles.get(h['at'], h['at'])} ({gets})"
            flag = "  ! proposal no better than today" if "proposal-not-better" in s["flags"] else ""
            for pid in s["unscored"]:
                flag += f"  ? unscored: {by_id[pid]['name']}, {unscored_text(by_id[pid])}"
            name = f"{s['id']} {s['title']}"
            out.append("  ".join([(name[:43] + "…" if len(name) > 44 else name).ljust(44)] + [_cell(best.get(k)) for k in kinds] + [hard]) + flag)
            if s["power"]:
                out.append(f"      power user: {s['power']['text']}{'  + better' if s['power']['better'] else ''}")
    if m.get("viewport"):
        out += ["", *viewport.render_summary(m["viewport"])]
    if a["build"]:
        out.append("")
        order = "points per unit of work (S 1, M 2, L 4, XL 8)" if a["build_rank"] == "value" else "points"
        out.append(f"PROPOSED SURFACES, what the proposals need built, by {order}; a scenario's lift is split among the new screens it needs")
        rows = {b["surface"]: b for b in a["build"]}
        pages = {p["surface"]: p for p in a.get("pages") or []}
        in_page = {sid for p in pages.values() for sid in p["rows"]}

        def row(b: Dict[str, Any], indent: str) -> str:
            size = f"{b['effort']['size']:<2} {b['value']:>5.1f}/unit" if b.get("effort") else "size?        "
            title = "(the page itself)" if b["surface"] in pages else b["title"]
            return (
                f"{indent}{b['surface']:<16} {title[:32]:<32} +{round(b['lift'] * 100):>3} points · {size} · "
                f"{_plural(len(b['scenarios']), 'scenario')} ({', '.join(b['scenarios'])}) · {_plural(b['steps'], 'step')}"
            )

        for b in a["build"]:
            top = b["page"] or b["surface"]
            if top in pages:
                if b["surface"] != pages[top]["rows"][0]:
                    continue
                p = pages[top]
                total = f"{p['units']} units, {p['value']:.1f}/unit" if p["value"] is not None else f"{p['units']} units so far, {len(p['unsized'])} unsized"
                out.append(f"  {p['surface']:<16} {p['title'][:32]:<32} +{round(p['lift'] * 100):>3} points · page of {_plural(len(p['rows']), 'screen')}: {total}")
                out.extend(row(rows[sid], "    ") for sid in p["rows"])
            elif b["surface"] not in in_page:
                out.append(row(b, "  "))
        if a["unsized"]:
            out.append(f"  {_plural(len(a['unsized']), 'screen')} without an effort size ({', '.join(a['unsized'])}): give each `effort: S|M|L|XL` to rank by value for cost")
    out.append("")
    out.append("SURFACES")
    ins: Dict[str, int] = {}
    outs: Dict[str, int] = {}
    for t in m["transitions"]:
        outs[t["from"]] = outs.get(t["from"], 0) + 1
        ins[t["to"]] = ins.get(t["to"], 0) + 1
    groups = {g["id"]: g["label"] for g in m["groups"]}
    for s in m["surfaces"]:
        tags = [s["status"]] if s["status"] != "today" else []
        if s["global"]:
            tags.append("global")
        stood = len(a["stood_on"].get(s["id"], []))
        out.append(
            f"  {s['id']:<16} {s['title'][:32]:<32} {groups.get(s['group'], s['group'] or '')[:18]:<18} "
            f"in {ins.get(s['id'], 0):>2} out {outs.get(s['id'], 0):>2} steps {stood:>2}"
            + (f"  [{', '.join(tags)}]" if tags else "")
            + (f"  files: {len(s['files'])}" if s["files"] else "")
        )
    out.append("")
    out.append("More: --scenario <id> for every step, --surface <id> for one surface, --format json for all of it.")
    return "\n".join(out)


def evidence_text(e: Dict[str, Any]) -> str:
    """An expectation's test, fixture and last recorded result, in one line."""
    ev = e.get("evidence") or {"state": "none"}
    ref = f"test {e['test']}" + ("" if e.get("test_found", True) else " (does not resolve)") if e.get("test") else "no test"
    ref += f" · fixture {e['fixture']}" if e.get("fixture") else ""
    at = f"at {(ev.get('commit') or 'no commit')[:8]}, {str(ev.get('recorded') or '')[:10]}"
    state = {
        "none": "no result recorded (srcly journeys record)",
        "pass": f"passes {at}",
        "fail": f"fails {at}",
        "stale": f"stale: {'passed' if ev.get('result') == 'pass' else 'failed'} {at}; {ev.get('why')}",
    }.get(ev["state"], ev["state"])
    return f"{ref} · {state}" if e.get("test") else ref


def render_scenario(m: Dict[str, Any], sid: str) -> str:
    scen = next((s for s in m["scenarios"] if s["id"] == sid), None)
    if scen is None:
        return f"No scenario {sid!r}; the map has {', '.join(s['id'] for s in m['scenarios']) or 'none'}."
    a = next(s for s in m["analysis"]["scenarios"] if s["id"] == sid)
    titles = {s["id"]: s["title"] for s in m["surfaces"]}
    probs: Dict[tuple, List[str]] = {}
    for p in m["problems"]:
        if p.get("scenario") == sid and p.get("step"):
            probs.setdefault((p.get("path"), p["step"]), []).append(p["message"].split(": ", 1)[-1])
    out = [f"{sid} · {scen['title']}"]
    for key, label in (("who", "Who"), ("question", "Asks"), ("story", "Story")):
        if scen.get(key):
            out.append(f"{label}: {' '.join(str(scen[key]).split())}")
    if a.get("decision"):
        out.append(f"Decision: {a['decision']['sentence']}")
    if a.get("power") and (a.get("decision") or {}).get("verdict") != "power":
        out.append(f"Power user: {a['power']['text']}")
    if a.get("stale_steps"):
        out.append(f"Stale: {len(a['stale_steps'])} steps stand on surfaces whose files changed since the stamp (srcly journeys diff)")
    out.append("")
    # Every path below is read against the same result, so it comes first, once.
    if scen.get("expect"):
        out.append("EXPECTED, where every path below ends (what they should end up saying)")
        for e in scen["expect"]:
            out.append(f"  {e.get('value')}" + (f" · {e['where']}" if e.get("where") else "") + (f" — {' '.join(str(e['means']).split())}" if e.get("means") else ""))
            if e.get("test") or e.get("fixture"):
                out.append(f"      {evidence_text(e)}")
        out.append("")
    for raw, p in zip(scen["paths"], a["paths"]):
        head = f"PATH {p['id']} · {p['name']} ({p['kind']}{', power user' if p['user'] == POWER else ''}): {p['steps']} steps, "
        if p.get("outcome"):
            at = raw["steps"][p["outcome_step"] - 1].get("at")
            head += f"{OUTCOME_TEXT[p['outcome']]}: step {p['outcome_step']} ({titles.get(str(at), at)})"
        elif p["unscored_steps"]:
            head += f"unscored: {unscored_text(p)}"
        else:
            head += f"gets there {pct(p['odds'])}"
        if p["hardest"] and not p.get("outcome"):
            head += f"; hardest step {p['hardest']['step']} ({pct(p['hardest']['p'])} get past it)"
        if p["biggest_loss"] and (not p["hardest"] or p["biggest_loss"]["step"] != p["hardest"]["step"]):
            # A different step from the hardest: an easier step early on can drop more people than a harder one later.
            head += f"; biggest drop step {p['biggest_loss']['step']} ({round(p['biggest_loss']['lost'] * 100)} of every 100 who start stop there)"
        if p.get("launch"):
            head += f"; {launch_text(p['launch'])}"
        out.append(head)
        for i, st in enumerate(raw["steps"]):
            pv = st.get("p")
            left = p["survival"][i]
            where = titles.get(str(st.get("at")), st.get("at"))
            via = f" via {', '.join(titles.get(v, v) for v in st.get('via', []))}" if st.get("via") else ""
            out.append(f"  {i + 1:>2}. {where}{via} · {', '.join(st.get('verbs', []))} {st.get('do') or ''}".rstrip() + ("  [check]" if st.get("check") else ""))
            detail = []
            if st.get("see"):
                detail.append(f"sees: {st['see']}")
            if st.get("check"):
                detail.append(f"check: an observer confirms the result here; not scored, still on the path {pct(left)}")
            else:
                detail.append(f"p {pct(pv) if isinstance(pv, (int, float)) else '—'}, still on the path {pct(left)}")
            if st.get("why"):
                detail.append(f"why: {' '.join(str(st['why']).split())}")
            if raw["kind"] == "proposed" and st.get("adds"):
                detail.append(f"adds: {st['adds']}")
            tags = [f"Hidden: {st['hidden']}" if st.get("hidden") else None, st.get("told_text")]
            if any(tags):
                detail.append(" · ".join(t for t in tags if t))
            if st.get("uptake"):
                u = st["uptake"]
                detail.append(f"uptake: {pct(u['aware'])} aware × {pct(u['chooses'])} choose it ({u['source']})")
            if st.get("outcome"):
                detail.append(f"outcome: {st['outcome']}")
            for c in st.get("cites") or []:
                found = f"line {c['line']}" if c.get("found") else "not found" if c.get("found") is False else "unchecked"
                detail.append(f"cite: {c['cite']} ({found})")
            for msg in probs.get((raw["id"], i + 1), []):
                detail.append(f"! {msg}")
            out.extend(f"        {d}" for d in detail)
        out.append("")
    if a["needs"]:
        out.append("NEEDS BUILT (proposed path steps that are not 'Exists today'), by surface")
        by_at: Dict[str, List[Dict[str, Any]]] = {}
        for n in a["needs"]:
            by_at.setdefault(n["at"], []).append(n)
        for at, ns in by_at.items():
            steps = ", ".join(str(n["step"]) for n in ns)
            out.append(f"  {titles.get(at, at)}{' (new surface)' if ns[0]['new_surface'] else ''}, step{'s' if len(ns) > 1 else ''} {steps}:")
            for n in ns:
                out.append(f"    {n['adds'] or 'the surface itself'}")
        out.append("")
    if scen.get("wrong_turns"):
        out.append("WRONG TURNS")
        for w in scen["wrong_turns"]:
            out.append(f"  at {titles.get(str(w.get('at')), w.get('at'))}: {w.get('turn')}" + (f" (costs {w['cost']})" if w.get("cost") else ""))
        out.append("")
    if scen.get("gaps"):
        out.append(f"GAPS: {'; '.join(scen['gaps'])}")
    return "\n".join(out).rstrip()


def render_surface(m: Dict[str, Any], sid: str) -> str:
    s = next((x for x in m["surfaces"] if x["id"] == sid), None)
    if s is None:
        return f"No surface {sid!r}."
    titles = {x["id"]: x["title"] for x in m["surfaces"]}
    groups = {g["id"]: g["label"] for g in m["groups"]}
    out = [f"{sid} · {s['title']} ({groups.get(s['group'], s['group'] or 'no group')}, {s['status']}{', global' if s['global'] else ''})"]
    if s.get("summary"):
        out.append(str(s["summary"]))
    if s["controls"]:
        out.append(f"Controls: {'; '.join(s['controls'])}")
    if s.get("part_of"):
        out.append(f"Part of: {titles.get(s['part_of'], s['part_of'])} ({s['part_of']})")
    parts = [x for x in m["surfaces"] if x.get("part_of") == sid]
    if parts:
        out.append("Parts: " + ", ".join(f"{x['title']} ({x['id']})" for x in parts))
    if s.get("note"):
        out.append(f"Note: {' '.join(str(s['note']).split())}")
    states = {f["path"]: f["state"] for f in m["freshness"]["files"]}
    for f in s["files"]:
        out.append(f"File: {f} ({states.get(f, 'unknown')})")
    for c in s["capabilities"]:
        out.append(f"Capability: {c}")
    out.append("Moves in:")
    out.extend(f"  ← {titles.get(t['from'], t['from'])}: {t.get('label') or ''}{' (proposed)' if t['status'] == 'proposed' else ''}" for t in m["transitions"] if t["to"] == sid)
    out.append("Moves out:")
    out.extend(f"  → {titles.get(t['to'], t['to'])}: {t.get('label') or ''}{' (proposed)' if t['status'] == 'proposed' else ''}" for t in m["transitions"] if t["from"] == sid)
    stood = m["analysis"]["stood_on"].get(sid, [])
    if stood:
        out.append("Steps that stand here: " + ", ".join(f"{x['scenario']}/{x['path']} step {x['step']}" for x in stood))
    return "\n".join(out)


def render_json(m: Dict[str, Any], scenario: Optional[str], surface: Optional[str]) -> str:
    keep = {k: m[k] for k in ("file", "map", "title", "subtitle", "modalities", "groups", "freshness", "problems", "analysis")}
    # Each proposal's row (lift, cost, measured footprint) and the build order, as text show prints them.
    keep["proposal"] = m.get("proposal")
    keep["viewport"] = m.get("viewport")
    keep["proposals"] = m.get("proposals") or []
    keep["build_order"] = m.get("build_order") or []
    if scenario:
        keep["scenario"] = next((s for s in m["scenarios"] if s["id"] == scenario), None)
    elif surface:
        keep["surface"] = next((s for s in m["surfaces"] if s["id"] == surface), None)
        keep["transitions"] = [t for t in m["transitions"] if surface in (t["from"], t["to"])]
    else:
        keep["surfaces"] = [{k: s[k] for k in ("id", "title", "group", "status", "global", "controls", "files", "capabilities", "part_of")} for s in m["surfaces"]]
        keep["transitions"] = m["transitions"]
    return json.dumps(keep, indent=2, default=str)


def route(m: Dict[str, Any], start: str, end: str, proposed: bool = False) -> Optional[List[Dict[str, Any]]]:
    """
    The fewest moves from ``start`` to ``end`` over the map's transitions (today's only unless ``proposed``). A global
    surface is reachable from anywhere, so a route may step onto one at any point, and a page's parts are reachable
    from the page and from each other. None when there is no route.
    """
    by_id = {s["id"]: s for s in m["surfaces"]}
    live = {sid for sid, s in by_id.items() if proposed or s.get("status") != "proposed"}
    page = {sid: _page(sid, by_id) or sid for sid in by_id}
    edges: Dict[str, List[Dict[str, Any]]] = {}
    for t in m["transitions"]:
        if proposed or t.get("status") != "proposed":
            edges.setdefault(t["from"], []).append(t)
    globals_ = [s["id"] for s in m["surfaces"] if s.get("global") and (proposed or s.get("status") != "proposed")]
    prev: Dict[str, Optional[Dict[str, Any]]] = {start: None}
    queue = [start]
    while queue:
        here = queue.pop(0)
        if here == end:
            break
        nxt = list(edges.get(here, [])) + [{"from": here, "to": g, "label": "(on every screen)", "status": "global"} for g in globals_]
        nxt += [{"from": here, "to": sid, "label": "(on the page)", "status": "page"} for sid in live if sid != here and page[sid] == page.get(here)]
        for t in nxt:
            if t["to"] in by_id and t["to"] not in prev:
                prev[t["to"]] = t
                queue.append(t["to"])
    if end not in prev:
        return None
    hops = []
    at = end
    while prev[at] is not None:
        hops.append(prev[at])
        at = prev[at]["from"]
    return list(reversed(hops))


def render_route(m: Dict[str, Any], start: str, end: str, proposed: bool = False) -> str:
    titles = {s["id"]: s["title"] for s in m["surfaces"]}
    for sid in (start, end):
        if sid not in titles:
            raise KeyError(f"no surface {sid!r} in {m['file']}")
    hops = route(m, start, end, proposed)
    kind = "today's and proposed moves" if proposed else "today's moves"
    if hops is None:
        return f"No route from {titles[start]} to {titles[end]} over {kind}." + ("" if proposed else " Try --proposed.")
    out = [f"{titles[start]} → {titles[end]}: {len(hops)} move{'' if len(hops) == 1 else 's'} over {kind}"]
    for i, t in enumerate(hops, 1):
        out.append(f"  {i}. {titles[t['from']]} → {titles[t['to']]}: {t.get('label') or '(no label)'}" + ("  [proposed]" if t.get("status") == "proposed" else ""))
    return "\n".join(out)


def render_route_yaml(m: Dict[str, Any], start: str, end: str, proposed: bool = False) -> str:
    """
    The route as a path to paste under a scenario's ``paths:``: one step per surface it stands on, each move's label
    as the step's ``do``, quoted so no value breaks the YAML. ``see`` and ``why`` are left blank and ``p`` out: scoring
    is the author's step, so the pasted path is unscored until they add each ``p`` from the guide's Odds table.
    """
    titles = {s["id"]: s["title"] for s in m["surfaces"]}
    for sid in (start, end):
        if sid not in titles:
            raise KeyError(f"no surface {sid!r} in {m['file']}")
    hops = route(m, start, end, proposed)
    if hops is None:
        raise KeyError(f"no route from {start!r} to {end!r}" + ("" if proposed else "; try --proposed"))
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731  a JSON string is a valid YAML double-quoted scalar
    kind = "proposed" if proposed and any(t.get("status") == "proposed" for t in hops) else "click"
    verbs = ", ".join(m["verbs"]) or "(the map declares none)"
    out = [
        f"# {titles[start]} → {titles[end]}: {len(hops)} moves. Paste under a scenario's paths:, then fill in see and why.",
        f"# verbs: {verbs}",
        "# Unscored until you add each step's p: take it from the Odds table in docs/journeys/README.md (#odds).",
        f"- name: {q('Proposed path' if kind == 'proposed' else 'Click through today')}",
        f"  kind: {kind}",
        "  steps:",
        f"    - at: {start}",
        "      verbs: [Read]",
        f"      do: {q('the ' + titles[start])}",
        '      see: ""',
        '      why: ""',
    ]
    via: List[str] = []
    for t in hops:
        # A move onto a screen that is on every screen (an ask box, a view switch) is passed through, not stood on.
        if t.get("status") == "global" and t["to"] != end:
            via.append(t["to"])
            continue
        if via:
            out += [f"    - at: {t['to']}", f"      via: [{', '.join(via)}]"]
            via = []
        else:
            out += [f"    - at: {t['to']}"]
        out += [
            "      verbs: [Click]",
            f"      do: {q((t.get('status') != 'page' and t.get('label')) or 'move to ' + titles[t['to']])}",
            '      see: ""',
            '      why: ""',
        ]
        if t.get("status") == "proposed":
            out.insert(len(out) - 3, f"      adds: {q('TODO: what this proposed move adds')}")
    return "\n".join(out)
