import { For, Show } from "solid-js";
import type { ViewState } from "./model";
import { hover, setHover, type PaneSay, type Reading, type Result } from "./viewport";

// The small marks that the sheet, the overview and the board share: a picked value, a pane strip, a gesture, a result.

/** A picked value, with the color it has everywhere. */
export const Value = (p: { r: Reading; text: string }) => (
  <span class="vp-value">
    <i style={{ background: p.r.paint(p.text) }} aria-hidden="true" />
    {p.text}
  </span>
);

const MODIFIER: Record<string, string> = { cmd: "⌘", ctrl: "⌃", alt: "⌥", shift: "⇧" };
/** A gesture as a picture: the keys, or the mouse button and how often. */
export function Gesture(p: { do: string }) {
  const keys = () => (p.do.startsWith("key ") ? p.do.slice(4).split("-").map((k) => MODIFIER[k.toLowerCase()] ?? k) : null);
  const mods = () => [...p.do.matchAll(/(cmd|ctrl|alt|shift)-/g)].map((m) => MODIFIER[m[1]]);
  const right = () => p.do.includes("right-click");
  const mouse = () => /click|drag/.test(p.do);
  return (
    <span class="vp-gesture" role="img" aria-label={p.do}>
      <For each={keys() ?? mods()}>{(k) => <kbd>{k}</kbd>}</For>
      <Show when={!keys() && mouse()}>
        <svg viewBox="0 0 12 14" width="12" height="14">
          <path d={right() ? "M6 1h1a3.6 3.6 0 0 1 3.6 3.6v1.8H6z" : "M6 1H5a3.6 3.6 0 0 0-3.6 3.6v1.8H6z"} fill="currentColor" />
          <rect x="1.4" y="1" width="9.2" height="12" rx="3.9" fill="none" stroke="currentColor" stroke-width="1.1" />
          <Show when={p.do.includes("drag")}>
            <path d="M3.4 10h5M7 8.6 8.6 10 7 11.4" fill="none" stroke="currentColor" />
          </Show>
        </svg>
        <Show when={p.do.includes("double")}>
          <small>2×</small>
        </Show>
      </Show>
    </span>
  );
}
/** What a gesture is done on, with the words its picture does not say. */
export const onWhat = (a: { do: string; object: string | null }) => {
  const plain = /^(key \S+|((cmd|ctrl|alt|shift|double|right)-)*click|drag)$/.test(a.do);
  return [plain ? "" : a.do.replace(/^(double-|right-)?click /, ""), a.object].filter(Boolean).join(" · ");
};

/** A way back that is a key, drawn as one. */
export const wayBackKey = (back: string) => (/^(Esc|(Cmd|Ctrl|Shift|Alt)-\S+|\w)$/.test(back) ? `key ${back}` : null);

/** A result's letter; a result with none (across objects) is a quiet mark, never a letter of its own. */
export const Letter = (p: { r: Result }) => (
  <Show when={p.r.letter} fallback={<span class="vp-here" aria-hidden="true" />}>
    <span class={`vp-letter vp-letter-${p.r.dead ? "dead" : p.r.no % 5}`} aria-hidden="true">
      {p.r.letter}
    </span>
  </Show>
);

export const sayText = (m: PaneSay) => (m.kind === "on" ? `shows ${m.text}` : m.kind === "none" ? "does not mark the pick" : m.kind === "ask" ? "the map does not say what it marks" : "nothing is picked");
export const PaneCell = (p: { r: Reading; state: ViewState; pane: string; test?: boolean }) => {
  const m = () => p.r.says(p.state, p.pane);
  return (
    <i
      class={`vp-cell vp-cell-${m()?.kind ?? "off"}`}
      classList={{ "vp-dim": !!hover().pane && hover().pane !== p.pane }}
      style={m()?.kind === "on" ? { background: (m() as { paint: string }).paint } : undefined}
      title={m() ? `${p.r.name(p.state.shows[p.pane])}: ${sayText(m()!)}` : undefined}
      data-pane={p.pane}
      data-journey-pane={p.test && m() ? p.pane : undefined}
      data-mark={p.test ? p.state.marks[p.pane] : undefined}
    />
  );
};
/** Every pane at its own place, so one pane is one column down the whole page. */
export const PaneStrip = (p: { r: Reading; state: ViewState }) => (
  <div class="vp-strip" style={{ "--vp-panes": p.r.v.panes.length }} aria-hidden="true">
    <For each={p.r.v.panes}>{(x) => <PaneCell r={p.r} state={p.state} pane={x.id} test />}</For>
  </div>
);

/** Follow the pane under the pointer, for every strip on the page. */
export const paneHover = {
  onPointerOver: (e: PointerEvent) => {
    const pane = (e.target as Element).closest?.("[data-pane]")?.getAttribute("data-pane") ?? undefined;
    if (pane !== hover().pane) setHover({ ...hover(), pane });
  },
  onPointerLeave: () => setHover({ ...hover(), pane: undefined }),
};

/** A gesture's results, pane by pane. */
export function ResultCells(p: { r: Reading; results: Result[]; untried?: Map<string, string[]> }) {
  const at = () => p.r.byPane(p.results);
  // One result everywhere has nothing to tell apart: a quiet mark, so a letter always means a second meaning.
  const one = () => p.results.length === 1 && !p.results[0].dead;
  const letters = (rs: Result[]) => <For each={rs}>{(x) => one() || !x.letter ? <span class="vp-here" /> : <span class={`vp-letter-${x.dead ? "dead" : x.no % 5}`}>{x.letter}</span>}</For>;
  // A pane can answer in one view and be untried in another: the cell then holds both.
  const say = (pane: string) => {
    const gap = p.untried?.get(pane);
    const does = at().get(pane)?.map((x) => x.does).join("; or ");
    return [does && `${p.r.v.panes.find((x) => x.id === pane)!.title}: ${does}`, gap && `Not tried with ${gap.join(" or ")} open`].filter(Boolean).join(". ") || undefined;
  };
  return (
    <Show when={!at().has(null)} fallback={<span class="vp-result vp-result-any" title={`Any screen: ${p.results.map((x) => x.does).join("; or ")}`}>{letters(p.results)}</span>}>
      <For each={p.r.v.panes}>
        {(x) => (
          <span class="vp-result" classList={{ "vp-result-off": !at().has(x.id), "vp-dim": !!hover().pane && hover().pane !== x.id }} data-journey-cell={at().has(x.id) ? x.id : undefined} title={say(x.id)} data-pane={x.id} data-journey-untried={p.untried?.has(x.id) ? "" : undefined}>
            <Show when={at().get(x.id)} fallback={p.untried?.has(x.id) ? "?" : ""}>{letters(at().get(x.id)!)}<Show when={p.untried?.has(x.id)}><span class="vp-gap">?</span></Show></Show>
          </span>
        )}
      </For>
    </Show>
  );
}
