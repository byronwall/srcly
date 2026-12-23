import { For, Show, createMemo, createSignal } from "solid-js";
import { Maximize2 } from "lucide-solid";
import { createPanZoom } from "./panZoom";
import { STATE_H, STATE_W, actionText, stateEdges, stateLayout, statePath, type JourneyMap, type ViewState } from "./model";

// The state map (`jmode=states`): each state of a dense app as a small drawing of its window, pane by pane, and an
// arrow for each action that leads from one to another. A pane the state changed is tinted, a pane says whether it
// marks the pick, and a state carries the count of findings on it. A row is one view in the main pane.
// Everything drawn is the server's reading (services/journeys_viewport.py). A click selects a state (`jstate`).

const MARK_TEXT = { pick: "marks the pick", other: "shows another pick", nothing: "does not mark the pick", unsaid: "the map does not say what it marks" } as const;

/** One state's window: panes at their places, an overlay floating over them. */
export function StateWindow(props: { map: JourneyMap; state: ViewState }) {
  const at = (...places: string[]) => props.map.viewport!.panes.filter((p) => places.includes(p.at) && props.state.shows[p.id]);
  const title = (pane: string) => props.map.surfaces.find((s) => s.id === props.state.shows[pane])?.title ?? props.state.shows[pane];
  const Pane = (p: { id: string }) => {
    const mark = () => props.state.marks[p.id];
    return (
      <div class="jr-pane" classList={{ "jr-pane-changed": props.state.changed.includes(p.id) }} title={[title(p.id), mark() ? MARK_TEXT[mark()] : null].filter(Boolean).join(": ")} data-journey-pane={p.id} data-mark={mark()}>
        <span class="jr-pane-title">{title(p.id)}</span>
        <Show when={mark()}>
          <span class={`jr-pane-mark jr-pane-mark-${mark()}`} aria-hidden="true" />
        </Show>
      </div>
    );
  };
  const strip = (cls: string, ...places: string[]) => (
    <Show when={at(...places).length}>
      <div class={cls}>
        <For each={at(...places)}>{(p) => <Pane id={p.id} />}</For>
      </div>
    </Show>
  );
  return (
    <div class="jr-window">
      {strip("jr-window-strip", "top")}
      <div class="jr-window-row">
        {strip("jr-window-side", "left")}
        {/* A window of charts side by side: a grid, so each keeps a whole line for its name and its mark. */}
        {strip(`jr-window-main${at("main").length > 2 ? " jr-window-grid" : ""}`, "main")}
        {strip("jr-window-side", "right")}
      </div>
      {strip("jr-window-strip", "bottom")}
      {strip("jr-window-over", "over")}
    </div>
  );
}

export default function JourneyStates(props: { map: JourneyMap; state: string | null; finding: string | null; onState: (id: string | null) => void }) {
  const v = () => props.map.viewport!;
  const edges = createMemo(() => stateEdges(v()));
  const laid = createMemo(() => stateLayout(v()));
  const [hover, setHover] = createSignal<string | null>(null);
  let stage!: HTMLDivElement;
  const { cam, dragging, fit, handlers } = createPanZoom({
    stage: () => stage,
    bounds: () => laid().bounds,
    onClick: (el) => props.onState(el.closest("[data-journey-state]")?.getAttribute("data-journey-state") ?? null),
  });
  const finding = createMemo(() => v().findings.find((f) => f.id === props.finding) ?? null);
  const counts = createMemo(() => {
    const out = new Map<string, number>();
    for (const f of v().findings) if (!f.meant) for (const s of f.states) out.set(s, (out.get(s) ?? 0) + 1);
    return out;
  });
  // The arrows that say something now: a finding's own, else those of the state under the pointer or selected.
  const focus = () => hover() ?? v().states.find((s) => s.id === props.state)?.id;
  const lit = (e: ReturnType<typeof edges>[number]) =>
    finding() && !hover() ? e.actions.some((a) => finding()!.actions.includes(a.id)) && finding()!.states.includes(e.from) : focus() ? e.from === focus() || e.to === focus() : false;
  const quiet = () => !!finding() || !!focus();
  const on_ = (id: string) => {
    if (!quiet()) return true;
    if (finding() && !hover()) return finding()!.states.includes(id) || edges().some((e) => e.to === id && lit(e));
    return id === focus() || edges().some((e) => lit(e) && (e.from === id || e.to === id));
  };
  // At rest only the arrows that open a state from the one it is listed under; the rest show for a state or a finding.
  const shown = (e: ReturnType<typeof edges>[number]) => lit(e) || (!quiet() && v().states.find((s) => s.id === e.to)?.from === e.from);
  // A lit arrow is named on the state at its far end, above the box, so labels never lie on each other or on a pane.
  const labels = createMemo(() => {
    const stacked = new Map<string, number>();
    const seen = new Set<string>();
    return edges().filter(lit).flatMap((e) => {
      const at = e.from !== focus() && !(finding() && !hover()) ? e.from : e.to;
      const acts = finding() && !hover() ? e.actions.filter((a) => finding()!.actions.includes(a.id)) : e.actions;
      const texts = [...new Set(acts.map(actionText))];
      const text = texts[0] + (texts.length > 1 ? ` +${texts.length - 1}` : "");
      const label = at === e.to ? `→ ${text}` : `${text} →`;
      if (seen.has(`${at} ${label}`)) return [];
      seen.add(`${at} ${label}`);
      const n = stacked.get(at) ?? 0;
      stacked.set(at, n + 1);
      const b = laid().at[at];
      return { id: e.id, text: label, title: texts.join(", "), x: b.x, y: b.y - 21 - n * 17 };
    });
  });

  return (
    <div ref={stage} class="jr-stage" classList={{ "jr-dragging": dragging() }} {...handlers} data-journey-states="ready">
      <svg class="jr-svg jr-kind-click" width="100%" height="100%">
        <defs>
          <marker id="jr-state-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="context-stroke" />
          </marker>
        </defs>
        <g transform={`translate(${cam().x},${cam().y}) scale(${cam().k})`}>
          <For each={edges()}>
            {(e) => (
              <Show when={shown(e)}>
                <g class="jr-edge" classList={{ "jr-lit": lit(e) }} data-journey-state-edge={e.id}>
                  <path class="jr-edge-line" d={statePath(laid(), e.from, e.to)} marker-end="url(#jr-state-arrow)" />
                </g>
              </Show>
            )}
          </For>
              <For each={v().states}>
                {(s) => {
                  const b = () => laid().at[s.id];
                  return (
                    <g
                      class="jr-node jr-state-node"
                      classList={{ "jr-selected": props.state === s.id, "jr-off": !on_(s.id), "jr-state-found": !!finding()?.states.includes(s.id) }}
                      onPointerEnter={() => !dragging() && setHover(s.id)}
                      onPointerLeave={() => setHover(null)}
                      data-journey-state={s.id}
                    >
                      <rect x={b().x} y={b().y} width={STATE_W} height={STATE_H} rx="6" />
                      <foreignObject x={b().x} y={b().y} width={STATE_W} height={STATE_H}>
                        <div class="jr-state-body">
                          <div class="jr-state-head">
                            <span class="jr-node-title" title={s.title}>{s.title}</span>
                            <Show when={counts().get(s.id)}>
                              <span class="jr-state-count tabular-nums" title={`${counts().get(s.id)} finding${counts().get(s.id) === 1 ? "" : "s"} here`} data-journey-state-count={counts().get(s.id)}>
                                {counts().get(s.id)}
                              </span>
                            </Show>
                          </div>
                          <StateWindow map={props.map} state={s} />
                        </div>
                      </foreignObject>
                    </g>
                  );
                }}
              </For>
              <For each={labels()}>
                {(l) => (
                  <foreignObject x={l.x} y={l.y} width={STATE_W} height="18" class="jr-state-label">
                    <div title={l.title} data-journey-state-label={l.id}>{l.text}</div>
                  </foreignObject>
                )}
              </For>
        </g>
      </svg>
      <div class="jr-tools" onPointerDown={(e) => e.stopPropagation()} onPointerUp={(e) => e.stopPropagation()}>
        <button type="button" class="jr-tool" title="Fit every state" onClick={() => fit()} data-journey-fit>
          <Maximize2 size={13} /> Fit
        </button>
      </div>
      <div class="jr-graph-legend" onPointerDown={(e) => e.stopPropagation()} onPointerUp={(e) => e.stopPropagation()}>
        <span><span class="jr-pane-key" /> changed pane</span>
        <span><span class="jr-pane-mark jr-pane-mark-pick" /> marks the pick</span>
        <span><span class="jr-pane-mark jr-pane-mark-nothing" /> does not</span>
        <span><span class="jr-pane-mark jr-pane-mark-other" /> shows another</span>
        <span><span class="jr-state-count">2</span> findings here</span>
        <span>point at a state for all its actions</span>
      </div>
    </div>
  );
}
