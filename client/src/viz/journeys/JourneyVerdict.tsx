import { For, Show, createMemo } from "solid-js";
import { oddsText, pct, resultTone, unscoredText, type JourneyMap, type JourneyPath, type PathFacts, type Scenario } from "./model";

// The scenario's answer before its steps: whether the proposal is worth building (best today against proposed,
// and who else needs its screens), where the path on screen loses people, and what the proposal needs built.
// Fixed-height lines, so switching scenarios or paths moves nothing below.

export default function JourneyVerdict(props: {
  map: JourneyMap;
  scenario: Scenario;
  /** The path on screen: the second line describes it. */
  path: JourneyPath;
  onPick: (path: string, step: number) => void;
}) {
  const facts = createMemo(() => props.map.analysis?.scenarios.find((s) => s.id === props.scenario.id) ?? null);
  const pathOf = (id: string | null | undefined): PathFacts | null => (id ? facts()?.paths.find((p) => p.id === id) ?? null : null);
  const today = () => pathOf(facts()?.best_today);
  const proposed = () => pathOf(facts()?.best_proposed);
  const title = (id?: string) => props.map.surfaces.find((s) => s.id === id)?.title ?? id ?? "";
  const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
  // What the proposal needs, one entry per screen: a screen two steps change is one thing to build.
  const sizeOf = (id: string) => props.map.surfaces.find((s) => s.id === id)?.effort?.size;
  const needsBy = createMemo(() => {
    const out = new Map<string, { at: string; new_surface: boolean; steps: number[] }>();
    for (const n of facts()?.needs.filter((n) => !n.power) ?? []) {
      const e = out.get(n.at) ?? { at: n.at, new_surface: n.new_surface, steps: [] };
      e.steps.push(n.step);
      out.set(n.at, e);
    }
    return [...out.values()];
  });
  const points = (lift: number) => `${lift > 0 ? "+" : lift < 0 ? "−" : "±"}${Math.abs(Math.round(lift * 100))} points`;

  // A power user's gain is mostly steps: say both, short; the title has the paths' names.
  const powerText = (p: NonNullable<NonNullable<ReturnType<typeof facts>>["power"]>) =>
    [pathOf(p.today), pathOf(p.proposed)]
      .filter((x): x is PathFacts => !!x)
      .map((x) => `${oddsText(x.odds, x.outcome)} in ${plural(x.steps, "step")}`)
      .join(" → ");

  const sel = () => pathOf(props.path.id);
  const verdictWord = { build: "Worth building", weak: "Small gain", power: "For power users", no: "Not on its own", unknown: "No estimate today" } as const;
  // Others that need the same new screens: the proposal's cost is shared with them.
  const sharedWith = createMemo(() => {
    const screens = new Set(needsBy().filter((n) => n.new_surface).map((n) => n.at));
    const others = new Set<string>();
    for (const b of props.map.analysis?.build ?? []) if (screens.has(b.surface)) for (const s of b.scenarios) if (s !== props.scenario.id) others.add(s);
    return others.size;
  });
  const staleHere = createMemo(() => (facts()?.stale_steps ?? []).filter((s) => s.path === props.path.id).map((s) => s.step));
  const reasons = createMemo(() => (facts()?.paths ?? []).reduce((a, p) => [a[0] + p.reasons, a[1] + p.estimates], [0, 0]));

  return (
    <div class="jr-verdict" data-journey-verdict={props.scenario.id}>
      {/* The decision: build it or not, from the best path today against the proposal. */}
      <div class="jr-verdict-line">
        <span class="jr-verdict-label">Decision</span>
        <Show
          when={facts()?.decision}
          fallback={
            <Show when={today()} fallback={<span class="jr-muted">no path with estimates yet</span>}>
              {(t) => (
                <>
                  <button type="button" class="jr-verdict-link" onClick={() => props.onPick(t().id, 1)} data-journey-verdict-path={t().id}>
                    <b class={`jr-odds jr-odds-${resultTone(t().odds, t().outcome)}`}>{oddsText(t().odds, t().outcome)}</b>
                    <span class="jr-muted jr-verdict-name">{t().name}</span>
                  </button>
                  <span class="jr-muted">· no proposal</span>
                </>
              )}
            </Show>
          }
        >
          {(d) => (
            <>
              <b class={`jr-decision jr-decision-${d().verdict}`} data-journey-decision={d().verdict}>
                {verdictWord[d().verdict]}
              </b>
              <Show when={today()}>
                {(t) => (
                  <button type="button" class="jr-verdict-link" onClick={() => props.onPick(t().id, 1)} data-journey-verdict-path={t().id}>
                    <b class={`jr-odds jr-odds-${resultTone(t().odds, t().outcome)}`}>{oddsText(t().odds, t().outcome)}</b>
                    <span class="jr-muted jr-verdict-name">{/\btoday\b/i.test(t().name) ? t().name : `${t().name} today`}</span>
                  </button>
                )}
              </Show>
              <Show when={proposed()}>
                {(p) => (
                  <>
                    <span class="jr-muted jr-verdict-sep">→</span>
                    <button type="button" class="jr-verdict-link" onClick={() => props.onPick(p().id, 1)} data-journey-verdict-path={p().id}>
                      <b class={`jr-odds jr-odds-${resultTone(p().odds, p().outcome)}`}>{oddsText(p().odds, p().outcome)}</b>
                      <span class="jr-muted">proposed</span>
                    </button>
                  </>
                )}
              </Show>
              <Show when={facts()?.lift != null}>
                <span class="jr-verdict-lift" classList={{ "jr-verdict-worse": (facts()?.lift ?? 0) <= 0 }} data-journey-lift>
                  {points(facts()!.lift!)}
                </span>
              </Show>
              {/* When chat wins today, the proposal can still be the way for people who click. */}
              <Show when={(facts()?.lift ?? 1) <= 0 && (facts()?.click_lift ?? 0) > 0 && pathOf(facts()?.best_click)}>
                {(c) => (
                  <span class="jr-muted jr-verdict-extra">
                    · lifts clicking {pct(c().odds)} → {pct(proposed()?.odds ?? null)}
                  </span>
                )}
              </Show>
              <Show when={sharedWith()}>
                <span class="jr-muted jr-verdict-extra">· its new screens serve {plural(sharedWith(), "other scenario")}</span>
              </Show>
            </>
          )}
        </Show>
        <Show when={facts()?.power}>
          {(p) => (
            <button
              type="button"
              class="jr-verdict-link"
              onClick={() => props.onPick((p().proposed ?? p().today)!, 1)}
              title={`Someone who knows the shortcuts: ${p().text}`}
              data-journey-power={p().better ? "better" : "same"}
            >
              <span class="jr-muted">· power user</span> {powerText(p())}
            </button>
          )}
        </Show>
        <span class="jr-muted jr-verdict-note tabular-nums" data-journey-reasons>
          estimates · {reasons()[0]} of {reasons()[1]} say why
        </span>
      </div>
      {/* The path on screen: where it loses people. Follows the lane you pick. */}
      <div class="jr-verdict-line">
        <span class="jr-verdict-label">This path</span>
        <Show when={sel()} fallback={<span class="jr-muted">–</span>}>
          {(p) => (
            <>
              <span>
                <b class={`jr-odds jr-odds-${resultTone(p().odds, p().outcome)}`} data-journey-outcome={p().outcome ?? undefined}>{oddsText(p().odds, p().outcome, p().unscored_steps)}</b>
                {p().outcome
                  ? ` at step ${p().outcome_step} of ${p().steps}`
                  : p().unscored_steps.length
                    ? `: ${unscoredText(p().unscored_steps)}`
                    : ` get there in ${plural(p().steps, "step")}`}
              </span>
              <Show when={p().biggest_loss}>
                {(l) => (
                  <>
                    <span class="jr-muted">·</span>
                    <button type="button" class="jr-verdict-link" onClick={() => props.onPick(p().id, l().step)} data-journey-biggest-drop>
                      biggest drop step {l().step}, {title(l().at)}: <b class="jr-odds jr-odds-lo">{Math.round(l().lost * 100)} of 100</b> who start stop there
                    </button>
                  </>
                )}
              </Show>
              <Show when={staleHere().length}>
                <span class="jr-muted">·</span>
                <button type="button" class="jr-verdict-link jr-verdict-stale" onClick={() => props.onPick(p().id, staleHere()[0])} data-journey-stale-steps>
                  {plural(staleHere().length, "step")} on code changed since the map was reviewed
                </button>
              </Show>
            </>
          )}
        </Show>
      </div>
      <div class="jr-verdict-line jr-verdict-needs">
        <span class="jr-verdict-label">Needs built</span>
        <Show when={facts()?.needs.length && proposed()} fallback={<span class="jr-muted">{proposed() ? "nothing: every step exists today" : "no proposed path"}</span>}>
          {/* Items that do not fit drop out whole (the line wraps into hidden space); the focus panel shows each in full. */}
          {/* The count first, so items that drop out of the line are still counted. */}
          <span class="jr-verdict-count tabular-nums">
            {plural(needsBy().filter((n) => n.new_surface).length, "new screen")}, {plural(needsBy().filter((n) => !n.new_surface).length, "change")}:
          </span>
          <span class="jr-verdict-items">
            <For each={needsBy()}>
              {(n) => (
                <button type="button" class="jr-verdict-item" onClick={() => props.onPick(proposed()!.id, n.steps[0])} data-journey-need={n.at}>
                  {/* One item per screen, with the proposed steps that need it; what each adds is the step's own text. */}
                  <span classList={{ "jr-need-new": n.new_surface }}>{title(n.at)}</span>
                  <span class="jr-muted tabular-nums">
                    {n.new_surface ? `new${sizeOf(n.at) ? ` ${sizeOf(n.at)}` : ""}` : "change"} · step{n.steps.length > 1 ? "s" : ""} {n.steps.join(", ")}
                  </span>
                </button>
              )}
            </For>
          </span>
        </Show>
      </div>
    </div>
  );
}
