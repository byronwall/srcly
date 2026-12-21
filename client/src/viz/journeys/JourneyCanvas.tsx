import { For, Show, createEffect, createMemo, createSignal, on, onCleanup, onMount, type JSX } from "solid-js";
import { Maximize2 } from "lucide-solid";
import { boxControls, graphInput, graphSignature, pageFrame, usageIndex, type JourneyMap, type JourneyPath, type LitPath, type Scenario } from "./model";

// The surface graph: groups as frames, surfaces as boxes, transitions as labeled lines, laid out by
// draftably's graph layout (`@draftably/runtime/graph`, loaded only when this view opens) and drawn here,
// so a lit path, step badges, freshness marks and selection are ours. Proposed surfaces and moves are dashed.
// A page with parts (`part_of`) is a frame inside its group: the page's own box heads it, its parts follow in order,
// and a click on the frame selects the page.
// Every click selects something and lands in the URL: a box (`jsurf`), a move (`jedge`) or a group (`jgroup`);
// a click on empty canvas clears it. Hovering a move lights its two ends and names it in full.

type Box = { x: number; y: number; width: number; height: number };

/** A straight segment between two boxes, from border to border along the line joining their centres. */
function hopLine(a: Box, b: Box) {
  const ca = { x: a.x + a.width / 2, y: a.y + a.height / 2 };
  const cb = { x: b.x + b.width / 2, y: b.y + b.height / 2 };
  const clip = (c: { x: number; y: number }, box: Box, dx: number, dy: number) => {
    const t = Math.min(dx ? box.width / 2 / Math.abs(dx) : Infinity, dy ? box.height / 2 / Math.abs(dy) : Infinity);
    return { x: c.x + dx * t, y: c.y + dy * t };
  };
  const dx = cb.x - ca.x;
  const dy = cb.y - ca.y;
  const s = clip(ca, a, dx, dy);
  const e = clip(cb, b, -dx, -dy);
  return { x1: s.x, y1: s.y, x2: e.x, y2: e.y, mx: (s.x + e.x) / 2, my: (s.y + e.y) / 2 };
}
type Placed = {
  nodes: Record<string, Box>;
  groups: Record<string, Box>;
  edges: Record<string, { path: string; points: { x: number; y: number }[]; label: Box | null }>;
  bounds: Box;
};

// Room around what a fit frames, in screen pixels: the legend and the Fit button sit in the corners.
const PAD = 56;

export type CanvasSelection = { kind: "surface" | "edge" | "group"; id: string } | null;

export default function JourneyCanvas(props: {
  map: JourneyMap;
  lit: LitPath;
  pathKind: string | null;
  scenario: Scenario | null;
  scenarioNo: number | null;
  path: JourneyPath | null;
  selected: string | null;
  selectedEdge: string | null;
  selectedGroup: string | null;
  /** The surface the focused (or hovered, in the rail) step stands on, and the move into it. */
  focus?: string | null;
  focusEdge?: string | null;
  /** A rail step is hovered: its screen and move are lit over the focused step. */
  hovering?: boolean;
  stale: Set<string>;
  onSelect: (sel: CanvasSelection) => void;
  /** The open scenario's bar (back, previous and next scenario, the path and its step stepper), over the top left. */
  overlay?: JSX.Element;
}) {
  const [placed, setPlaced] = createSignal<Placed | null>(null);
  const [failed, setFailed] = createSignal<string | null>(null);
  const [hover, setHover] = createSignal<string | null>(null);
  const [hoverEdge, setHoverEdge] = createSignal<{ id: string; x: number; y: number } | null>(null);
  const [cam, setCam] = createSignal({ x: 0, y: 0, k: 1 });
  let stage!: HTMLDivElement;

  let laidOut: string | null = null;
  // Lay out once per graph shape: a scenario, a selection or a reload that changes only prose keeps every
  // position and the camera. A proposal that adds screens is a new shape, so it lays out again and keeps the camera.
  createEffect(
    on(
      () => graphSignature(props.map),
      async (sig) => {
        // Another map starts clean and fits; the same map reloaded keeps its camera.
        if (laidOut !== props.map.file) setPlaced(null);
        laidOut = props.map.file;
        const first = !placed();
        setFailed(null);
        try {
          const { layout } = await import("@draftably/runtime/graph");
          const result = await layout(graphInput(props.map));
          if (sig !== graphSignature(props.map)) return;
          setPlaced(result as unknown as Placed);
          if (first) fit();
        } catch (e) {
          setFailed(e instanceof Error ? e.message : String(e));
        }
      },
    ),
  );

  // Fit the lit path when there is one (its surfaces fill the stage), else the whole graph, with room to see around it.
  const litBounds = (p: Placed): Box | null => {
    const ids = [...props.lit.badges.keys(), ...props.lit.passes];
    const boxes = ids.map((id) => p.nodes[id]).filter(Boolean);
    if (!boxes.length) return null;
    const x = Math.min(...boxes.map((b) => b.x));
    const y = Math.min(...boxes.map((b) => b.y));
    // Step badges stick out above the top-left corner, and edge labels between boxes: frame those too.
    return { x: x - 24, y: y - 30, width: Math.max(...boxes.map((b) => b.x + b.width)) - x + 48, height: Math.max(...boxes.map((b) => b.y + b.height)) - y + 54 };
  };
  const fit = () => {
    const p = placed();
    if (!p || !stage) return;
    const b = litBounds(p) ?? p.bounds;
    const w = stage.clientWidth;
    const h = stage.clientHeight;
    // The legend takes the bottom strip; keep the frame clear of it.
    const k = Math.min(1.15, (w - PAD * 2) / b.width, (h - PAD * 2 - 24) / b.height);
    setCam({ k, x: (w - b.width * k) / 2 - b.x * k, y: (h - 24 - b.height * k) / 2 - b.y * k });
  };
  createEffect(on(() => props.lit, () => fit(), { defer: true }));

  onMount(() => {
    const ro = new ResizeObserver(() => fit());
    ro.observe(stage);
    onCleanup(() => ro.disconnect());
  });

  // Wheel zooms around the pointer; drag pans. A click without a drag selects what is under it.
  const onWheel = (e: WheelEvent) => {
    e.preventDefault();
    const r = stage.getBoundingClientRect();
    const px = e.clientX - r.left;
    const py = e.clientY - r.top;
    const c = cam();
    const k = Math.max(0.2, Math.min(3, c.k * Math.exp(-e.deltaY * 0.0015)));
    setCam({ k, x: px - ((px - c.x) * k) / c.k, y: py - ((py - c.y) * k) / c.k });
  };
  let drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | null = null;
  const [dragging, setDragging] = createSignal(false);
  const onDown = (e: PointerEvent) => {
    if (e.button !== 0) return;
    drag = { x: e.clientX, y: e.clientY, cx: cam().x, cy: cam().y, moved: false };
  };
  const onMove = (e: PointerEvent) => {
    if (!drag) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!drag.moved) {
      drag.moved = true;
      setDragging(true);
      setHoverEdge(null);
      stage.setPointerCapture(e.pointerId);
    }
    setCam({ ...cam(), x: drag.cx + dx, y: drag.cy + dy });
  };
  const onUp = (e: PointerEvent) => {
    const was = drag;
    drag = null;
    setDragging(false);
    if (was?.moved) return;
    const el = e.target as Element;
    const surface = el.closest("[data-surface]")?.getAttribute("data-surface");
    const edge = el.closest("[data-edge]")?.getAttribute("data-edge");
    const group = el.closest("[data-group]")?.getAttribute("data-group");
    if (surface) props.onSelect({ kind: "surface", id: surface });
    else if (edge) props.onSelect({ kind: "edge", id: edge });
    else if (group) props.onSelect({ kind: "group", id: group });
    else props.onSelect(null);
  };

  const groupLabel = (gid: string) => props.map.groups.find((g) => `g:${g.id}` === gid)?.label ?? gid;
  // Groups first, then page frames outermost first, so a frame is drawn over the group that holds it.
  const frames = (p: Placed) => {
    const depth = (id: string) => (props.map.surfaces.find((s) => pageFrame(s.id) === id)?.part_of ? 1 : 0);
    const all = Object.entries(p.groups);
    return {
      groups: all.filter(([id]) => id.startsWith("g:")),
      pages: all.filter(([id]) => id.startsWith("page:")).sort((a, b) => depth(a[0]) - depth(b[0])),
    };
  };
  const partsOf = createMemo(() => {
    const out = new Map<string, string[]>();
    for (const s of props.map.surfaces) if (s.part_of) out.set(s.part_of, [...(out.get(s.part_of) ?? []), s.id]);
    return out;
  });
  const surfaces = createMemo(() => new Map(props.map.surfaces.map((s) => [s.id, s])));
  const transitions = createMemo(() => new Map(props.map.transitions.map((t) => [t.id, t])));
  const usage = createMemo(() => usageIndex(props.map));
  const lighting = () => props.lit.badges.size > 0;
  const edgeSel = () => (props.selectedEdge ? transitions().get(props.selectedEdge) ?? null : null);
  const groupSel = () => props.selectedGroup;
  const hoverT = () => (hoverEdge() ? transitions().get(hoverEdge()!.id) ?? null : null);
  // What holds the focus, strongest first: a lit path; a hovered move or box; a selected move or group.
  // With a path lit, the path keeps the focus and hover only marks what it touches: moving the pointer across
  // the canvas must not lose the scenario.
  const edgeOn = (t: { id: string; from: string; to: string }) => {
    if (lighting()) return props.lit.edges.has(t.id);
    const he = hoverT();
    if (he) return he.id === t.id;
    const h = hover();
    if (h) return t.from === h || t.to === h;
    const es = edgeSel();
    if (es) return es.id === t.id;
    const g = groupSel();
    if (g) return [t.from, t.to].some((id) => surfaces().get(id)?.group === g);
    return true;
  };
  const nodeOn = (id: string) => {
    if (lighting()) return props.lit.badges.has(id) || props.lit.passes.has(id) || props.selected === id || [hoverT()?.from, hoverT()?.to].includes(id);
    const he = hoverT();
    if (he) return id === he.from || id === he.to;
    const h = hover();
    if (h) return id === h || props.map.transitions.some((t) => (t.from === h && t.to === id) || (t.to === h && t.from === id));
    const es = edgeSel();
    if (es) return id === es.from || id === es.to;
    const g = groupSel();
    if (g) return surfaces().get(id)?.group === g;
    return true;
  };
  // A move from a surface on every screen is not laid out (graphInput): draw it as a straight hop, and only while a
  // path walks it, it is picked, or one of its ends is hovered or selected.
  const hop = (p: Placed, t: { from: string; to: string; label?: string | null }) => {
    const seg = hopLine(p.nodes[t.from], p.nodes[t.to]);
    const w = (t.label?.length ?? 0) * 6.2 + 12;
    return { path: `M${seg.x1},${seg.y1} L${seg.x2},${seg.y2}`, label: t.label ? { x: seg.mx - w / 2, y: seg.my - 9, width: w, height: 18 } : null };
  };
  const hopOn = (t: { id: string; from: string; to: string }) =>
    props.lit.edges.has(t.id) ||
    props.selectedEdge === t.id ||
    hoverEdge()?.id === t.id ||
    props.focusEdge === t.id ||
    [hover(), props.selected].some((id) => !!id && (id === t.from || id === t.to));
  const kindClass = () => `jr-kind-${props.pathKind ?? "click"}`;
  const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const scenNo = createMemo(() => new Map(props.map.scenarios.map((s, i) => [s.id, i + 1])));

  return (
    <div
      ref={stage}
      class="jr-stage"
      classList={{ "jr-dragging": dragging() }}
      onWheel={onWheel}
      onPointerDown={onDown}
      onPointerMove={onMove}
      onPointerUp={onUp}
      data-journey-canvas={placed() ? "ready" : failed() ? "error" : "loading"}
    >
      <Show when={failed()}>
        <p class="jr-empty">The graph could not be laid out: {failed()}</p>
      </Show>
      <Show when={placed()}>
        {(p) => (
          <svg class={`jr-svg ${kindClass()}`} width="100%" height="100%">
            <defs>
              {/* Sized in the graph's own units, so a thicker lit line does not grow a bigger head. */}
              <marker id="jr-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" orient="auto-start-reverse">
                <path d="M0,0 L10,5 L0,10 z" fill="context-stroke" />
              </marker>
            </defs>
            <g transform={`translate(${cam().x},${cam().y}) scale(${cam().k})`}>
              <For each={frames(p()).groups}>
                {([gid, b]) => {
                  const id = gid.replace(/^g:/, "");
                  return (
                    <g class="jr-group" classList={{ "jr-group-on": groupSel() === id, "jr-off": !!groupSel() && groupSel() !== id && !lighting() }} data-group={id}>
                      <rect x={b.x} y={b.y} width={b.width} height={b.height} rx="8" />
                      {/* The label is the group's handle: a wider hit than the text, so a click finds it. */}
                      <rect class="jr-group-hit" x={b.x + 4} y={b.y + 4} width={Math.min(b.width - 8, groupLabel(gid).length * 7.2 + 20)} height="22" rx="4" />
                      <text x={b.x + 12} y={b.y + 19}>
                        {groupLabel(gid)}
                      </text>
                    </g>
                  );
                }}
              </For>
              <For each={frames(p()).pages}>
                {([fid, b]) => {
                  const id = fid.slice("page:".length);
                  const parts = () => partsOf().get(id) ?? [];
                  const s = () => surfaces().get(id);
                  return (
                    <g
                      class="jr-page"
                      classList={{
                        "jr-proposed": s()?.status === "proposed",
                        "jr-selected": props.selected === id,
                        "jr-off": !nodeOn(id) && !parts().some(nodeOn),
                      }}
                      data-surface={id}
                      data-journey-page-frame={id}
                    >
                      <rect x={b.x} y={b.y} width={b.width} height={b.height} rx="8" />
                      <text x={b.x + 12} y={b.y + 19}>
                        Page · {parts().length} {parts().length === 1 ? "part" : "parts"}
                      </text>
                    </g>
                  );
                }}
              </For>
              <For each={props.map.transitions.filter((t) => p().edges[t.id] || (t.from !== t.to && p().nodes[t.from] && p().nodes[t.to]))}>
                {(t) => {
                  const routed = () => !!p().edges[t.id];
                  const e = () => p().edges[t.id] ?? hop(p(), t);
                  return (
                    <g
                      class="jr-edge"
                      classList={{
                        "jr-off": !edgeOn(t),
                        "jr-hidden": (lighting() && !props.lit.edges.has(t.id)) || (!routed() && !hopOn(t)),
                        "jr-lit": props.lit.edges.has(t.id),
                        "jr-proposed": t.status === "proposed",
                        "jr-edge-on": props.selectedEdge === t.id || hoverEdge()?.id === t.id,
                        "jr-edge-focus": !!props.focusEdge && props.focusEdge === t.id,
                      }}
                      data-edge={t.id}
                      onPointerEnter={(ev) => !dragging() && setHoverEdge({ id: t.id, x: ev.clientX, y: ev.clientY })}
                      onPointerMove={(ev) => !dragging() && setHoverEdge({ id: t.id, x: ev.clientX, y: ev.clientY })}
                      onPointerLeave={() => setHoverEdge(null)}
                    >
                      {/* A wide invisible stroke: the line is the target, not its one-pixel ink. */}
                      <path class="jr-edge-hit" d={e().path} />
                      <path class="jr-edge-line" d={e().path} marker-end="url(#jr-arrow)" />
                      <Show when={e().label && t.label}>
                        <rect class="jr-edge-label-bg" x={e().label!.x} y={e().label!.y} width={e().label!.width} height={e().label!.height} rx="3" />
                        <text x={e().label!.x + e().label!.width / 2} y={e().label!.y + e().label!.height / 2}>
                          {t.label}
                        </text>
                      </Show>
                    </g>
                  );
                }}
              </For>
              {/* Moves with no transition: a hop into a surface on every screen (fine), or a move the map is missing
                  (a gap to fix). Either way a straight dashed line, so the path never seems to jump between boxes. */}
              <For
                each={[
                  ...props.lit.jumps.map((j) => ({ ...j, missing: false, label: j.how === "everywhere" ? "on every screen" : "on screen" })),
                  ...props.lit.unmapped.map((j) => ({ ...j, missing: true, label: "no move in the map" })),
                ].filter((j) => p().nodes[j.from] && p().nodes[j.to])}
              >
                {(j) => {
                  const seg = () => hopLine(p().nodes[j.from], p().nodes[j.to]);
                  const label = j.label;
                  const w = label.length * 6.2 + 12;
                  return (
                    <g class="jr-edge jr-lit jr-jump" classList={{ "jr-jump-missing": j.missing }} data-journey-jump={`${j.from}>${j.to}`}>
                      <path class="jr-edge-line" d={`M${seg().x1},${seg().y1} L${seg().x2},${seg().y2}`} marker-end="url(#jr-arrow)" />
                      <rect class="jr-edge-label-bg" x={seg().mx - w / 2} y={seg().my - 9} width={w} height="18" rx="3" />
                      <text x={seg().mx} y={seg().my}>
                        {label}
                      </text>
                    </g>
                  );
                }}
              </For>
              <For each={Object.entries(p().nodes).filter(([id]) => surfaces().has(id))}>
                {([id, b]) => {
                  const s = () => surfaces().get(id)!;
                  const badges = () => props.lit.badges.get(id);
                  return (
                    <g
                      class="jr-node"
                      classList={{
                        "jr-off": !nodeOn(id),
                        "jr-proposed": s().status === "proposed",
                        "jr-selected": props.selected === id,
                        "jr-focused": props.focus === id,
                        "jr-hover-step": !!props.hovering && props.focus === id,
                        "jr-on-path": !!badges(),
                        "jr-passed": !badges() && props.lit.passes.has(id),
                      }}
                      data-surface={id}
                      onPointerEnter={() => setHover(id)}
                      onPointerLeave={() => setHover(null)}
                    >
                      <rect x={b.x} y={b.y} width={b.width} height={b.height} rx="6" />
                      <foreignObject x={b.x} y={b.y} width={b.width} height={b.height}>
                        <div class="jr-node-body">
                          <span class="jr-node-title">{s().title}</span>
                          <span class="jr-node-sub">
                            {s().status === "proposed" ? `Proposed${s().effort ? ` · ${s().effort!.size}` : ""}` : (s().summary ?? (s().controls.length ? `${s().controls.length} controls` : s().files.length ? `${s().files.length} files` : ""))}
                          </span>
                          {/* A proposed screen names what it adds: its controls, the first three, then how many more. */}
                          <Show
                            when={boxControls(s()).shown.length}
                            fallback={
                              <Show when={s().status === "proposed" && s().summary}>
                                <span class="jr-node-sub">{s().summary}</span>
                              </Show>
                            }
                          >
                            <ul class="jr-node-controls" data-journey-node-controls={s().controls.length}>
                              <For each={boxControls(s()).shown}>{(c) => <li>{c}</li>}</For>
                              <Show when={boxControls(s()).more}>
                                <li class="jr-node-more">+{boxControls(s()).more} more</li>
                              </Show>
                            </ul>
                          </Show>
                        </div>
                      </foreignObject>
                      <Show when={props.stale.has(id)}>
                        <path class="jr-stale" d={`M${b.x + b.width - 14},${b.y} h8 a6,6 0 0 1 6,6 v8 z`}>
                          <title>A linked file changed since this map was stamped</title>
                        </path>
                      </Show>
                      <Show when={badges()}>
                        {(nums) => {
                          const text = () => nums().join(" · ");
                          const w = () => Math.max(20, text().length * 6.6 + 12);
                          return (
                            <g class="jr-badge">
                              <rect x={b.x - 8} y={b.y - 10} width={w()} height="20" rx="10" />
                              <text x={b.x - 8 + w() / 2} y={b.y}>
                                {text()}
                              </text>
                            </g>
                          );
                        }}
                      </Show>
                    </g>
                  );
                }}
              </For>
            </g>
          </svg>
        )}
      </Show>
      {/* The open scenario: the same bar the step lanes have, with the path and its steps. Over the canvas, never in it. */}
      <Show when={props.overlay && props.scenario}>
        <div class="jr-canvas-nav" onPointerDown={(e) => e.stopPropagation()} onPointerUp={(e) => e.stopPropagation()} data-journey-canvas-scenario={props.scenario!.id}>
          {props.overlay}
        </div>
      </Show>
      {/* A hovered move, named in full: from, to, its label and how many steps walk it. Over the canvas, never in it. */}
      <Show when={hoverT() && hoverEdge()}>
        {(_) => {
          const t = () => hoverT()!;
          const uses = () => usage().edges.get(t().id) ?? [];
          const r = () => stage.getBoundingClientRect();
          const left = () => Math.min(hoverEdge()!.x - r().left + 14, r().width - 300);
          const top = () => (hoverEdge()!.y - r().top + 120 > r().height ? hoverEdge()!.y - r().top - 96 : hoverEdge()!.y - r().top + 14);
          return (
            <div class="jr-edge-card" style={{ left: `${left()}px`, top: `${top()}px` }} data-journey-edge-card={t().id}>
              <div class="jr-edge-card-ends">
                {surfaces().get(t().from)?.title ?? t().from} → {surfaces().get(t().to)?.title ?? t().to}
              </div>
              <div class="jr-edge-card-label">{t().label ?? <span class="jr-muted">no label</span>}</div>
              <div class="jr-muted jr-small tabular-nums">
                {t().status === "proposed" ? "Proposed · " : ""}
                {uses().length
                  ? `${plural(uses().length, "step")} ${uses().length === 1 ? "walks" : "walk"} it: ${[...new Set(uses().map((u) => `${scenNo().get(u.scenario) ?? ""} ${u.scenario}`))].slice(0, 4).join(", ")}${new Set(uses().map((u) => u.scenario)).size > 4 ? "…" : ""}`
                  : "No scenario step walks it"}
              </div>
            </div>
          );
        }}
      </Show>
      <div class="jr-tools" onPointerDown={(e) => e.stopPropagation()} onPointerUp={(e) => e.stopPropagation()}>
        <button type="button" class="jr-tool" title={lighting() ? "Fit the lit path" : "Fit the graph"} onClick={() => fit()} data-journey-fit>
          <Maximize2 size={13} /> Fit
        </button>
      </div>
      {/* The key: one fixed line in the corner, the same on every map and selection. */}
      <div class="jr-graph-legend" onPointerDown={(e) => e.stopPropagation()} onPointerUp={(e) => e.stopPropagation()} data-journey-graph-legend>
        <span>
          <svg width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="22" y2="4" class="jr-key-today" /></svg>today
        </span>
        <span>
          <svg width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="22" y2="4" class="jr-key-proposed" /></svg>proposed
        </span>
        <span>
          <svg width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="22" y2="4" class={`jr-key-lit ${kindClass()}`} /></svg>this path
        </span>
        <span>
          <svg width="22" height="8" aria-hidden="true"><line x1="0" y1="4" x2="22" y2="4" class={`jr-key-hop ${kindClass()}`} /></svg>hop via a screen
        </span>
        <span>
          <span class={`jr-key-badge ${kindClass()}`}>3</span>step
        </span>
        <span>
          <span class="jr-key-stale" />
          code changed
        </span>
      </div>
    </div>
  );
}
