import { For, Show, createEffect, createMemo, createSignal, on, onCleanup, onMount } from "solid-js";
import { FINDING_LABEL, type JourneyMap, type ViewAction } from "./model";
import { hover, reading, tier, type Result } from "./viewport";
import { Gesture, Letter, ResultCells, onWhat, paneHover, wayBackKey } from "./ViewportMarks";
import { segmentedKeyDown } from "../../components/ui/segmentedKeys";

// The gesture board (`jmode=controls`): every gesture the map names, by what it is done on, across the same pane
// columns as the overview. A letter is a result, so a row with two letters is a gesture with two meanings, a split
// cell gives both in one pane, × does nothing and ? was never tried. A row opens its finding (`jfind`), the next one
// on a second click, or the window it happens in (`jstate`).

type Row = { key: string; object: string | null; do: string; actions: ViewAction[]; untried: Map<string, string[]> };
const FILTERS = ["all", "two", "back", "untried"] as const;
type Filter = (typeof FILTERS)[number];
const FILTER_LABEL: Record<Filter, string> = { all: "Every gesture", two: "Two results", back: "No way back", untried: "Not tried" };

export default function JourneyControls(props: {
  map: JourneyMap;
  state: string | null;
  finding: string | null;
  onState: (id: string | null) => void;
  onFinding: (id: string | null) => void;
}) {
  const r = () => reading(props.map);
  const [filter, setFilter] = createSignal<Filter>("all");
  const rows = createMemo(() => {
    const out = new Map<string, Row>();
    for (const a of r().v.actions) {
      const key = `${a.object ?? ""}:${a.do}`;
      if (!out.has(key)) out.set(key, { key, object: a.object, do: a.do, actions: [], untried: new Map() });
      out.get(key)!.actions.push(a);
    }
    for (const u of r().v.controls.untried)
      for (const pane of new Set(r().v.states.flatMap((s) => Object.keys(s.shows).filter((p) => s.shows[p] === u.in)))) {
        const at = out.get(`${u.object ?? ""}:${u.do}`)?.untried;
        at?.set(pane, [...(at.get(pane) ?? []), r().v.controls.views.find((x) => x.id === u.view)?.title ?? u.view]);
      }
    // A pane with a result shows it, so only a pane without one is left to try.
    return [...out.values()];
  });
  const findings = (x: Row) => r().open.filter((f) => x.actions.some((a) => f.actions.includes(a.id))).sort((a, b) => tier(a.rule) - tier(b.rule));
  const results = (x: Row) => r().results(x.actions);
  const worst = (x: Row) => Math.min(3, ...findings(x).map((f) => tier(f.rule)));
  const passes = (x: Row, f: Filter) => f === "all" || (f === "two" ? results(x).length > 1 : f === "back" ? x.actions.some((a) => !a.dead && a.back === false) : x.untried.size > 0);
  const objects = createMemo(() => {
    const out = new Map<string, Row[]>();
    for (const x of rows()) if (passes(x, filter())) out.set(x.object ?? "", [...(out.get(x.object ?? "") ?? []), x]);
    // What has the most to compare first; what stands on no object, the buttons and keys, last.
    return [...out].map(([object, all]) => ({ object, rows: all })).sort((a, b) => Number(!a.object) - Number(!b.object) || Math.min(...a.rows.map(worst)) - Math.min(...b.rows.map(worst)) || b.rows.length - a.rows.length);
  });
  // The open finding's own gestures, an intended one's too: the board lights what the panel shows.
  const lit = (x: Row) => {
    const f = props.finding ? r().finding.get(props.finding) : null;
    return !!f && x.actions.some((a) => f.actions.includes(a.id));
  };
  const open = (x: Row) => {
    const all = findings(x);
    const i = all.findIndex((f) => f.id === props.finding);
    if (all.length) return props.onFinding(all[(i + 1) % all.length].id);
    props.onState(x.actions[0].states[0] ?? null);
  };
  /**
   * Where a result holds, when its letter does not say: the views, for a pane that answers in another way elsewhere,
   * or the screen, when one pane gives the result and its title does not name it (the field list, in Side panel).
   */
  const where = (x: Row, y: Result) => {
    const ids = new Set(y.actions.map((a) => a.id));
    const split = r()
      .v.controls.rows.find((w) => w.object === x.object && w.do === x.do)
      ?.answers.find((a) => a.kind !== "untried" && a.actions.some((id) => ids.has(id)))
      ?.places.filter((p) => p.endsWith(")"));
    if (split?.length) return split.join(", ");
    const names = [...new Set(y.actions.filter((a) => a.in).map((a) => r().name(a.in)))];
    const panes = new Set(y.actions.flatMap((a) => r().panesOf(a)));
    if (names.length !== 1 || panes.size > 1) return "";
    const named = names[0].toLowerCase();
    return r().v.panes.some((p) => named.includes(p.title.toLowerCase()) || p.title.toLowerCase().includes(named)) ? "" : names[0];
  };
  const upright = () => r().v.panes.length > 6;
  /**
   * What an object is: the map's example, else the values its gestures pick in the windows they open ("Home").
   * Nothing is guessed: an object with neither shows its name alone.
   */
  const example = (object: string) => {
    if (r().v.examples?.[object]) return r().v.examples[object];
    // Only a window whose pick the gesture set: one that inherits the pick says nothing about the object.
    // The pick counts when some window the gesture runs in had another pick: that is the gesture setting it.
    const set = (a: ViewAction) => {
      const pick = r().byId.get(a.to!)?.pick;
      return typeof pick === "string" && a.states.some((x) => x !== a.to && r().byId.get(x)?.pick !== pick) ? pick : null;
    };
    const picks = r().v.actions.filter((a) => a.object === object && a.to && !a.dead).map(set).filter((p): p is string => !!p);
    return [...new Set(picks)].slice(0, 3).join(", ");
  };
  const picked = createMemo(() => (props.finding ? r().finding.get(props.finding) ?? null : null));
  const litRows = createMemo(() => (picked() ? rows().filter(lit) : []));
  /** The lit rows this filter shows; the count on the board is of these, and it says how many the filter hides. */
  const litShown = createMemo(() => litRows().filter((x) => passes(x, filter())));
  // The object heading sticks under the board's own head, whose height depends on the pane names.
  let top!: HTMLDivElement;
  let board!: HTMLDivElement;
  const [topH, setTopH] = createSignal(0);
  onMount(() => {
    const watch = new ResizeObserver(() => setTopH(top.offsetHeight));
    watch.observe(top);
    onCleanup(() => watch.disconnect());
  });
  // A finding opened from the panel brings its first gesture into view, under the sticky heads.
  createEffect(
    on(picked, (f) => {
      const el = f && board.querySelector<HTMLElement>(".vb-gesture.vp-lit");
      if (!el) return;
      const pane = board;
      const box = el.getBoundingClientRect();
      const view = pane.getBoundingClientRect();
      const under = top.offsetHeight + 40;
      if (box.top < view.top + under || box.bottom > view.bottom) pane.scrollTo({ top: pane.scrollTop + box.top - view.top - under });
    }),
  );

  return (
    <div ref={board} class="vb-board" style={{ "--vp-panes": r().v.panes.length, "--vb-top": `${topH()}px` }} {...paneHover} data-journey-controls="ready">
      <div ref={top} class="vb-top">
        <div class="vb-filters">
          <div class="cap-seg" role="radiogroup" aria-label="Gestures shown" onKeyDown={(e) => segmentedKeyDown(e, [...FILTERS], filter(), setFilter)}>
            <For each={FILTERS}>
              {(f) => (
                <button type="button" role="radio" aria-checked={filter() === f} tabIndex={filter() === f ? 0 : -1} onClick={() => setFilter(f)} data-journey-board-filter={f}>
                  {FILTER_LABEL[f]} <span class="vb-count">{rows().filter((x) => passes(x, f)).length}</span>
                </button>
              )}
            </For>
          </div>
          <span class="vb-key"><span class="vp-letter vp-letter-0">A</span><span class="vp-letter vp-letter-1">B</span> a result, one letter for it on every gesture of the object</span>
          <span class="vb-key"><span class="vp-letter vp-letter-dead">×</span> nothing happens</span>
          <span class="vb-key"><span class="vp-letter vb-untried">?</span> not tried</span>
          <span class="vb-key"><span class="vb-ticks"><i class="vp-tick-0" /><i class="vp-tick-1" /></span> its findings</span>
          <span class="vb-key"><span class="vb-blank" /> not in that pane</span>
        </div>
        <p class="vb-status" data-journey-board-status="" data-journey-board-lit={picked() ? litShown().length : undefined}>
          <Show when={picked()} fallback={<span class="vp-quiet">Click a gesture to open its finding beside the board. A gesture with no finding opens the window it is done in.</span>}>
            {(f) => (
              <>
                <span class="vb-status-lit" />
                <span>
                  <Show when={litShown().length} fallback={<>No gesture here has the finding open beside the board: {FINDING_LABEL[f().rule] ?? f().rule}.</>}>
                    <b>{litShown().length === 1 ? "The lit gesture" : `The ${litShown().length} lit gestures`}</b> {litShown().length === 1 ? "has" : "share"} the finding open beside the board: {FINDING_LABEL[f().rule] ?? f().rule}.
                  </Show>
                  <Show when={litRows().length > litShown().length}>
                    {" "}<span data-journey-board-hidden={litRows().length - litShown().length}>The filter hides {litRows().length - litShown().length}.</span>
                  </Show>
                </span>
                <Show when={litRows().length > litShown().length}>
                  <button type="button" class="jr-at" onClick={() => setFilter("all")}>Show every gesture</button>
                </Show>
                <button type="button" class="jr-at" onClick={() => props.onFinding(null)} data-journey-board-clear="">Close it (Esc)</button>
              </>
            )}
          </Show>
        </p>
        <div class="vb-row vb-heads" aria-hidden="true">
          <span />
          <For each={r().v.panes}>{(p) => <span class={upright() ? "vp-pane-name" : "vb-pane-name"} classList={{ "vp-lit": hover().pane === p.id }} title={p.title} data-pane={p.id}>{p.title}</span>}</For>
          <span class="vb-results vb-head-text"><span>What it does</span><span>Way back</span></span>
        </div>
      </div>
      <For each={objects()} fallback={<p class="vb-empty">No gesture on this map is {filter() === "untried" ? "left to try" : filter() === "back" ? "without a way back" : "like that"}.</p>}>
        {(o) => (
          <section>
            <h3 class="vb-object">
              <span class="vb-object-name">{o.object ? o.object : "Buttons and keys"}</span>
              <Show when={o.object && example(o.object)}>{(eg) => <span class="vb-example">such as {eg()}</span>}</Show>
            </h3>
            <For each={o.rows}>
              {(x) => (
                <button
                  type="button"
                  class="vb-row vb-gesture"
                  classList={{ "vp-lit": lit(x) }}
                  aria-label={`${x.do}${x.object ? ` on ${x.object}` : ""}: ${results(x).map((y) => `${y.does} in ${[...new Set(y.actions.map((a) => r().name(a.in)))].join(", ")}`).join("; ")}`}
                  onClick={() => open(x)}
                  data-journey-control={x.key}
                >
                  <span class="vb-name">
                    <span class="vb-ticks"><For each={findings(x)}>{(f) => <i class={`vp-tick-${tier(f.rule)}`} />}</For></span>
                    <Gesture do={x.do} />
                    <span class="vp-cut">{onWhat({ do: x.do, object: null }) || x.do.replace(/^key .*/, "")}</span>
                  </span>
                  <ResultCells r={r()} results={results(x)} untried={x.untried} />
                  <span class="vb-results">
                    <For each={results(x)}>
                      {(y) => (
                        <>
                          <span class="vb-does" title={[...new Set(y.actions.map((a) => r().name(a.in)))].join(", ")}>
                            <Show when={results(x).length > 1}><Letter r={y} /></Show>
                            <span>{y.does}<Show when={where(x, y)}>{(names) => <span class="vp-quiet"> {names()}</span>}</Show></span>
                          </span>
                          <span class="vb-back">
                            <For each={y.dead ? [] : [...new Set(y.actions.map((a) => a.back))]}>
                              {(b, i) => (
                                <>
                                  <Show when={i()}><span class="vp-quiet">or</span></Show>
                                  <Show when={typeof b === "string"} fallback={<span class={b === false ? "vp-bad" : "vp-quiet"}>{b === false ? "None" : b ? "Yes" : "Not said"}</span>}>
                                    <Show when={wayBackKey(b as string)} fallback={<span>{b}</span>}>{(k) => <Gesture do={k()} />}</Show>
                                  </Show>
                                </>
                              )}
                            </For>
                          </span>
                        </>
                      )}
                    </For>
                  </span>
                </button>
              )}
            </For>
          </section>
        )}
      </For>
    </div>
  );
}
