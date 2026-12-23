import { For, Show, createMemo } from "solid-js";
import { oddsText, resultTone, type JourneyMap, type ProposalRow } from "./model";

// The Proposals page (`jmode=proposals`), opened from the proposal picker: one row per proposal, each against today
// on its own, then All. What it is, the gaps it closes, the scenarios it lifts and by how much, the screens it adds,
// its cost and the points it buys per unit of work. Read-only: agents write proposals as files beside the map.
// A row picks the proposal; a scenario in it opens that scenario on the proposal's path; a new screen in it opens
// Build with the proposal and that screen selected.

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const fmt = (v: number) => (v >= 10 ? String(Math.round(v)) : v.toFixed(1).replace(/\.0$/, ""));
const signed = (lift: number | null) => (lift == null ? "–" : `${lift > 0 ? "+" : lift < 0 ? "−" : "±"}${Math.abs(Math.round(lift * 100))}`);

export default function JourneyProposals(props: {
  map: JourneyMap;
  onPick: (id: string) => void;
  onScenario: (proposal: string, scenario: string, path: string) => void;
  onBuild: (proposal: string, surface: string) => void;
}) {
  const rows = createMemo(() => props.map.proposals);
  const scenNo = createMemo(() => new Map(props.map.scenarios.map((s, i) => [s.id, i + 1])));
  const scenTitle = (id: string) => props.map.scenarios.find((s) => s.id === id)?.title ?? id;
  const problemsOf = (r: ProposalRow) => (r.problems.error ?? 0) + (r.problems.warning ?? 0);

  return (
    <div class="jr-score jr-props" data-journey-proposals>
      <p class="jr-score-headline">
        <Show when={rows().length} fallback={<>This map has no proposals yet.</>}>
          {plural(rows().filter((r) => r.id !== "all").length, "proposal")} for {props.map.title}, each read against today on its own.
        </Show>
      </p>
      <p class="jr-muted jr-small">
        A proposal is one file in <code>{props.map.proposal_folder}/</code>: the screens and moves it adds and a path for each scenario it changes (
        <code>docs/journeys/README.md</code> › Proposals). Lifts are against the best path today; cost counts every new screen a proposal's paths need,
        including those of a proposal it uses. Pick a row to read the map with it, a scenario to open it on the proposal's path, or a
        new screen to see it in Build.
      </p>
      <Show when={rows().length}>
        <table class="jr-score-table jr-props-table">
          <thead>
            <tr>
              <th class="jr-props-name">Proposal</th>
              <th>Closes</th>
              <th>Scenarios it lifts</th>
              <th>Builds</th>
              <th class="jr-score-num">Points</th>
              <th class="jr-score-num">Work</th>
              <th class="jr-score-num">A unit</th>
            </tr>
          </thead>
          <tbody>
            <For each={rows()}>
              {(r) => (
                <tr
                  class="jr-score-row jr-props-row"
                  classList={{ "jr-props-on": props.map.proposal === r.id, "jr-props-all": r.id === "all" }}
                  tabIndex={0}
                  onClick={() => props.onPick(r.id)}
                  onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget && (e.preventDefault(), props.onPick(r.id))}
                  data-journey-proposal-row={r.id}
                >
                  <td class="jr-props-name">
                    <span class="jr-score-title">
                      {r.title}
                      <Show when={props.map.proposal === r.id}>
                        <span class="jr-props-current"> · showing</span>
                      </Show>
                    </span>
                    <Show when={r.summary}>
                      <span class="jr-small jr-props-summary">{r.summary}</span>
                    </Show>
                    <span class="jr-muted jr-small jr-props-meta">
                      {[
                        r.file ? r.file.split("/").pop() : r.inline ? "inline in the map" : null,
                        r.uses_titles.length ? `uses ${r.uses_titles.join(", ")}` : null,
                        problemsOf(r) ? plural(problemsOf(r), "problem") : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </td>
                  <td class="jr-small jr-props-closes">
                    <Show when={r.closes.length} fallback={<span class="jr-muted">–</span>}>
                      <ul class="jr-props-list">
                        <For each={r.closes.slice(0, 4)}>{(g) => <li>{g}</li>}</For>
                      </ul>
                      <Show when={r.closes.length > 4}>
                        <span class="jr-muted" title={r.closes.slice(4).join("\n")}>+{r.closes.length - 4} more</span>
                      </Show>
                    </Show>
                  </td>
                  <td class="jr-small jr-props-scen">
                    <span class="tabular-nums">
                      {r.lifted} of {plural(r.covered, "scenario")}
                    </span>
                    <span class="jr-props-chips">
                      <For each={r.scenarios}>
                        {(s) => (
                          <button
                            type="button"
                            class="jr-props-chip tabular-nums"
                            onClick={(e) => (e.stopPropagation(), props.onScenario(r.id, s.scenario, s.path))}
                            onKeyDown={(e) => e.stopPropagation()}
                            title={`${scenTitle(s.scenario)}: ${oddsText(s.today, s.today_outcome)} today → ${oddsText(s.proposed, s.proposed_outcome)} with this proposal`}
                            data-journey-proposal-scenario={`${r.id}:${s.scenario}`}
                          >
                            <span class="jr-scen-num">{scenNo().get(s.scenario)}</span>
                            <span class="jr-scen-id">{s.scenario}</span>
                            <span class={`jr-odds jr-odds-${resultTone(s.proposed, s.proposed_outcome)}`}>{oddsText(s.proposed, s.proposed_outcome)}</span>
                            <span classList={{ "jr-verdict-worse": (s.lift ?? 0) <= 0, "jr-props-lift": (s.lift ?? 0) > 0 }}>{signed(s.lift)}</span>
                          </button>
                        )}
                      </For>
                    </span>
                    <For each={r.power ?? []}>
                      {(s) => (
                        <button
                          type="button"
                          class="jr-props-chip tabular-nums"
                          onClick={(e) => (e.stopPropagation(), props.onScenario(r.id, s.scenario, s.path))}
                          onKeyDown={(e) => e.stopPropagation()}
                          title={`Power user, ${scenTitle(s.scenario)}: ${s.text}`}
                          data-journey-proposal-power={`${r.id}:${s.scenario}`}
                        >
                          <span class="jr-scen-num">{scenNo().get(s.scenario)}</span> better for a power user
                        </button>
                      )}
                    </For>
                  </td>
                  <td class="jr-small jr-props-screens">
                    <Show when={r.surfaces.length || r.work?.length} fallback={<span class="jr-muted">–</span>}>
                      <For each={r.surfaces}>
                        {(s) => (
                          <button
                            type="button"
                            class="jr-props-screen"
                            onClick={(e) => (e.stopPropagation(), props.onBuild(r.id, s.id))}
                            onKeyDown={(e) => e.stopPropagation()}
                            title={`Open Build for ${r.title} with ${s.title} selected`}
                            data-journey-proposal-screen={`${r.id}:${s.id}`}
                          >
                            <span class="jr-need-new">{s.title}</span>
                            <span class="jr-muted"> {s.effort?.size ?? "size?"}</span>
                          </button>
                        )}
                      </For>
                      <For each={(r.work ?? []).filter((w) => w.own)}>
                        {(w) => (
                          <span class="jr-props-screen" data-journey-proposal-work={`${r.id}:${w.id}`} title="Work that adds no screen">
                            {w.title}
                            <span class="jr-muted"> {w.effort?.size ?? "size?"}</span>
                          </span>
                        )}
                      </For>
                    </Show>
                  </td>
                  <td class="jr-score-num">
                    <b class="tabular-nums">+{Math.round(r.points)}</b>
                  </td>
                  <td class="jr-score-num tabular-nums">
                    <Show when={!r.unsized.length} fallback={<span class="jr-build-nosize" title={`No size: ${r.unsized.join(", ")}`}>size?</span>}>
                      {plural(r.units, "unit")}
                    </Show>
                  </td>
                  <td class="jr-score-num tabular-nums">
                    <Show when={r.value != null} fallback={<span class="jr-muted">–</span>}>
                      <b>{fmt(r.value!)}</b>
                    </Show>
                  </td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </Show>
    </div>
  );
}
