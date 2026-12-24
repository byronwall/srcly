import { For, Show, createMemo, createSignal } from "solid-js";
import type { JourneyMap, ViewAction } from "./model";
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
  const lit = (x: Row) => !!props.finding && findings(x).some((f) => f.id === props.finding);
  const quiet = () => !!props.finding && r().finding.has(props.finding);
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

  return (
    <div class="vb-board" style={{ "--vp-panes": r().v.panes.length }} {...paneHover} data-journey-controls="ready">
      <div class="vb-top">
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
        <div class="vb-row vb-heads" aria-hidden="true">
          <span />
          <For each={r().v.panes}>{(p) => <span class={upright() ? "vp-pane-name" : "vb-pane-name"} classList={{ "vp-lit": hover().pane === p.id }} title={p.title} data-pane={p.id}>{p.title}</span>}</For>
          <span class="vb-results vb-head-text"><span>What it does</span><span>Way back</span></span>
        </div>
      </div>
      <For each={objects()} fallback={<p class="vb-empty">No gesture on this map is {filter() === "untried" ? "left to try" : filter() === "back" ? "without a way back" : "like that"}.</p>}>
        {(o) => (
          <section>
            <h3 class="vb-object">{o.object ? o.object : "Buttons and keys"}</h3>
            <For each={o.rows}>
              {(x) => (
                <button
                  type="button"
                  class="vb-row vb-gesture"
                  classList={{ "vp-lit": lit(x), "vp-off": quiet() && !lit(x) }}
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
