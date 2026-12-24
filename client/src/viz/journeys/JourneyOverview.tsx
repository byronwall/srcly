import { For, Show, createMemo } from "solid-js";
import type { JourneyMap, ViewFinding } from "./model";
import { hover, reading, setHover, tier } from "./viewport";
import { Gesture, Letter, PaneCell, ResultCells, Value, onWhat, paneHover, sayText } from "./ViewportMarks";

// Every window by every pane: a row is a window, a column is a pane, a block of color is what that pane says is
// picked. A break in a column's color is a pane that lost the pick or shows another. The changes under it keep the
// same columns, so a pane reads straight down from what it shows to what each gesture does there.

export default function JourneyOverview(props: { map: JourneyMap; state: string | null; finding: string | null; onState: (id: string | null) => void }) {
  const r = () => reading(props.map);
  const finding = createMemo(() => r().finding.get(hover().finding ?? props.finding ?? "") ?? null);
  const unmarked = () => r().states.some((s) => Object.values(s.marks).includes("nothing"));
  const unsaid = () => r().states.some((s) => s.pick && Object.values(s.marks).includes("unsaid"));
  return (
    <section class="vp-overview" style={{ "--vp-panes": r().v.panes.length }} {...paneHover} data-journey-overview="">
      <div class="vp-row vp-row-heads" aria-hidden="true">
        <span />
        <For each={r().v.panes}>{(p) => <span class="vp-pane-name" classList={{ "vp-lit": hover().pane === p.id }} title={p.title} data-pane={p.id}>{p.title}</span>}</For>
      </div>
      <For each={r().states}>
        {(s) => (
          <button
            type="button"
            class="vp-row vp-row-window"
            classList={{
              "vp-trouble": r().trouble(s.id).length > 0,
              "vp-lit": hover().state === s.id || props.state === s.id || (!!finding() && r().touches(finding()!, s.id)),
              "vp-off": !!props.finding && finding()?.id === props.finding && !r().touches(finding()!, s.id),
            }}
            aria-label={[s.title, ...r().v.panes.flatMap((p) => { const m = r().says(s, p.id); return m?.kind === "on" ? [`${r().name(s.shows[p.id])} ${sayText(m)}`] : []; })].join(", ")}
            onClick={() => props.onState(s.id)}
            onPointerEnter={() => setHover({ ...hover(), state: s.id })}
            onPointerLeave={() => setHover({ ...hover(), state: undefined })}
            data-journey-overview-state={s.id}
          >
            <span class="vp-row-name" title={s.title}>
              <b>{r().no.get(s.id)}</b>
              <span>{s.title}</span>
            </span>
            <For each={r().v.panes}>{(p) => <PaneCell r={r()} state={s} pane={p.id} />}</For>
          </button>
        )}
      </For>
      <p class="vp-key">
        <For each={r().values}>{(x) => <Value r={r()} text={x} />}</For>
        <Show when={unmarked()}>
          <span class="vp-value"><i class="vp-key-none" />no mark</span>
        </Show>
        <Show when={unsaid()}>
          <span class="vp-value"><i class="vp-key-ask" />not said</span>
        </Show>
      </p>
    </section>
  );
}

/** One finding on the pane columns: what a gesture gives in each, or what each says is picked. */
export function FindingRow(props: { map: JourneyMap; f: ViewFinding; picked?: boolean; onFinding: (id: string) => void }) {
  const r = () => reading(props.map);
  const acts = createMemo(() => r().actionsOf(props.f));
  const state = () => r().byId.get(props.f.states[0]);
  const label = () => {
    const a = acts()[0];
    const all = new Set(acts().map(onWhat));
    return all.size === 1 ? [...all][0] || a.do.replace(/^key /, "") : a.do;
  };
  const panes = createMemo(() => new Set(acts().flatMap((a) => r().panesOf(a))));
  const results = createMemo(() => r().results(acts()));
  /** Letters stand in the row only when the gesture has two results; under it, what each letter means. */
  const lettered = () => tier(props.f.rule) === 1 && props.f.rule !== "pick-lost" && results().length > 1;
  return (
    <button
      type="button"
      class="vp-row vp-find"
      classList={{ "vp-lit": props.picked }}
      title={props.f.text}
      aria-label={props.f.text}
      onClick={() => props.onFinding(props.f.id)}
      onPointerEnter={() => setHover({ ...hover(), finding: props.f.id })}
      onPointerLeave={() => setHover({ ...hover(), finding: undefined })}
      data-journey-finding={props.f.id}
    >
      <span class="vp-find-name">
        <Show when={acts().length} fallback={<><b class="vp-no">{r().no.get(state()?.id ?? "")}</b><span class="vp-cut">{state()?.title}</span></>}>
          <Gesture do={acts()[0].do} />
          <span class="vp-cut">{label()}</span>
        </Show>
      </span>
      <Show
        when={props.f.rule !== "pick-lost"}
        fallback={
          <span class="vp-find-lost">
            <span class="vp-quiet">{r().no.get(state()?.id ?? "")}</span>
            <Show when={state()?.pick}>{(p) => <Value r={r()} text={p() as string} />}</Show>
            <span class="vp-quiet">→ {r().no.get(acts()[0]?.to ?? "")}</span>
            <span class="vp-bad">nothing picked</span>
          </span>
        }
      >
        <Show when={acts().length} fallback={<For each={r().v.panes}>{(p) => <PaneCell r={r()} state={state()!} pane={p.id} />}</For>}>
          <Show when={tier(props.f.rule) === 1} fallback={
            <Show when={panes().size} fallback={<span class="vp-result vp-result-any"><span class="vp-here">on any screen</span></span>}>
              <For each={r().v.panes}>{(p) => <span class={`vp-result ${panes().has(p.id) ? "" : "vp-result-off"}`} data-pane={p.id}><Show when={panes().has(p.id)}><span class="vp-here" /></Show></span>}</For>
            </Show>
          }>
            <ResultCells r={r()} results={results()} />
          </Show>
        </Show>
      </Show>
      <span class="vp-find-key" data-journey-finding-key="">
        <Show when={lettered()} fallback={<span class="vp-cut">{props.f.text}</span>}>
          <For each={results()}>{(x) => <span class="vp-find-say"><Letter r={x} /><span>{x.does}</span></span>}</For>
        </Show>
      </span>
    </button>
  );
}
