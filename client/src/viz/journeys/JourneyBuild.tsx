import { For, Show, createMemo } from "solid-js";
import { type JourneyMap, type Scenario } from "./model";

// Build: what the selected proposal needs built, its own view beside Scenarios and Graph. The new screens ranked by
// points per unit of work once every one has an effort size (by points until then), then the changes its paths make
// to today's screens. A row selects its screen, so the rail shows it; nothing else on the page lights up on hover.
// A scenario ID in a row opens that scenario at the step that needs the screen. With a scenario open, the rows it
// needs are tinted and counted under the headline. Computed on the server (services/journeys_digest.py), the same numbers `srcly journeys show` prints.

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const fmtValue = (v: number) => (v >= 10 ? String(Math.round(v)) : v.toFixed(1).replace(/\.0$/, ""));

export default function JourneyBuild(props: {
  map: JourneyMap;
  selected: string | null;
  /** The open scenario, if any: the rows it needs are tinted. */
  scenario: Scenario | null;
  scenarioNo: number | null;
  onSurface: (id: string) => void;
  /** Open a scenario, on its proposed path at the step that needs the screen. */
  onScenario: (id: string, at?: { path?: string; step?: number }) => void;
  /** Read the map with one proposal (a build-order row). */
  onProposal: (id: string) => void;
}) {
  const a = () => props.map.analysis;
  const row = createMemo(() => props.map.proposals.find((r) => r.id === props.map.proposal) ?? null);
  const byValue = () => a().build_rank === "value";
  type Build = JourneyMap["analysis"]["build"][number];
  const barOf = (b: Build) => (byValue() ? (b.value ?? 0) : b.lift * 100);
  const maxBar = createMemo(() => Math.max(0.01, ...a().build.map(barOf)));
  const sizedCount = () => a().build.filter((b) => b.effort).length;
  // The cost is the server's: every screen of the proposal and of the proposals it uses, stood on or not.
  const units = () => row()?.units ?? 0;
  const order = () => props.map.build_order ?? [];
  // Screens of the proposals it uses that its own paths do not stand on: built first, counted in the cost.
  const usedScreens = () => (row()?.build ?? []).filter((b) => !b.own && !a().build.some((x) => x.surface === b.surface)).length;
  const scenNo = createMemo(() => new Map(props.map.scenarios.map((s, i) => [s.id, i + 1])));
  const titleOf = (id: string) => props.map.surfaces.find((s) => s.id === id)?.title ?? id;
  const proposalTitle = (id?: string | null) => props.map.proposals.find((r) => r.id === id)?.title ?? id ?? "";
  // Steps on today's screens that the proposal changes, one row per screen.
  const changes = createMemo(() => {
    const out = new Map<string, { at: string; steps: number; scenarios: string[]; adds: string[] }>();
    for (const s of a().scenarios)
      for (const n of s.needs) {
        if (n.new_surface) continue;
        const e = out.get(n.at) ?? { at: n.at, steps: 0, scenarios: [], adds: [] };
        e.steps += 1;
        if (!e.scenarios.includes(s.id)) e.scenarios.push(s.id);
        if (n.adds && !e.adds.includes(n.adds)) e.adds.push(n.adds);
        out.set(n.at, e);
      }
    return [...out.values()].sort((x, y) => y.scenarios.length - x.scenarios.length || y.steps - x.steps);
  });
  const forOpen = (list: string[]) => !!props.scenario && list.includes(props.scenario.id);
  const openNew = () => a().build.filter((b) => forOpen(b.scenarios)).length;
  const openChanges = () => changes().filter((c) => forOpen(c.scenarios)).length;
  // Where a scenario meets a screen: its proposed path, at the first step that stands on it.
  const openAt = (scen: string, surface: string) => {
    const f = a().scenarios.find((x) => x.id === scen);
    const need = f?.needs.find((n) => n.at === surface);
    props.onScenario(scen, f?.best_proposed ? { path: f.best_proposed, step: need?.step } : undefined);
  };
  // The scenarios a row serves, each a link to its step; the open scenario's own is marked.
  const Scenarios = (p: { list: string[]; surface: string }) => (
    <span class="jr-muted jr-small jr-build-scen tabular-nums">
      <For each={p.list}>
        {(id, i) => (
          <>
            <Show when={i() > 0}> · </Show>
            <button
              type="button"
              class="jr-build-scen-link"
              classList={{ "jr-build-scen-on": props.scenario?.id === id }}
              onClick={(e) => (e.stopPropagation(), openAt(id, p.surface))}
              onKeyDown={(e) => e.stopPropagation()}
              title={`Open ${props.map.scenarios.find((x) => x.id === id)?.title ?? id} at the step that needs this screen`}
              data-journey-build-scenario={`${p.surface}:${id}`}
            >
              {scenNo().get(id) ?? "?"} {id}
            </button>
          </>
        )}
      </For>
    </span>
  );
  // A row is a button that selects its screen; it holds the scenario links, so it is not a <button> itself.
  const rowKeys = (e: KeyboardEvent, id: string) => (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget && (e.preventDefault(), props.onSurface(id));

  return (
    <div class="jr-score jr-build-view" data-journey-build-view={props.map.proposal}>
      <Show
        when={props.map.proposal !== "today"}
        fallback={
          <div class="jr-empty">
            <p><b>Today builds nothing.</b></p>
            <p>Pick a proposal in the toolbar to see the screens it needs, ranked by value for their cost.</p>
          </div>
        }
      >
        <p class="jr-score-headline" data-journey-build-head>
          {props.map.proposal === "all" ? "All proposals together need" : `${row()?.title ?? props.map.proposal} needs`} {plural(a().build.length, "new screen")}
          <Show when={props.map.proposal !== "all" && usedScreens()}> and {plural(usedScreens(), "screen")} from what it uses</Show>
          <Show when={row() && !row()!.unsized.length && units()}>
            {" "}
            · <span class="tabular-nums">{plural(units(), "unit")}</span> of work
          </Show>
          <Show when={row() && row()!.value != null}>
            {" "}
            · <span class="tabular-nums">{fmtValue(row()!.value!)}</span> points a unit
          </Show>
          <Show when={changes().length}> and changes {plural(changes().length, "screen")} that {changes().length === 1 ? "exists" : "exist"} today</Show>.
        </p>
        {/* Always one line, so switching proposals moves nothing below. */}
        <p class="jr-muted jr-small jr-build-stands" data-journey-build-stands>
          {props.map.proposal === "all"
            ? "Every proposal's new screens, each counted once."
            : row()?.uses_titles.length
              ? `Stands on ${row()!.uses_titles.join(" and ")}: build ${row()!.uses_titles.length === 1 ? "it" : "them"} first; ${row()!.uses_titles.length === 1 ? "its" : "their"} screens count in the cost.`
              : "Stands on today's screens alone."}
        </p>
        {/* One line always: what the open scenario needs, or how to reach a scenario from here, so opening one
            moves nothing below. */}
        <Show
          when={props.scenario}
          fallback={
            <p class="jr-small jr-build-for-note" data-journey-build-for="">
              A scenario's ID in a row opens it at the step that needs that screen; with a scenario open, its rows are tinted here.
            </p>
          }
        >
          {(sc) => (
            <p class="jr-small jr-build-for-note" data-journey-build-for={sc().id}>
              <span class="jr-build-for-swatch" aria-hidden="true" />
              Tinted: what <span class="jr-scen-num">{props.scenarioNo}</span> <span class="jr-scen-id">{sc().id}</span> {sc().title} needs,{" "}
              <span class="tabular-nums">
                {openNew()} of the new screens and {openChanges()} of the changes.
              </span>
            </p>
          )}
        </Show>
        {/* All: the order to build the proposals in, each after the ones it uses. */}
        <Show when={props.map.proposal === "all" && order().length > 1}>
          <h3 class="jr-score-h">Build order</h3>
          <p class="jr-muted jr-small">Each proposal after the proposals it uses. Its own screens' size, then the running total (S is 1 unit, M 2, L 4, XL 8).</p>
          <ol class="jr-build jr-build-order" data-journey-build-order>
            <For each={order()}>
              {(b, i) => (
                <li>
                  <button type="button" class="jr-build-row jr-build-order-row" onClick={() => props.onProposal(b.proposal)} title={`Read the map with ${b.title}`} data-journey-build-step={b.proposal}>
                    <span class="jr-build-title">
                      <span class="jr-muted tabular-nums">{i() + 1}.</span> {b.title}
                      <Show when={b.uses.length}>
                        <span class="jr-muted jr-build-from"> · after {b.uses.map(proposalTitle).join(", ")}</span>
                      </Show>
                      <Show when={b.cycle}>
                        <span class="jr-warn"> · its uses form a cycle</span>
                      </Show>
                    </span>
                    <span class="jr-build-size tabular-nums">{b.screens.map((x) => x.size ?? "?").join("+") || "–"}</span>
                    <span class="tabular-nums">
                      {plural(b.units, "unit")} <span class="jr-muted">· {b.total_units} in all</span>
                    </span>
                    <span class="jr-muted tabular-nums">+{Math.round(b.points)} points</span>
                  </button>
                </li>
              )}
            </For>
          </ol>
        </Show>
        <h3 class="jr-score-h">New screens</h3>
        <p class="jr-muted jr-small" data-journey-build-rank={a().build_rank}>
          <Show
            when={byValue()}
            fallback={
              <>
                Ranked by the points they add (each scenario's lift split evenly among the new screens it needs).{" "}
                <span class="jr-build-unsized-note">
                  {sizedCount()} of {a().build.length} have an effort size; size the rest (<code>effort: S|M|L|XL</code>) to rank by points per unit of work.
                </span>
              </>
            }
          >
            Ranked by points per unit of work: each scenario's lift split evenly among the new screens it needs, over the screen's size (S is 1 unit, M 2, L 4, XL 8). Sizes and odds are the
            author's estimates.
          </Show>
        </p>
        <Show when={a().build.length} fallback={<p class="jr-muted jr-small">None: this proposal's paths stand only on screens that exist today.</p>}>
          <div class="jr-build-headrow jr-muted" aria-hidden="true">
            <span>Screen</span>
            <span>{byValue() ? "Points a unit" : "Points"}</span>
            <span>Size</span>
            <span>Needed by</span>
            <span>Scenarios</span>
          </div>
          <ol class="jr-build">
            <For each={a().build}>
              {(b) => (
                <li>
                  <div
                    role="button"
                    tabIndex={0}
                    class="jr-build-row"
                    classList={{ "jr-build-on": props.selected === b.surface, "jr-build-for": forOpen(b.scenarios) }}
                    onClick={() => props.onSurface(b.surface)}
                    onKeyDown={(e) => rowKeys(e, b.surface)}
                    data-journey-build={b.surface}
                  >
                    <span class="jr-build-title">
                      {b.title}
                      <Show when={props.map.proposal === "all" || (row() && props.map.surfaces.find((s) => s.id === b.surface)?.proposal !== props.map.proposal)}>
                        <span class="jr-muted jr-build-from"> · {proposalTitle(props.map.surfaces.find((s) => s.id === b.surface)?.proposal)}</span>
                      </Show>
                    </span>
                    <span class="jr-build-lift tabular-nums">
                      <span class="jr-build-bar" style={{ width: `${Math.round((barOf(b) / maxBar()) * 100)}%` }} />
                      <span>{byValue() ? `${fmtValue(b.value!)} a unit` : `+${Math.round(b.lift * 100)}`}</span>
                    </span>
                    <span class="jr-build-size tabular-nums" data-journey-effort={b.effort?.size ?? ""}>
                      <Show when={b.effort} fallback={<span class="jr-build-nosize">size?</span>}>
                        <Show when={byValue()} fallback={<span>{b.effort!.size}</span>}>
                          <span class="jr-muted">+{Math.round(b.lift * 100)} for</span> <span>{b.effort!.size}</span>
                        </Show>
                      </Show>
                    </span>
                    <span class="jr-muted tabular-nums">
                      {plural(b.scenarios.length, "scenario")} · {plural(b.steps, "step")}
                    </span>
                    <Scenarios list={b.scenarios} surface={b.surface} />
                  </div>
                </li>
              )}
            </For>
          </ol>
        </Show>
        <Show when={changes().length}>
          <h3 class="jr-score-h">Changes to today's screens</h3>
          <p class="jr-muted jr-small">Steps on a screen that exists today whose <code>adds</code> say something must change there.</p>
          <ol class="jr-build">
            <For each={changes()}>
              {(c) => (
                <li>
                  <div
                    role="button"
                    tabIndex={0}
                    class="jr-build-row jr-build-change"
                    classList={{ "jr-build-on": props.selected === c.at, "jr-build-for": forOpen(c.scenarios) }}
                    onClick={() => props.onSurface(c.at)}
                    onKeyDown={(e) => rowKeys(e, c.at)}
                    title={c.adds.join("\n")}
                    data-journey-change={c.at}
                  >
                    <span class="jr-build-title jr-build-title-today">{titleOf(c.at)}</span>
                    <span class="jr-muted jr-small jr-build-adds">{c.adds[0]}</span>
                    <span class="jr-muted tabular-nums">
                      {plural(c.scenarios.length, "scenario")} · {plural(c.steps, "step")}
                    </span>
                    <Scenarios list={c.scenarios} surface={c.at} />
                  </div>
                </li>
              )}
            </For>
          </ol>
        </Show>
      </Show>
    </div>
  );
}
