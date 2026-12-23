import { For, Show, createMemo } from "solid-js";
import { actionText, type ControlCell, type JourneyMap, type Viewport } from "./model";

// Controls (`jmode=controls`): one gesture on one object, across every pane that shows the object, view by view. A
// person who learned a gesture in one pane tries it in the next, so a row that changes its answer, goes dead, or was
// never tried reads straight across. The server lays the grid out (services/journeys_controls.py); nothing is judged
// here. A cell opens its finding (`jfind`), or the state it happens in (`jstate`).

// Past this many columns a cell is too narrow for a sentence, so each gesture lists its results and their panes instead.
const MAX_COLUMNS = 8;

export default function JourneyControls(props: {
  map: JourneyMap;
  state: string | null;
  finding: string | null;
  onState: (id: string | null) => void;
  onFinding: (id: string | null) => void;
}) {
  const v = () => props.map.viewport!;
  const c = () => v().controls;
  const name = (id: string | null) => (id ? props.map.surfaces.find((s) => s.id === id)?.title ?? id : "Any screen");
  const actions = createMemo(() => new Map(v().actions.map((a) => [a.id, a])));
  // The open findings a cell stands on, first the one that is picked, so a cell in two keeps the selection.
  const findings = (cell: Pick<ControlCell, "actions">) => v().findings.filter((f) => !f.meant && f.actions.some((a) => cell.actions.includes(a)));
  const open = (cell: Pick<ControlCell, "actions">) => {
    const all = findings(cell);
    const i = all.findIndex((f) => f.id === props.finding);
    // A second click on a cell with several findings goes to its next one.
    if (all.length) return props.onFinding(all[(i + 1) % all.length].id);
    props.onState(actions().get(cell.actions[0])!.states[0]);
  };
  const lit = (cell: Pick<ControlCell, "actions">) => findings(cell).some((f) => f.id === props.finding);
  const objects = createMemo(() => {
    const out: { object: string | null; rows: Viewport["controls"]["rows"] }[] = [];
    for (const r of c().rows) {
      const last = out[out.length - 1];
      if (last?.object === r.object) last.rows.push(r);
      else out.push({ object: r.object, rows: [r] });
    }
    return out;
  });
  const wide = () => c().views.reduce((n, x) => n + x.surfaces.length, 0) > MAX_COLUMNS;
  const starts = (view: string, on: string | null) => c().views.find((x) => x.id === view)?.surfaces[0] === on;
  const stateNames = (ids: string[]) => ids.map((s) => v().states.find((x) => x.id === s)?.title ?? s).join(", ");
  const hint = (cell: ControlCell) =>
    [
      ...findings(cell).map((f) => f.text),
      cell.silent.length ? `Not said in ${stateNames(cell.silent)}` : null,
    ].filter(Boolean).join("\n") || undefined;

  // The same rows by result: what a gesture does, then every pane where it does that. Two lines are two results.
  const Answers = () => (
    <table class="jr-controls-answers" data-journey-answers="">
      <thead>
        <tr>
          <th class="jr-controls-object">Object</th>
          <th class="jr-controls-do">Gesture</th>
          <th class="jr-controls-does">What it does</th>
          <th>In</th>
        </tr>
      </thead>
      <For each={objects()}>
        {(o) => (
          <tbody>
            <For each={o.rows.flatMap((r) => r.answers.map((a, i) => ({ r, a, first: i === 0 })))}>
              {(x, i) => (
                <tr classList={{ "jr-answer-first": x.first }} data-journey-answer={`${x.r.object}:${x.r.do}:${x.a.kind}`}>
                  <Show when={i() === 0}>
                    <th rowSpan={o.rows.reduce((n, r) => n + r.answers.length, 0)} class="jr-controls-object">{o.object}</th>
                  </Show>
                  <th class="jr-controls-do">{x.first ? x.r.do : ""}</th>
                  <td>
                    <Show when={x.a.kind !== "untried"} fallback={<span class="jr-cell-untried" title="Try it in the app and add what it does." data-journey-untried="">? not tried</span>}>
                      <button
                        type="button"
                        class="jr-cell"
                        classList={{ "jr-cell-found": findings(x.a).length > 0, "jr-cell-dead": x.a.kind === "dead", "jr-cell-on": lit(x.a) }}
                        title={[...findings(x.a).map((f) => f.text), ...x.a.silent.map((s) => `${name(s.in)}: not said in ${stateNames(s.states)}`)].join("\n") || undefined}
                        onClick={() => open(x.a)}
                      >
                        {x.a.does}
                      </button>
                    </Show>
                  </td>
                  <td class="jr-answer-places">{x.a.places.join(", ")}</td>
                </tr>
              )}
            </For>
          </tbody>
        )}
      </For>
    </table>
  );

  return (
    <div class="jr-controls" data-journey-controls="ready">
      <Show when={c().rows.length} fallback={<p class="jr-muted jr-controls-empty">No object on this map has two gestures or shows in two panes, so there is nothing to compare.</p>}>
        <Show when={!wide()} fallback={<Answers />}>
        <table>
          <thead>
            <tr>
              <th rowSpan={2} class="jr-controls-object">Object</th>
              <th rowSpan={2} class="jr-controls-do">Gesture</th>
              <For each={c().views}>{(x) => <th colSpan={x.surfaces.length} class="jr-controls-view">{x.title}</th>}</For>
            </tr>
            <tr>
              <For each={c().views}>
                {(x) => <For each={x.surfaces}>{(on, i) => <th classList={{ "jr-controls-first": i() === 0 }}>{name(on) === x.title ? "Main view" : name(on)}</th>}</For>}
              </For>
            </tr>
          </thead>
          <For each={objects()}>
            {(o) => (
              <tbody>
                <For each={o.rows}>
                  {(r, i) => (
                    <tr data-journey-control={`${r.object}:${r.do}`}>
                      <Show when={i() === 0}>
                        <th rowSpan={o.rows.length} class="jr-controls-object">{o.object}</th>
                      </Show>
                      <th class="jr-controls-do">{r.do}</th>
                      <For each={r.cells}>
                        {(cell) => (
                          <td classList={{ "jr-controls-first": starts(cell.view, cell.in) }}>
                            <Show
                              when={cell.actions.length}
                              fallback={
                                <Show when={cell.untried}>
                                  <span class="jr-cell-untried" title={`Not tried: ${r.do} on ${r.object} here. Try it in the app and add what it does.`} data-journey-untried="">
                                    ?
                                  </span>
                                </Show>
                              }
                            >
                              <button
                                type="button"
                                class="jr-cell"
                                classList={{ "jr-cell-found": findings(cell).length > 0, "jr-cell-dead": !cell.does.length, "jr-cell-on": lit(cell) }}
                                title={hint(cell)}
                                onClick={() => open(cell)}
                                data-journey-cell={`${cell.view}:${cell.in}`}
                              >
                                {[...cell.does, ...(cell.dead ? ["nothing"] : [])].join(" / ")}
                              </button>
                            </Show>
                          </td>
                        )}
                      </For>
                    </tr>
                  )}
                </For>
              </tbody>
            )}
          </For>
        </table>
        </Show>
        <p class="jr-controls-key">
          <span class="jr-cell jr-cell-found">tinted</span> in a finding, click to read it
          <span class="jr-cell-untried">?</span> {c().untried.length ? `not tried yet, ${c().untried.length} to try in the app` : "not tried yet: none"}
          <Show when={!wide()}>
            <span class="jr-muted">an empty cell: the pane does not show the object</span>
          </Show>
        </p>
      </Show>
      {/* What has nothing beside it to compare: buttons, keys, and what an overlay offers. */}
      <Show when={c().single.length}>
        <table class="jr-controls-single">
          <thead>
            <tr>
              <th class="jr-controls-where">Buttons and keys</th>
              <th>Action</th>
              <th>What it does</th>
              <th>Way back</th>
            </tr>
          </thead>
          <tbody>
            <For each={c().single.map((id) => actions().get(id)!)}>
              {(a, i) => {
                const cell = { actions: [a.id] };
                const above = () => actions().get(c().single[i() - 1]);
                return (
                  <tr data-journey-single={a.id}>
                    <td>{above() && above()!.in === a.in ? "" : name(a.in)}</td>
                    <td>{actionText(a)}</td>
                    <td>
                      <button type="button" class="jr-cell" classList={{ "jr-cell-found": findings(cell).length > 0, "jr-cell-dead": a.dead, "jr-cell-on": lit(cell) }} title={findings(cell).map((f) => f.text).join("\n") || undefined} onClick={() => open(cell)}>
                        {a.does}
                      </button>
                    </td>
                    <td class="jr-muted">{a.back === null ? "not said" : a.back === false ? "none" : a.back === true ? "yes" : a.back}</td>
                  </tr>
                );
              }}
            </For>
          </tbody>
        </table>
      </Show>
    </div>
  );
}
