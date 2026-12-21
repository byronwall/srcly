import { For, Show, createMemo } from "solid-js";
import { type Footprint, type JourneyMap, type Scenario } from "./model";

// Build: what the selected proposal needs built, its own view beside Scenarios and Graph. The new screens ranked by
// points per unit of work once every one has an effort size (by points until then), then the changes its paths make
// to today's screens. A row selects its screen, so the rail shows it; nothing else on the page lights up on hover.
// A scenario ID in a row opens that scenario at the step that needs the screen. With a scenario open, the rows it
// needs are tinted and counted under the headline. Computed on the server (services/journeys_digest.py), the same numbers `srcly journeys show` prints.

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const fmtValue = (v: number) => (v >= 10 ? String(Math.round(v)) : v.toFixed(1).replace(/\.0$/, ""));
const fmtLoc = (v: number | null) => (v == null ? "LOC not measured" : `${v.toLocaleString("en-US")} LOC`);
// A footprint in one phrase: code files, LOC, tests and capabilities (services/journeys_digest.py measured_text says the same).
const footprintText = (f: Footprint) =>
  `${plural(f.files, "code file")} · ${fmtLoc(f.loc)} · ${plural(f.tests, "test file")} · ${f.capabilities.length}${f.capability_count != null ? ` of ${f.capability_count}` : ""} capabilities`;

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
  // The footprint the headline states: its own, then with the proposals it uses; with what it uses alone when it names no code itself.
  const measured = () => row()?.measured?.own ?? row()?.measured?.with_uses ?? null;
  const reaches = () => row()?.measured?.own ?? null;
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
  // One new screen's row; inside a page, `part` indents it and `self` names the page's own row.
  const BuildRow = (b: Build, part = false, self = false) => (
    <div
      role="button"
      tabIndex={0}
      class="jr-build-row"
      data-journey-build-part={part ? "yes" : undefined}
      classList={{ "jr-build-on": props.selected === b.surface, "jr-build-for": forOpen(b.scenarios), "jr-build-part": part }}
      onClick={() => props.onSurface(b.surface)}
      onKeyDown={(e) => rowKeys(e, b.surface)}
      data-journey-build={b.surface}
    >
      <span class="jr-build-title">
        {self ? <span class="jr-build-self">the page itself</span> : b.title}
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
  );
  // The build list with each page's rows rolled up under it, where its best row ranks.
  const items = createMemo(() => {
    const pages = new Map((a().pages ?? []).map((p) => [p.surface, p]));
    const rows = new Map(a().build.map((b) => [b.surface, b]));
    const out: ({ page: NonNullable<JourneyMap["analysis"]["pages"]>[number]; rows: Build[] } | { row: Build })[] = [];
    const done = new Set<string>();
    for (const b of a().build) {
      const top = b.page ?? b.surface;
      const p = pages.get(top);
      if (!p) out.push({ row: b });
      else if (!done.has(top)) {
        done.add(top);
        out.push({ page: p, rows: p.rows.map((id) => rows.get(id)!).filter(Boolean) });
      }
    }
    return out;
  });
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
          <Show when={row()?.work?.length}>
            {" "}
            and {plural(row()!.work!.length, "work item")} (
            <span data-journey-build-work>{row()!.work!.map((w) => `${w.title} ${w.effort?.size ?? "size?"}`).join(", ")}</span>)
          </Show>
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
              ? `Stands on ${row()!.uses_titles.join(" and ")}: build ${row()!.uses_titles.length === 1 ? "it" : "them"} first; ${row()!.uses_titles.length === 1 ? "its" : "their"} screens and work count in the cost.`
              : "Stands on today's screens alone."}
        </p>
        {/* One line always: the code it reaches, measured from its touches and concepts, beside the guessed sizes above. */}
        <p class="jr-small jr-build-measured" data-journey-build-measured={measured() ? "yes" : "no"}>
          <Show
            when={measured()}
            fallback={
              <span class="jr-muted">
                Not measured: name the code it changes with <code>touches: [capability]</code> or <code>concepts: [file::symbol]</code> in its file.
              </span>
            }
          >
            {(f) => (
              <>
                <b>Measured</b>
                <Show when={!reaches()}> with what it uses</Show>: <span class="tabular-nums">{footprintText(f())}</span>
                <Show when={reaches() && row()?.measured?.with_uses}>
                  {(w) => (
                    <span class="tabular-nums">
                      {" "}
                      · with what it uses {footprintText(w())}
                    </span>
                  )}
                </Show>
                <Show when={f().binder && f().binder !== "checker"}>
                  <span class="jr-muted"> · references by name only ({f().binder_reason ?? "no checker"})</span>
                </Show>
              </>
            )}
          </Show>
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
          <p class="jr-muted jr-small">
            Each proposal after the proposals it uses. Its own screens' size, then the running total (S is 1 unit, M 2, L 4, XL 8). Last, the code files its{" "}
            <code>touches</code> and <code>concepts</code> reach, measured, and the files every step so far reaches together.
          </p>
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
                        <span class="jr-warn" data-journey-build-cycle> · in a cycle of uses</span>
                      </Show>
                      <Show when={b.blocked_by?.length}>
                        <span class="jr-warn" data-journey-build-blocked> · waits on the cycle of {b.blocked_by.map(proposalTitle).join(", ")}</span>
                      </Show>
                    </span>
                    <span class="jr-build-size tabular-nums">{[...b.screens, ...(b.work ?? [])].map((x) => x.size ?? "?").join("+") || "–"}</span>
                    <span class="tabular-nums">
                      {plural(b.units, "unit")} <span class="jr-muted">· {b.total_units} in all</span>
                    </span>
                    <span class="jr-muted tabular-nums">+{Math.round(b.points)} points</span>
                    <span class="tabular-nums jr-build-reach" data-journey-build-reach={b.measured ? b.measured.files : ""}>
                      <Show when={b.measured} fallback={<span class="jr-muted">–</span>}>
                        {(f) => <>{plural(f().files, "file")} · {fmtLoc(f().loc)}</>}
                      </Show>
                      <Show when={b.reached_files !== null}>
                        <span class="jr-muted">
                          {" "}
                          · {b.reached_files} in all{b.reached_unmeasured ? `, ${b.reached_unmeasured} not measured` : ""}
                        </span>
                      </Show>
                    </span>
                  </button>
                </li>
              )}
            </For>
          </ol>
        </Show>
        {/* What its own touches and concepts reach, one row each: the measured size beside the guessed one. */}
        <Show when={props.map.proposal !== "all" && reaches()}>
          {(f) => (
            <>
              <h3 class="jr-score-h">Code it changes</h3>
              <p class="jr-muted jr-small">
                Measured from its <code>touches</code> (the files a capability and its children claim) and <code>concepts</code> (a declaration and every file that references it). LOC is whole files.
              </p>
              <ol class="jr-build" data-journey-build-code>
                <For each={[...f().concepts.map((c) => ({ name: c.query, kind: "concept", ...c })), ...f().touches.map((t) => ({ name: t.id, kind: "capability", ...t }))]}>
                  {(c) => (
                    <li class="jr-build-row jr-build-code" data-journey-build-concept={c.name}>
                      <span class="jr-build-title jr-build-title-today jr-build-code-name" title={c.name}>
                        {c.name}
                      </span>
                      <span class="jr-muted">{c.kind}</span>
                      <Show when={c.found} fallback={<span class="jr-warn">not found</span>}>
                        <span class="tabular-nums">
                          {plural(c.files, "file")} · {fmtLoc(c.loc)}
                        </span>
                      </Show>
                    </li>
                  )}
                </For>
              </ol>
              <p class="jr-muted jr-small jr-build-caps" data-journey-build-caps>
                Capabilities: {f().capabilities.join(", ") || "none claims these files"}
              </p>
            </>
          )}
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
            <For each={items()}>
              {(it) =>
                "row" in it ? (
                  <li>{BuildRow(it.row)}</li>
                ) : (
                  <li class="jr-build-page" data-journey-build-page={it.page.surface}>
                    <div
                      role="button"
                      tabIndex={0}
                      class="jr-build-row jr-build-page-head"
                      classList={{ "jr-build-on": props.selected === it.page.surface, "jr-build-for": it.rows.some((b) => forOpen(b.scenarios)) }}
                      onClick={() => props.onSurface(it.page.surface)}
                      onKeyDown={(e) => rowKeys(e, it.page.surface)}
                    >
                      <span class="jr-build-title">
                        {it.page.title} <span class="jr-muted jr-build-from">· page of {plural(it.rows.length, "screen")}</span>
                      </span>
                      <span class="jr-build-lift tabular-nums">
                        <span>{byValue() && it.page.value != null ? `${fmtValue(it.page.value)} a unit` : `+${Math.round(it.page.lift * 100)}`}</span>
                      </span>
                      <span class="jr-build-size tabular-nums" data-journey-page-units={it.page.units}>
                        <Show when={!it.page.unsized.length} fallback={<span class="jr-build-nosize">{it.page.units} units so far</span>}>
                          <Show when={byValue()} fallback={<span>{it.page.units} units</span>}>
                            <span class="jr-muted">+{Math.round(it.page.lift * 100)} for</span> <span>{it.page.units} units</span>
                          </Show>
                        </Show>
                      </span>
                      <span class="jr-muted tabular-nums">{plural(new Set(it.rows.flatMap((b) => b.scenarios)).size, "scenario")}</span>
                      <span />
                    </div>
                    <ol class="jr-build jr-build-parts">
                      <For each={it.rows}>{(b) => <li>{BuildRow(b, true, b.surface === it.page.surface)}</li>}</For>
                    </ol>
                  </li>
                )
              }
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
