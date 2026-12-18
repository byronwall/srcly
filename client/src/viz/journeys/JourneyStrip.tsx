import { For, Show, createEffect, createMemo, on } from "solid-js";
import { ChevronLeft, ChevronRight, EyeOff, TriangleAlert } from "lucide-solid";
import {
  assetUrl,
  cumulativeOdds,
  oddsText,
  oddsTone,
  pathSummary,
  pct,
  resultTone,
  stepProblems,
  stepText,
  stepTone,
  unscoredText,
  type JourneyMap,
  type JourneyPath,
  type LitPath,
  type Scenario,
  type Step,
} from "./model";
import { Verbs } from "./JourneyRail";
import { ShotFigure } from "./shots";
import JourneyVerdict from "./JourneyVerdict";
import JourneyScenarioNav from "./JourneyScenarioNav";
import { IntoLine, LaunchLine, StepCites, StepTags, WrongTurnIcon } from "./JourneyRail";

// A scenario's paths as lanes of step cards, read left to right, one lane per path so today and the proposal
// compare at a glance: every card is the same width, so a longer lane is a longer walk. Under each card, the
// share of people still on the path. Below the lanes, the focused step at full size with its screenshot.
// Arrow keys walk the steps (←/→) and switch lanes (↑/↓), here and on the graph (JourneysView owns the keys);
// the step lives in the URL (`jstep`).

export default function JourneyStrip(props: {
  map: JourneyMap;
  rootPath: string;
  scenario: Scenario;
  /** The scenario's number in the map's order, shown beside its ID, and how many the map has. */
  number: number | null;
  total: number;
  /** The previous or next scenario in map order. */
  onScenarioStep: (delta: 1 | -1) => void;
  path: JourneyPath;
  /** The open path as the graph lights it: the move that led into each step. */
  lit: LitPath;
  /** 1-based; one past the last step is the end of the path. */
  step: number;
  onPick: (path: string, step: number) => void;
  onSurface: (id: string) => void;
  /** Back to every scenario (the crumb, and Esc in the view). */
  onClose: () => void;
}) {
  let lanes!: HTMLDivElement;
  const surfaces = createMemo(() => new Map(props.map.surfaces.map((s) => [s.id, s])));
  const name = (id?: string) => (id ? surfaces().get(id)?.title ?? id : "–");
  const url = (src: string) => assetUrl(props.rootPath, props.map.file, src);
  // A path with no pictures (a proposal: there is no screen yet) gives its text the whole panel.
  const anyShots = createMemo(() => props.path.end_shots.length > 0 || props.path.steps.some((s) => s.shots.length));

  const clampStep = (p: JourneyPath, n: number) => Math.max(1, Math.min(n, p.steps.length + 1));
  const focused = (): Step | null => props.path.steps[props.step - 1] ?? null;
  const atEnd = () => props.step > props.path.steps.length;

  // Keep the focused card in view inside the lanes, clear of the sticky lane names; never scroll the page.
  createEffect(
    on(
      () => [props.path.id, props.step] as const,
      ([pid, n]) => {
        const card = lanes?.querySelector<HTMLElement>(`[data-journey-card="${CSS.escape(pid)}:${n}"]`);
        if (!card) return;
        const head = lanes.querySelector<HTMLElement>(".jr-lane-head")?.offsetWidth ?? 0;
        const box = lanes.getBoundingClientRect();
        const r = card.getBoundingClientRect();
        // Out of view: bring it to the middle of the visible lane, so the steps either side show too.
        if (r.left < box.left + head + 8 || r.right > box.right - 8) {
          const mid = box.left + head + (box.width - head) / 2;
          lanes.scrollBy({ left: r.left + r.width / 2 - mid });
        }
      },
    ),
  );

  const wrongTurnsAt = (surface?: string) => (surface ? (props.scenario.wrong_turns ?? []).filter((w) => w.at === surface) : []);

  return (
    <div class="jr-strip" data-journey-strip={props.scenario.id}>
      <JourneyScenarioNav scenario={props.scenario} number={props.number} total={props.total} onClose={props.onClose} onScenarioStep={props.onScenarioStep} />
      <JourneyVerdict map={props.map} scenario={props.scenario} path={props.path} onPick={props.onPick} />
      <div class="jr-lanes" ref={lanes}>
        {/* One grid column as wide as the longest lane, so every lane's sticky name stays put while they scroll. */}
        <div class="jr-lanes-grid">
        <For each={props.scenario.paths}>
          {(p) => {
            const sum = () => pathSummary(p);
            const issues = () => stepProblems(props.map, props.scenario.id, p.id);
            const facts = () => props.map.analysis?.scenarios.find((x) => x.id === props.scenario.id)?.paths.find((x) => x.id === p.id);
            const stale = () => new Set((props.map.analysis?.scenarios.find((x) => x.id === props.scenario.id)?.stale_steps ?? []).filter((x) => x.path === p.id).map((x) => x.step));
            const current = () => p.id === props.path.id;
            return (
              <div class={`jr-lane jr-kind-${p.kind}`} classList={{ "jr-lane-current": current() }} data-journey-lane={p.id}>
                <button type="button" class="jr-lane-head" onClick={() => props.onPick(p.id, clampStep(p, props.step))} title={`Show ${p.name}`}>
                  <span class="jr-lane-name">
                    <span class="jr-dot" />
                    <span class="jr-lane-title">{p.name}</span>
                  </span>
                  <span class="jr-lane-meta">
                    <span class={`jr-odds jr-odds-${resultTone(sum().odds, sum().outcome)}`} data-journey-unscored={p.unscored_steps?.length ? p.unscored_steps.join(",") : undefined}>
                      {oddsText(sum().odds, sum().outcome, p.unscored_steps)}
                    </span>
                    <Show when={p.unscored_steps?.length}>
                      <span class="jr-muted"> · {unscoredText(p.unscored_steps)}</span>
                    </Show>
                    <span class="jr-muted"> · {sum().steps} steps</span>
                    <Show when={p.launch}>
                      <span class="jr-muted" data-journey-lane-launch> · {pct(p.launch!.take)} at launch</span>
                    </Show>
                  </span>
                  {/* The path's funnel: one bar per step, as tall as the share still on the path after it; the
                      step that loses the most people is red. */}
                  <span class="jr-funnel" aria-hidden="true">
                    <For each={facts()?.survival ?? []}>
                      {(left, i) => (
                        <span
                          class="jr-funnel-bar"
                          classList={{ "jr-funnel-drop": facts()?.biggest_loss?.step === i() + 1, "jr-funnel-on": current() && props.step === i() + 1, "jr-funnel-unknown": left == null }}
                          style={{ height: left == null ? undefined : `${Math.max(1, Math.round(left * 16))}px` }}
                        />
                      )}
                    </For>
                  </span>
                  <span class="jr-lane-worst">
                    <Show when={facts()?.biggest_loss} fallback={"\u00a0"}>
                      {(l) => (
                        <>
                          biggest drop: step {l().step}, {Math.round(l().lost * 100)} of 100
                        </>
                      )}
                    </Show>
                  </span>
                </button>
                <div class="jr-cards">
                  <For each={p.steps}>
                    {(s, i) => {
                      const n = () => i() + 1;
                      const problem = () => issues().get(n());
                      // The card where the path loses the most people, the same step the verdict and the funnel name.
                      const worst = () => facts()?.biggest_loss?.step === n();
                      const on = () => current() && props.step === n();
                      return (
                        <>
                          <Show when={i() > 0}>
                            <span class="jr-link-move" classList={{ "jr-link-missing": !!problem() }} title={problem()?.map((x) => x.message).join("\n")} aria-hidden="true">
                              <Show when={problem()}>?</Show>
                            </span>
                          </Show>
                          <button
                            type="button"
                            class="jr-card"
                            classList={{ "jr-card-on": on(), "jr-card-adds": !!s.adds, "jr-card-worst": worst(), "jr-card-stale": stale().has(n()) }}
                            onClick={() => props.onPick(p.id, n())}
                            data-journey-card={`${p.id}:${n()}`}
                            aria-current={on() ? "step" : undefined}
                          >
                            <span class="jr-card-head">
                              <span class="jr-num">{n()}</span>
                              <span class="jr-card-at">{name(s.at)}</span>
                              <Show when={s.hidden}>
                                <EyeOff size={11} class="jr-card-hidden" aria-label={`Hidden: ${s.hidden}`} />
                              </Show>
                              <Show when={stale().has(n())}>
                                <span class="jr-card-stale-dot" title="A file this screen links changed since the map was stamped" />
                              </Show>
                            </span>
                            <span class="jr-card-do">
                              <Verbs verbs={s.verbs} table={props.map.verbs} docs={props.map.verb_docs} /> {s.do}
                            </span>
                            <span class="jr-card-odds">
                              {/* The bar and the number say the same thing: this step's estimated odds. */}
                              <span class="jr-bar">
                                <span
                                  class={`jr-bar-fill jr-bar-${stepTone(s)}`}
                                  style={{ width: `${typeof s.p === "number" && !s.check && stepTone(s) !== "break" ? Math.round(s.p * 100) : 0}%` }}
                                />
                              </span>
                              <span class={`jr-odds jr-odds-${stepTone(s)}`} data-journey-step-outcome={s.outcome ?? undefined}>
                                {worst() ? "▼ " : ""}
                                {stepText(s)}
                              </span>
                            </span>
                          </button>
                        </>
                      );
                    }}
                  </For>
                  <span class="jr-link-move" aria-hidden="true" />
                  <button
                    type="button"
                    class="jr-card jr-card-end"
                    classList={{ "jr-card-on": current() && props.step > p.steps.length }}
                    onClick={() => props.onPick(p.id, p.steps.length + 1)}
                    data-journey-card={`${p.id}:${p.steps.length + 1}`}
                    title="Where the path ends, and the share of people who get there"
                  >
                    <span class="jr-muted jr-small">Gets there</span>
                    <span class={`jr-end-odds jr-odds-${resultTone(sum().odds, sum().outcome)}`} classList={{ "jr-end-unscored": !!p.unscored_steps?.length }}>
                      {oddsText(sum().odds, sum().outcome, p.unscored_steps)}
                    </span>
                  </button>
                </div>
              </div>
            );
          }}
        </For>
        </div>
      </div>
      <p class="jr-legend jr-muted jr-small" data-journey-legend>
        <span>Bar and % on a card: the estimated chance a read-in person gets that step right</span>
        <span>Bars by a path's name: the share still on the path after each step</span>
        <span>
          <span class="jr-odds jr-odds-lo">under 40%</span> · <span class="jr-odds jr-odds-mid">under 70%</span>
        </span>
        <span>▼ where the path loses the most people</span>
        <span>
          <span class="jr-legend-q">?</span> a move the map has no transition for
        </span>
        <span>←/→ step · ↑/↓ path · j/k scenario</span>
      </p>

      <div class="jr-focus" classList={{ "jr-focus-text": !anyShots() }} data-journey-focus={`${props.path.id}:${props.step}`}>
        <div class="jr-focus-text-col">
          <div class="jr-focus-nav">
            <span class="jr-muted jr-small tabular-nums">
              {atEnd() ? "End of the path" : `Step ${props.step} of ${props.path.steps.length}`} · {props.path.name}
            </span>
            <span class="jr-focus-buttons">
              <button type="button" class="jr-tool" disabled={props.step <= 1} onClick={() => props.onPick(props.path.id, props.step - 1)} title="Previous step (←)" data-journey-prev>
                <ChevronLeft size={14} />
              </button>
              <button type="button" class="jr-tool" disabled={atEnd()} onClick={() => props.onPick(props.path.id, props.step + 1)} title="Next step (→)" data-journey-next>
                <ChevronRight size={14} />
              </button>
            </span>
          </div>
          <Show
            when={!atEnd() && focused()}
            fallback={
              <div class="jr-focus-body">
                <p class="jr-focus-do">
                  {props.path.outcome
                    ? `${props.path.outcome === "blocked" ? "Not possible" : "A wrong result"}: step ${props.path.outcome_step} stops every person before the expected result.`
                    : props.path.unscored_steps?.length
                      ? `Unscored: ${unscoredText(props.path.unscored_steps)} before the path has odds.`
                      : `${pct(pathSummary(props.path).odds)} of people get there in ${props.path.steps.length} steps.`}
                </p>
                <LaunchLine launch={props.path.launch} />
                <Show when={props.scenario.expect.length}>
                  <p class="jr-muted jr-small">They should see:</p>
                  <ul class="jr-list">
                    <For each={props.scenario.expect}>
                      {(x) => (
                        <li>
                          <b>{x.value}</b>
                          <Show when={x.where}>
                            <span class="jr-muted"> · {x.where}</span>
                          </Show>
                        </li>
                      )}
                    </For>
                  </ul>
                </Show>
              </div>
            }
          >
            {(s) => {
              const cum = () => cumulativeOdds(props.path)[props.step - 1];
              // The linked files of a step's screen (and its via screens) that changed since the stamp.
              const changedUnder = (st: { at?: string; via?: string[] }) => {
                const on = new Set([st.at, ...(st.via ?? [])]);
                return props.map.freshness.files.filter((f) => (f.state === "changed" || f.state === "missing") && f.surfaces.some((x) => on.has(x))).map((f) => f.path);
              };
              const problems = () => stepProblems(props.map, props.scenario.id, props.path.id).get(props.step) ?? [];
              return (
                <div class="jr-focus-body">
                  <IntoLine into={props.lit.into.get(props.step)} step={props.step} name={name} />
                  <div class="jr-focus-where">
                    <For each={[...(s().via ?? []), s().at].filter((x): x is string => !!x)}>
                      {(id, i) => (
                        <>
                          <Show when={i() > 0}>
                            <span class="jr-muted"> › </span>
                          </Show>
                          <button type="button" class="jr-at" onClick={() => props.onSurface(id)} data-journey-at={id}>
                            {name(id)}
                          </button>
                        </>
                      )}
                    </For>
                  </div>
                  <p class="jr-focus-do">
                    <Verbs verbs={s().verbs} table={props.map.verbs} docs={props.map.verb_docs} /> {s().do}
                  </p>
                  <Show when={s().see}>
                    <p class="jr-see">
                      <span class="jr-muted">Sees </span>
                      {s().see}
                    </p>
                  </Show>
                  <Show when={s().why}>
                    <p class="jr-muted jr-small">{s().why}</p>
                  </Show>
                  <Show when={s().adds}>
                    <p class="jr-adds">{s().adds}</p>
                  </Show>
                  <StepTags step={s()} />
                  <StepCites step={s()} />
                  <p class="jr-focus-odds jr-small">
                    <span class="jr-muted">This step </span>
                    <span class={`jr-odds jr-odds-${stepTone(s())}`}>{stepText(s())}</span>
                    <span class="jr-muted"> · still on the path </span>
                    <span class={`jr-odds jr-odds-${oddsTone(cum() ?? null)}`}>{pct(cum() ?? null)}</span>
                    <span class="jr-muted"> · estimates</span>
                  </p>
                  {/* What changed under this step: the linked files of its screen (and any it passes through). */}
                  <Show when={changedUnder(s()).length}>
                    <p class="jr-warn jr-small" data-journey-step-stale>
                      <TriangleAlert size={12} class="jr-inline-icon" /> {changedUnder(s()).map((f) => f.split("/").pop()).join(", ")} changed since the map was reviewed: recheck this step
                      <span class="jr-muted"> · srcly journeys diff shows the lines; srcly journeys stamp marks it reviewed</span>
                    </p>
                  </Show>
                  <For each={problems()}>
                    {(p) => (
                      <p class="jr-warn jr-small">
                        <TriangleAlert size={12} class="jr-inline-icon" /> {p.message.replace(/^[^:]*step \d+: /, "")}
                      </p>
                    )}
                  </For>
                  <For each={wrongTurnsAt(s().at)}>
                    {(w) => (
                      <p class="jr-wrong jr-small jr-noted">
                        <WrongTurnIcon />
                        <span>
                        <b>Wrong turn</b> {w.turn}
                        <Show when={w.cost}>
                          <span class="jr-muted"> · {w.cost}</span>
                        </Show>
                        </span>
                      </p>
                    )}
                  </For>
                  <Show when={s().shots.length > 1}>
                    <div class="jr-focus-more">
                      <For each={s().shots.slice(1)}>{(shot) => <ShotFigure shot={shot} alt={`Step ${props.step}`} url={url} />}</For>
                    </div>
                  </Show>
                </div>
              );
            }}
          </Show>
        </div>
        <Show when={anyShots()}>
          <div class="jr-focus-shot">
            <Show
              when={(atEnd() ? props.path.end_shots : focused()?.shots ?? [])[0]}
              keyed
              fallback={<p class="jr-muted jr-small jr-focus-noshot">No screenshot for this step.</p>}
            >
              {(shot) => <ShotFigure shot={shot} alt={atEnd() ? "At the end" : `Step ${props.step}`} url={url} class="jr-focus-figure" />}
            </Show>
          </div>
        </Show>
      </div>
    </div>
  );
}
