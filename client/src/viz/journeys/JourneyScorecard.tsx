import { For, Show, createMemo, createSignal, onCleanup } from "solid-js";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-solid";
import StepMarks, { Mark } from "./StepMarks";
import PathCard from "./PathCard";
import { oddsText, resultTone, unscoredText, type JourneyMap, type Step } from "./model";

// A map with scenarios opens here: one row per scenario, numbered in map order with its ID, with the best path of
// each kind (click, agent, and the selected proposal's) and, on one 0-100% scale, how far a power user and the
// proposal get past a regular user today; then the lift, the decision, and the step where clicking loses the most. Every column sorts. A row opens its scenario. What the proposal needs built
// is its own view (Build). Computed on the server (services/journeys_digest.py), the numbers `srcly journeys show`
// prints.

type Facts = JourneyMap["analysis"]["scenarios"][number];
const DECISION_RANK = { build: 4, weak: 3, power: 2, no: 1, unknown: 0 } as const;

export default function JourneyScorecard(props: { map: JourneyMap; onScenario: (id: string) => void; onSurface: (id: string) => void }) {
  const a = () => props.map.analysis;
  // A map with no proposals has nothing to put under Proposed, Lift or Decision, whichever way it is read.
  const proposes = () => props.map.proposals.length > 0 || !!a()?.scenarios.some((s) => s.best_proposed);
  const kinds = createMemo(() => [...props.map.modalities.filter((k) => k !== "proposed"), ...(proposes() ? ["proposed"] : [])]);
  const title = (id?: string) => props.map.surfaces.find((s) => s.id === id)?.title ?? id ?? "";
  // Each kind's best scored path, as the server picked it (its first path when none is scored).
  const best = (s: Facts, kind: string) => s.paths.find((p) => p.id === s.best_by_kind[kind]) ?? null;
  // The kind's other paths that have no odds yet: the best above is the best scored, not the best of all.
  const unscored = (s: Facts, kind: string) => s.paths.filter((p) => p.kind === kind && p.id !== s.best_by_kind[kind] && s.unscored.includes(p.id));
  // A step is proposed when it needs something built (`adds`) or stands on a proposed screen.
  const isProposedStep = (st: Step) => !!st.adds || props.map.surfaces.find((x) => x.id === st.at)?.status === "proposed";
  const scen = (id: string) => props.map.scenarios.find((s) => s.id === id);
  const number = createMemo(() => new Map(props.map.scenarios.map((s, i) => [s.id, i + 1])));
  // Where the click path stops people: the step that makes it impossible or wrong, else its biggest drop.
  const dropOf = (s: Facts) => {
    const p = s.paths.find((x) => x.id === s.best_click);
    if (p?.outcome && p.hardest) return { step: p.hardest.step, at: p.hardest.at, lost: null, outcome: p.outcome };
    return p?.biggest_loss ? { ...p.biggest_loss, outcome: null } : null;
  };
  // Read with All, each scenario walks the best proposal's path: name which proposal that is under its cell.
  const viaProposal = (s: Facts) => {
    if (props.map.proposal !== "all") return null;
    const pid = scen(s.id)?.paths.find((p) => p.id === s.best_proposed)?.proposal;
    return pid ? props.map.proposals.find((r) => r.id === pid)?.title ?? null : null;
  };
  // ↑/↓ move between rows (the focused row is the highlighted one), Enter opens it.
  const rowKeys = (e: KeyboardEvent & { currentTarget: HTMLTableRowElement }, id: string) => {
    if (e.key === "Enter" || e.key === " ") return (e.preventDefault(), props.onScenario(id));
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const next = (e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling) as HTMLElement | null;
    if (next) (e.preventDefault(), next.focus());
  };
  const proposalName = () => {
    const sel = props.map.proposal;
    if (sel === "today") return "Proposed";
    if (sel === "all") return "All proposals";
    return props.map.proposals.find((r) => r.id === sel)?.title ?? "Proposed";
  };

  // A result cell's path card opens after a short rest (a pointer passing over the table opens nothing) and closes
  // as the pointer leaves. It is an overlay: nothing in the table moves.
  const [peek, setPeek] = createSignal<{ el: HTMLElement; s: Facts; k: string } | null>(null);
  let peekTimer: number | undefined;
  const peekIn = (el: HTMLElement, s: Facts, k: string) => {
    clearTimeout(peekTimer);
    peekTimer = window.setTimeout(() => setPeek({ el, s, k }), peek() ? 0 : 350);
  };
  const peekOut = () => {
    clearTimeout(peekTimer);
    setPeek(null);
  };
  onCleanup(() => clearTimeout(peekTimer));

  // Sort by any column: click its head; again to flip; a third time back to map order. Numbers sort worst first on
  // the first click (low odds and small lifts are what a reader acts on); names sort A to Z. Ties keep map order.
  type Key = string;
  const [sort, setSort] = createSignal<{ key: Key; dir: 1 | -1 } | null>(null);
  const by = (k: Key) =>
    setSort((s) => (s?.key !== k ? { key: k, dir: 1 } : s.dir === 1 ? { key: k, dir: -1 } : null));
  const value = (s: Facts, key: Key): number | string => {
    if (key === "title") return s.title.toLowerCase();
    if (key === "scale") return gap(s) ? -gap(s)!.points : 9;
    if (key === "lift") return s.lift ?? -9;
    if (key === "decision") return s.decision ? DECISION_RANK[s.decision.verdict] : -1;
    if (key === "drop") return title(dropOf(s)?.at).toLowerCase() || "~";
    if (key.startsWith("kind:")) return best(s, key.slice(5))?.odds ?? -9;
    return 0;
  };
  const rows = createMemo(() => {
    const list = [...(a()?.scenarios ?? [])];
    const s = sort();
    if (!s) return list;
    return list.sort((x, y) => {
      const vx = value(x, s.key);
      const vy = value(y, s.key);
      const c = typeof vx === "string" ? String(vx).localeCompare(String(vy)) : (vx as number) - (vy as number);
      return c * s.dir || (number().get(x.id) ?? 0) - (number().get(y.id) ?? 0);
    });
  });
  const pathOf = (s: Facts, id: string | null | undefined) => s.paths.find((p) => p.id === id) ?? null;
  /** What each walk reaches on the shared scale: a regular user and a power user, today and proposed. */
  const walks = (s: Facts) =>
    ([
      { who: "Regular user today", cls: "", p: pathOf(s, s.best_today) },
      { who: "Power user today", cls: "jr-walk-power", p: pathOf(s, s.power?.today) },
      { who: "Regular user, proposed", cls: "jr-walk-new", p: pathOf(s, s.best_proposed) },
      { who: "Power user, proposed", cls: "jr-walk-new jr-walk-power", p: pathOf(s, s.power?.proposed) },
    ] as const).flatMap((w) => (w.p && (w.p.odds != null || w.p.outcome) ? [{ ...w, p: w.p, at: w.p.outcome ? 0 : w.p.odds! }] : []));
  const gap = (s: Facts) => {
    const today = pathOf(s, s.best_today);
    const power = pathOf(s, s.power?.today);
    if (!today || power?.odds == null) return null;
    return { points: Math.round((power.odds - (today.odds ?? 0)) * 100), odds: power.odds, saved: today.steps - power.steps };
  };
  const gapText = (g: { odds: number; saved: number }) =>
    `${Math.round(g.odds * 100)}%, ${g.saved ? `${Math.abs(g.saved)} step${Math.abs(g.saved) === 1 ? "" : "s"} ${g.saved > 0 ? "fewer" : "more"}` : "same steps"}`;
  const verdictWord = { build: "Worth building", weak: "Small gain", power: "For power users", no: "Not on its own", unknown: "–" } as const;

  // A sortable head: the arrow keeps its room whether it shows or not, so sorting never widens a column.
  const Head = (p: { k: Key; label: string; class?: string; title?: string }) => {
    const on = () => sort()?.key === p.k;
    return (
      <th class={p.class} aria-sort={on() ? (sort()!.dir === 1 ? "ascending" : "descending") : "none"}>
        <button type="button" class="jr-score-sort" classList={{ "jr-score-sort-on": on() }} onClick={() => by(p.k)} title={p.title ?? `Sort by ${p.label.toLowerCase()}`} data-journey-sort={p.k}>
          <span class="jr-score-label">{p.label}</span>
          <span class="jr-score-mark" aria-hidden="true">
            <Show when={on()} fallback={<ArrowUpDown size={11} />}>
              <Show when={sort()!.dir === 1} fallback={<ArrowDown size={11} />}>
                <ArrowUp size={11} />
              </Show>
            </Show>
          </span>
        </button>
      </th>
    );
  };

  return (
    <div class="jr-score" data-journey-scorecard>
      <Show when={a()?.headline}>
        <p class="jr-score-headline">{a()!.headline}</p>
      </Show>
      <p class="jr-muted jr-small">
        Each cell is the best path of that kind: the share of read-in people who get there (the author's estimates per step, multiplied) · its steps. The shaded cell is the best way
        today<Show when={proposes()}>, which the lift is measured from. <b class="jr-score-proposal">{proposalName()}</b> is the proposal picked in the toolbar</Show>. Rest on a result to see its path step by step.
      </p>
      <p class="jr-score-key jr-muted jr-small" data-journey-score-key>
        <span><i class="jr-walk" /> regular user</span>
        <Show when={a()?.scenarios.some((s) => s.power)}><span><i class="jr-walk jr-walk-power" /> power user</span></Show>
        <Show when={proposes()}><span><i class="jr-walk jr-walk-new" /> proposed</span></Show>
        <span><Mark kind="step" /> step</span>
        <span><Mark kind="proposed" /> proposed step</span>
        <span><Mark kind="loss" /> largest drop</span>
        <span><Mark kind="fail" /> not possible or wrong result</span>
        <span><Mark kind="unscored" /> no estimate</span>
        <span><Mark kind="check" /> checkpoint</span>
      </p>
      <table class="jr-score-table" data-journey-sorted={sort() ? `${sort()!.key}:${sort()!.dir}` : ""}>
        <thead>
          <tr>
            <Head k="title" label="Scenario" class="jr-score-name" />
            <Head k="scale" label="Gets there, 0–100%" class="jr-score-scale" title="Sort by how much further a power user gets" />
            <For each={kinds()}>
              {(k) => <Head k={`kind:${k}`} label={k === "proposed" ? proposalName() : k[0].toUpperCase() + k.slice(1)} class={k === "proposed" ? "jr-score-num jr-score-path jr-score-propcol" : "jr-score-num jr-score-path"} />}
            </For>
            <Show when={proposes()}>
            <Head k="lift" label="Lift" class="jr-score-num jr-score-lift" title="Sort by lift: the proposal's odds minus the best today, in points" />
            <Head k="decision" label="Decision" class="jr-score-verdict" />
            </Show>
            <Head k="drop" label="Where clicking loses most" class="jr-score-drop" />
          </tr>
        </thead>
        <tbody>
          <For each={rows()}>
            {(s) => (
              <tr
                class="jr-score-row"
                tabIndex={0}
                onClick={() => props.onScenario(s.id)}
                onKeyDown={(e) => rowKeys(e, s.id)}
                data-journey-score-row={s.id}
              >
                <td class="jr-score-name">
                  <span class="jr-score-title">
                    <span class="jr-scen-num">{number().get(s.id)}</span> {s.title}
                  </span>
                  <span class="jr-muted jr-small jr-score-q">
                    <Show when={scen(s.id)?.question}>{scen(s.id)!.question} · </Show>
                    <span class="jr-scen-id">{s.id}</span>
                  </span>
                </td>
                <td class="jr-score-scale" data-journey-scale={s.id}>
                  <span class="jr-scale" role="img" aria-label={walks(s).map((w) => `${w.who}: ${oddsText(w.p.odds, w.p.outcome)} in ${w.p.steps} steps`).join("; ") || "No estimates"}>
                    <Show when={walks(s).length > 1}>
                      <i class="jr-scale-span" style={{ left: `${Math.min(...walks(s).map((w) => w.at)) * 100}%`, right: `${100 - Math.max(...walks(s).map((w) => w.at)) * 100}%` }} />
                    </Show>
                    <For each={walks(s)}>{(w) => <i class={`jr-walk ${w.cls}`} style={{ left: `${w.at * 100}%` }} title={`${w.who}: ${oddsText(w.p.odds, w.p.outcome)} in ${w.p.steps} steps`} />}</For>
                  </span>
                  <Show when={gap(s)}>
                    {(g) => <span class="jr-score-gap">{g().points ? "Power" : "Both"} {gapText(g())}</span>}
                  </Show>
                </td>
                <For each={kinds()}>
                  {(k) => {
                    const p = () => best(s, k);
                    const others = () => unscored(s, k);
                    return (
                      <td
                        class="jr-score-num jr-score-path"
                        classList={{ "jr-score-best": k !== "proposed" && !!p() && p()!.id === s.best_today, "jr-score-peek": peek()?.s.id === s.id && peek()?.k === k }}
                        onPointerEnter={(e) => p() && peekIn(e.currentTarget, s, k)}
                        onPointerLeave={peekOut}
                        data-journey-score-cell={k}
                      >
                        <Show when={p()} fallback={<span class="jr-muted">–</span>}>
                          <b
                            class={`jr-odds jr-odds-${resultTone(p()!.odds, p()!.outcome)}`}
                            data-journey-outcome={p()!.outcome ?? undefined}
                            title={p()!.unscored_steps.length ? `${p()!.name}: ${unscoredText(p()!.unscored_steps)}` : undefined}
                          >
                            {oddsText(p()!.odds, p()!.outcome, p()!.unscored_steps)}
                          </b>
                          <span class="jr-muted jr-small"> · {p()!.steps}</span>
                          <StepMarks facts={p()!} steps={scen(s.id)?.paths.find((x) => x.id === p()!.id)?.steps} isProposed={isProposedStep} />
                          <Show when={others().length}>
                            <span
                              class="jr-score-via jr-muted"
                              data-journey-score-unscored={others().map((o) => o.id).join(",")}
                              title={others().map((o) => `${o.name}: ${unscoredText(o.unscored_steps)}`).join("\n")}
                            >
                              + {others().length} unscored
                            </span>
                          </Show>
                          <Show when={k === "proposed" && viaProposal(s)}>
                            <span class="jr-score-via jr-muted" data-journey-score-via={s.id}>{viaProposal(s)}</span>
                          </Show>
                        </Show>
                      </td>
                    );
                  }}
                </For>
                <Show when={proposes()}>
                <td class="jr-score-num">
                  <Show when={s.lift != null} fallback={<span class="jr-muted">–</span>}>
                    <span classList={{ "jr-verdict-worse": s.lift! <= 0 }}>
                      {s.lift! > 0 ? "+" : s.lift! < 0 ? "−" : "±"}
                      {Math.abs(Math.round(s.lift! * 100))}
                    </span>
                  </Show>
                </td>
                <td class="jr-score-verdict">
                  <Show when={s.decision} fallback={<span class="jr-muted">–</span>}>
                    {(d) => <span class={`jr-decision jr-decision-${d().verdict}`}>{verdictWord[d().verdict]}</span>}
                  </Show>
                </td>
                </Show>
                {/* The click path's biggest drop: the screen the proposal has to fix, which differs per scenario
                    (chat's drop is nearly always its answer page, so it would say the same thing on every row). */}
                <td class="jr-small jr-score-drop">
                  <Show when={dropOf(s)} fallback={<span class="jr-muted">–</span>}>
                    {(l) => (
                      <>
                        <span class="jr-muted tabular-nums">step {l().step}</span> {title(l().at)}
                        <Show when={l().outcome} fallback={<span class="jr-muted tabular-nums"> · {Math.round((l().lost ?? 0) * 100)} of 100</span>}>
                          <span class="jr-odds-break"> · {oddsText(0, l().outcome)}</span>
                        </Show>
                      </>
                    )}
                  </Show>
                </td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
      <Show when={peek()}>
        {(pk) => {
          const f = () => best(pk().s, pk().k)!;
          return (
            <PathCard
              anchor={pk().el}
              scenario={pk().s.title}
              facts={f()}
              steps={scen(pk().s.id)?.paths.find((x) => x.id === f().id)?.steps}
              via={pk().k === "proposed" ? viaProposal(pk().s) : null}
              title={title}
              isProposed={isProposedStep}
            />
          );
        }}
      </Show>
    </div>
  );
}
