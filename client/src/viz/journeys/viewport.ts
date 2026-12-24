import { createSignal } from "solid-js";
import type { JourneyMap, ViewAction, ViewChange, ViewFinding, ViewState, Viewport } from "./model";

// How States and Controls read a viewport block: one number a window, one color a picked value, one column a pane, one
// letter a result. Every drawing of them comes through here, so the sheet, the overview and the board agree. The
// findings are the server's; nothing here judges.

/** What is under the pointer, shared by the sheet and the rail. */
export const [hover, setHover] = createSignal<{ state?: string; pane?: string; finding?: string }>({});

const VALUE_COLORS = ["#2563eb", "#e8791a", "#0d9488", "#c026a3", "#65a30d"];

/** 0: the pick is in doubt or a mistake stays. 1: a gesture means two things. 2: nothing on screen says so. */
export const TIER: Record<string, 0 | 1 | 2> = {
  "panes-disagree": 0,
  "pick-lost": 0,
  "pick-not-marked": 0,
  "no-way-back": 0,
  "two-results": 1,
  "panes-differ": 1,
  "one-pane-only": 1,
  "unclear-result": 1,
  "pick-ignored": 1,
  unhinted: 2,
};
export const tier = (rule: string) => TIER[rule] ?? 2;

/** How one pane stands in one state: `on` says a value, `none` leaves the pick unmarked, `rest` has no pick to mark. */
export type PaneSay = { kind: "on"; text: string; paint: string; odd: boolean } | { kind: "none" | "ask" | "rest" };

/** One thing a gesture does, with the letter it carries wherever the gesture is drawn. */
export interface Result {
  does: string;
  dead: boolean;
  letter: string;
  no: number;
  actions: ViewAction[];
}

export function readViewport(map: JourneyMap) {
  const v = map.viewport!;
  const action = new Map(v.actions.map((a) => [a.id, a]));
  const byId = new Map(v.states.map((s) => [s.id, s]));
  const titles = new Map(map.surfaces.map((s) => [s.id, s.title]));
  const name = (id: string | null) => (id ? titles.get(id) ?? id : "Any screen");

  // Each window after the one it starts from, so what opens from a window follows it.
  const states: ViewState[] = [];
  const seen = new Set<string>();
  const walk = (s: ViewState) => {
    if (seen.has(s.id)) return;
    seen.add(s.id);
    states.push(s);
    v.states.filter((x) => x.from === s.id).forEach(walk);
  };
  v.states.filter((s) => !s.from).forEach(walk);
  v.states.forEach(walk);
  const no = new Map(states.map((s, i) => [s.id, i + 1]));

  const values = [...new Set(states.map((s) => s.pick).filter((p): p is string => !!p))];
  const color = (value: string) => VALUE_COLORS[Math.max(0, values.indexOf(value)) % VALUE_COLORS.length];
  const word = (text: string, value: string) => new RegExp(`(^|\\W)${value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}($|\\W)`, "i").test(text);
  /** A value's color; a pane that says two values gets both. */
  const paint = (text: string) => {
    if (values.includes(text)) return color(text);
    const hit = values.filter((x) => word(text, x));
    if (!hit.length) return "#475569";
    if (hit.length === 1) return color(hit[0]);
    return `linear-gradient(135deg, ${hit.map((h, i) => `${color(h)} ${(i * 100) / hit.length}% ${((i + 1) * 100) / hit.length}%`).join(", ")})`;
  };
  const says = (s: ViewState, pane: string): PaneSay | null => {
    if (!s.shows[pane]) return null;
    const m = s.marks[pane];
    if (m === "pick") return { kind: "on", text: s.pick as string, paint: paint(s.pick as string), odd: false };
    if (m === "other") {
      const text = String(s.about[pane] || s.words[pane] || "something else");
      return { kind: "on", text, paint: paint(text), odd: true };
    }
    return { kind: !s.pick ? "rest" : m === "nothing" ? "none" : "ask" };
  };
  /** What the window's panes say is picked, each answer with the panes that give it. */
  const answers = (s: ViewState) => {
    const out = new Map<string, string[]>();
    for (const p of v.panes) {
      const m = says(s, p.id);
      if (m?.kind === "on") out.set(m.text, [...(out.get(m.text) ?? []), name(s.shows[p.id])]);
    }
    return [...out].map(([text, panes]) => ({ text, panes }));
  };

  const open = v.findings.filter((f) => !f.meant);
  const lands = (f: ViewFinding, s: string) => f.rule === "pick-lost" && f.actions.some((a) => action.get(a)?.to === s);
  /** Every finding that a window shows: on it, or on the way into it. */
  const touches = (f: ViewFinding, s: string) => f.states.includes(s) || f.evidence.some((e) => e.state === s) || lands(f, s);
  const found = new Map(states.map((s) => [s.id, open.filter((f) => touches(f, s.id)).sort((a, b) => tier(a.rule) - tier(b.rule))]));
  /** What is wrong with the pick in this window. */
  const trouble = (s: string) => found.get(s)!.filter((f) => (f.rule === "pick-lost" ? lands(f, s) : (f.rule === "panes-disagree" || f.rule === "pick-not-marked") && f.states.includes(s)));

  /** The move that opens a window, from the window it is drawn against when one does. */
  const wayIn = (s: ViewState) => {
    if (!s.from) return null;
    const all = v.actions.filter((a) => a.to === s.id && a.states.some((x) => x !== s.id));
    const a = all.find((x) => x.states.includes(s.from!)) ?? all[0];
    return a ? { action: a, from: a.states.includes(s.from) ? s.from : a.states.find((x) => x !== s.id)! } : null;
  };
  /** Every window on the way to this one, the first first, each with the move that leaves it. */
  const pathTo = (id: string) => {
    const out: { state: string; action: ViewAction | null }[] = [];
    const been = new Set([id]);
    for (let s = byId.get(id); s?.from; ) {
      const w = wayIn(s);
      const from = w?.from ?? s.from;
      if (been.has(from)) break;
      been.add(from);
      out.unshift({ state: from, action: w?.action ?? null });
      s = byId.get(from);
    }
    return out;
  };
  const next = (s: string) => [...new Set(v.actions.filter((a) => a.states.includes(s) && a.to && a.to !== s && no.has(a.to)).map((a) => no.get(a.to!)!))].sort((a, b) => a - b);

  // One letter a result of one object, on every gesture: "Leaves no rows" is the same letter on click and on Shift-click.
  const lettered = new Map<string, string[]>();
  for (const a of v.actions) {
    if (a.dead) continue;
    const all = lettered.get(a.object ?? "") ?? [];
    if (!all.includes(a.does)) lettered.set(a.object ?? "", [...all, a.does]);
  }
  /**
   * What a set of actions does, one result a meaning, "×" for nothing. On one object the letters are the object's own;
   * across objects a letter would mean one thing here and another on the board, so the results carry none.
   */
  const results = (actions: ViewAction[]): Result[] => {
    const objects = new Set(actions.map((a) => a.object ?? ""));
    const mixed = objects.size > 1;
    const order = mixed ? [] : lettered.get([...objects][0]) ?? [];
    const out: Result[] = [];
    for (const a of actions) {
      const does = a.dead ? "nothing" : a.does;
      const hit = out.find((r) => r.does === does);
      if (hit) hit.actions.push(a);
      else {
        const n = order.includes(does) ? order.indexOf(does) : out.filter((r) => !r.dead).length;
        out.push({ does, dead: a.dead, letter: a.dead ? "×" : mixed ? "" : String.fromCharCode(65 + (n % 26)), no: a.dead ? -1 : n, actions: [a] });
      }
    }
    // Letters in order, so a row reads A, B, C left to right in its key.
    return out.sort((x, y) => Number(x.dead) - Number(y.dead) || x.no - y.no);
  };
  const panesOf = (a: ViewAction) => (a.in ? v.panes.filter((p) => a.states.some((s) => byId.get(s)?.shows[p.id] === a.in)).map((p) => p.id) : []);
  /** The results a pane gives; the key null holds those that belong to no pane. */
  const byPane = (rs: Result[]) => {
    const out = new Map<string | null, Result[]>();
    for (const r of rs)
      for (const a of r.actions) {
        const at = panesOf(a);
        for (const p of at.length ? at : [null]) if (!out.get(p)?.includes(r)) out.set(p, [...(out.get(p) ?? []), r]);
      }
    return out;
  };
  const actionsOf = (f: ViewFinding) => f.actions.map((id) => action.get(id)!).filter(Boolean);

  // The changes with the most to lose first, in the server's order within that: the rail, j and k share it.
  const finding = new Map(v.findings.map((f) => [f.id, f]));
  const worst = (c: ViewChange) => Math.min(...c.findings.map((id) => tier(finding.get(id)!.rule)));
  const changes = v.changes.map((c, i) => ({ c, i })).sort((a, b) => worst(a.c) - worst(b.c) || b.c.findings.length - a.c.findings.length || a.i - b.i).map((x) => x.c);

  return { v, states, no, byId, action, finding, name, values, paint, says, answers, open, found, touches, trouble, wayIn, pathTo, next, results, byPane, panesOf, actionsOf, changes };
}
export type Reading = ReturnType<typeof readViewport>;

const reads = new WeakMap<Viewport, Reading>();
/** One reading a payload, however many views ask. */
export const reading = (map: JourneyMap): Reading => {
  const v = map.viewport!;
  if (!reads.has(v)) reads.set(v, readViewport(map));
  return reads.get(v)!;
};
