import { For, Show, createEffect, createMemo, createSignal, on } from "solid-js";
import { ChevronLeft, ChevronRight } from "lucide-solid";
import { RailPanel, RailRow, RailSection } from "../../components/rail/Rail";
import JourneyOverview, { FindingRow } from "./JourneyOverview";
import { StateWindow } from "./JourneyStates";
import JourneyMove from "./JourneyMove";
import { Gesture, Letter, onWhat, ResultCells } from "./ViewportMarks";
import { ShotFigure } from "./shots";
import { FINDING_LABEL, actionText, assetUrl, type JourneyMap, type ViewAction, type ViewFinding } from "./model";
import { reading, tier } from "./viewport";

// Beside States and Controls: every window by every pane (JourneyOverview), then the changes, the ones with the most
// to lose first, each over the findings it closes on the same pane columns. Then what the map does not say and the
// routes to one result. A finding (`jfind`) opens on its screenshots, in the order it happens; j and k step
// through them. A state (`jstate`) opens on its screenshot, what each pane shows, and what the person can do there.

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
/** The changes shown before "Show N more". */
const FEW = 8;
const said = (v: string | boolean | null, none: string) => (v === null ? "not said" : v === false ? none : v === true ? "yes" : v);

export default function JourneyStatePanel(props: {
  map: JourneyMap;
  rootPath: string;
  state: string | null;
  finding: string | null;
  onState: (id: string | null) => void;
  onFinding: (id: string | null) => void;
  onOpenCite: (file: string, line?: number) => void;
  /** Beside the Controls board, which lights gestures, not windows. */
  board?: boolean;
}) {
  const v = () => props.map.viewport!;
  const r = () => reading(props.map);
  const [all, setAll] = createSignal(false);
  const [routes, setRoutes] = createSignal(false);
  const r0 = () => reading(props.map);
  const name = (id: string | null) => (id ? props.map.surfaces.find((s) => s.id === id)?.title ?? id : "Anywhere");
  const stateName = (id: string) => v().states.find((s) => s.id === id)?.title ?? id;
  const state = createMemo(() => v().states.find((s) => s.id === props.state) ?? null);
  const open = createMemo(() => v().findings.filter((f) => !f.meant));
  const meant = createMemo(() => v().findings.filter((f) => f.meant));
  const byId = (id: string) => v().findings.find((f) => f.id === id);
  const finding = createMemo(() => (state() ? null : byId(props.finding ?? "") ?? null));
  // The rail's order, which j and k follow too.
  const order = createMemo(() => r().changes.flatMap((c) => c.findings));
  const change = createMemo(() => v().changes.find((c) => c.findings.includes(finding()?.id ?? "")));
  const close = createMemo(() => (state() || finding() ? { label: "Back (Esc)", onClick: () => (state() ? props.onState(null) : props.onFinding(null)) } : undefined));
  // A new subject opens at its top, not where the last one was left.
  let top!: HTMLSpanElement;
  createEffect(on(() => [props.state, props.finding], () => {
    for (let el = top?.parentElement; el; el = el.parentElement) if (el.scrollTop > 0) return void (el.scrollTop = 0);
  }));
  const [copied, setCopied] = createSignal(false);
  createEffect(on(() => props.finding, () => setCopied(false), { defer: true }));
  const copy = (text: string) => void navigator.clipboard.writeText(text).then(() => setCopied(true));

  const Finding = (p: { f: ViewFinding; rule?: boolean }) => (
    <div class="jr-find">
      <RailRow
        title={<span class="jr-small jr-find-text">{p.f.text}</span>}
        sub={[p.rule ? FINDING_LABEL[p.f.rule] : null, p.f.meant ? `Intended: ${p.f.meant}` : null].filter(Boolean).join(" · ") || undefined}
        onClick={() => props.onFinding(p.f.id)}
        data-journey-finding={p.f.id}
      />
    </div>
  );
  const Action = (p: { a: ViewAction }) => (
    <div class="jr-state-action" data-journey-state-action={p.a.id}>
      <div>
        <b>{actionText(p.a)}</b> → {p.a.does}
      </div>
      <Show when={!p.a.dead}>
        <div class="jr-muted jr-small">
          {[`back: ${said(p.a.back, "none")}`, `hint: ${said(p.a.hint, "none")}`, p.a.uses_pick === null ? null : p.a.uses_pick ? "uses the pick" : "ignores the pick"].filter(Boolean).join(" · ")}
        </div>
      </Show>
      <Show when={p.a.results.length > 1}>
        <div class="jr-muted jr-small">
          can give {p.a.results.join(", ")} · told apart by: {said(p.a.tells, "nothing")}
        </div>
      </Show>
      <div class="jr-cites">
        <Show when={p.a.to && p.a.to !== props.state}>
          <button type="button" class="jr-at" onClick={() => props.onState(p.a.to)}>
            {stateName(p.a.to!)} →
          </button>
        </Show>
        <For each={p.a.cites.filter((c) => c.found && c.file)}>
          {(c) => (
            <button type="button" class="jr-at" onClick={() => props.onOpenCite(c.file!, c.line ?? undefined)} title={`Open ${c.cite}`}>
              {c.symbol}
            </button>
          )}
        </For>
        <Show when={p.a.stale}>
          <span class="jr-cite-missing">cited code changed</span>
        </Show>
      </div>
    </div>
  );

  const FindingDetail = (p: { f: ViewFinding }) => {
    const at = () => order().indexOf(p.f.id);
    const acts = () => v().actions.filter((a) => p.f.actions.includes(a.id));
    const results = () => r().results(r().actionsOf(p.f));
    /** Two results: the letters say it better than the sentence. */
    const lettered = () => tier(p.f.rule) === 1 && results().length > 1;
    return (
      <>
        <div>
          <div class="jr-find-nav">
            <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onFinding(null)} title="Back to every finding (Esc)" data-journey-crumb="findings">
              ‹ Every finding
            </button>
            <span class="rail-kicker vp-find-kind">Finding</span>
            <Show when={at() >= 0}>
              <button type="button" class="jr-tool jr-tool-icon" disabled={at() === 0} onClick={() => props.onFinding(order()[at() - 1])} title="Previous finding (k)" data-journey-finding-prev>
                <ChevronLeft size={13} />
              </button>
              <span class="jr-muted jr-small tabular-nums jr-find-no">{at() + 1} of {order().length}</span>
              <button type="button" class="jr-tool jr-tool-icon" disabled={at() === order().length - 1} onClick={() => props.onFinding(order()[at() + 1])} title="Next finding (j)" data-journey-finding-next>
                <ChevronRight size={13} />
              </button>
            </Show>
          </div>
          <h2 class="rail-title">{FINDING_LABEL[p.f.rule] ?? p.f.rule}</h2>
          <Show when={!lettered()} fallback={<p class="rail-prose vp-gesture-said"><Gesture do={r().actionsOf(p.f)[0].do} /> {actionText(r().actionsOf(p.f)[0])}</p>}>
            <p class="rail-prose">{p.f.text}</p>
          </Show>
          <Show when={change()} fallback={<p class="rail-prose">Intended: {p.f.meant}</p>}>
            {(c) => (
              <div class="vp-fix" data-journey-fix="">
                <p class="rail-prose">
                  <b>To fix:</b> {c().text}.{c().findings.length > 1 ? ` It closes ${c().findings.length} findings.` : ""}
                </p>
                <button type="button" class="jr-tool jr-copy" onClick={() => copy(c().brief)} data-journey-copy>
                  {copied() ? "Copied" : "Copy as a task"}
                </button>
              </div>
            )}
          </Show>
          <p class="jr-muted jr-small vp-covers" data-journey-covers="">{props.board ? `Lit on the board: ${plural(new Set(acts().map((a) => `${a.object}:${a.do}`)).size, "gesture")}. ` : ""}On {p.f.evidence.length > 1 ? "these windows, in order" : "this window"}: {p.f.evidence.map((e) => r().no.get(e.state)).join(", ")}{props.board ? "" : ", numbered on the left"}.</p>
        </div>
        <Show when={lettered()}>
          <section class="vp-results" style={{ "--vp-panes": v().panes.length }} data-journey-results="">
            <div class="vp-row"><ResultCells r={r()} results={results()} /></div>
            <For each={results()}>
              {(x) => (
                <p>
                  <Letter r={x} />
                  <span>
                    <b>{x.does}</b> <span class="vp-quiet">{[...new Set(x.actions.map((a) => name(a.in)))].join(", ")}</span>
                  </span>
                </p>
              )}
            </For>
          </section>
        </Show>
        <section class="jr-evidence" data-journey-evidence="">
          <For each={p.f.evidence}>
            {(e, i) => {
              const s = () => v().states.find((x) => x.id === e.state)!;
              return (
                <div>
                  <p class="jr-evidence-say" data-journey-evidence-state={e.state}>
                    <span class="jr-evidence-no">{i() + 1}</span>
                    <span>{e.say}</span>
                    <button type="button" class="jr-at vp-evidence-open" onClick={() => props.onState(e.state)} title={`Open window ${r().no.get(e.state)}, ${s().title}`}>
                      Window {r().no.get(e.state)} →
                    </button>
                  </p>
                  <JourneyMove map={props.map} rootPath={props.rootPath} state={s()} only after={i() > 0 ? p.f.evidence[i() - 1].state : undefined} fallback={<div class="jr-state-big"><StateWindow map={props.map} state={s()} /></div>} />
                </div>
              );
            }}
          </For>
        </section>
        <Show when={acts().length}>
          <RailSection title="Actions" count={acts().length}>
            <For each={acts()}>{(a) => <Action a={a} />}</For>
          </RailSection>
        </Show>
      </>
    );
  };

  return (
    <RailPanel close={close()} data-journey-rail={state() ? "state" : finding() ? "finding" : "states"}>
      <span ref={top} hidden />
      <Show
        when={state()}
        fallback={
          <Show when={!finding()} fallback={<FindingDetail f={finding()!} />}>
            <h2 class="vp-headline">
              <Show when={open().length} fallback="No findings">
                {plural(open().length, "finding")} <span>close with {plural(v().changes.length, "change")}</span>
              </Show>
            </h2>
            <JourneyOverview map={props.map} state={props.state} finding={props.finding} onState={props.onState} />
            <div class="vp-changes" style={{ "--vp-panes": v().panes.length }}>
              <For each={all() ? r().changes : r().changes.slice(0, FEW)}>
                {(c) => (
                  <section data-journey-change={c.rule}>
                    <h3 class="vp-change">
                      <b title={`Closes ${plural(c.findings.length, "finding")}`}>{c.findings.length}</b>
                      <span>{c.text}</span>
                    </h3>
                    <For each={c.findings}>{(id) => <FindingRow map={props.map} f={byId(id)!} onFinding={props.onFinding} />}</For>
                  </section>
                )}
              </For>
              <Show when={!all() && r().changes.length > FEW}>
                <button type="button" class="vp-more" onClick={() => setAll(true)} data-journey-changes-more="">
                  Show {r().changes.length - FEW} more
                </button>
              </Show>
            </div>
            <Show when={v().unsaid.length}>
              <RailSection title="Not said" count={v().unsaid.length} data-journey-unsaid="">
                <p class="jr-muted jr-small jr-note">Facts the map leaves out. Look each one up in the app; none is a finding.</p>
                <ul class="jr-list jr-small">
                  <For each={v().unsaid}>{(t) => <li>{t}</li>}</For>
                </ul>
              </RailSection>
            </Show>
            <Show when={v().routes.length}>
              <RailSection title="Several ways to one result" count={v().routes.length} data-journey-routes="">
                <p class="jr-muted jr-small jr-note">A choice the app gives people, never a finding. Open a way to see the window it starts in.</p>
                <button type="button" class="vp-more" onClick={() => setRoutes(!routes())} aria-expanded={routes()} data-journey-routes-toggle="">
                  {routes() ? "Hide them" : `Show ${plural(v().routes.length, "result")}`}
                </button>
                <Show when={routes()}>
                  <For each={v().routes}>
                    {(r) => (
                      <div class="jr-state-action">
                        <b>{[r.does, r.object].filter(Boolean).join(" · ")}</b>
                        <For each={r.ways}>
                          {(w) => (
                            <button type="button" class="vp-way" onClick={() => w.states[0] && props.onState(w.states[0])} title={`Open window ${r0().no.get(w.states[0])}, where this way works`} data-journey-route-way="">
                              <Gesture do={w.do} /> {w.do} in {name(w.in)}
                              <span class="jr-muted">
                                {" "}
                                · {w.states.length} of {v().states.length} windows · hint: {said(w.hint, "none")}
                                {w.one_meaning ? "" : " · means other things elsewhere"}
                              </span>
                            </button>
                          )}
                        </For>
                      </div>
                    )}
                  </For>
                </Show>
              </RailSection>
            </Show>
            <Show when={meant().length}>
              <RailSection title="Intended" count={meant().length} data-journey-meant="">
                <For each={meant()}>{(f) => <Finding f={f} rule />}</For>
              </RailSection>
            </Show>
          </Show>
        }
      >
        {(s) => {
          const here = () => v().actions.filter((a) => a.states.includes(s().id));
          const surfaces = () => [...new Set(here().map((a) => a.in))];
          return (
            <>
              <div>
                <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onState(null)} title="Back (Esc)" data-journey-crumb="states">
                  ‹ Every state
                </button>
                <h2 class="rail-title"><span class="vp-no">{r().no.get(s().id)}</span> {s().title}</h2>
                <p class="jr-muted jr-small">
                  {[...(s().from ? [] : ["Where the app opens"]), s().pick ? `picked${r().answers(s()).length > 1 ? " last" : ""}: ${s().pick}` : s().pick === false ? "nothing picked" : "the map does not say what is picked"].join(" · ")}
                </p>
                <Show when={r().pathTo(s().id).length}>
                  <div class="vp-path" role="group" aria-label={`The way to ${s().title}`} data-journey-path="">
                    <For each={r().pathTo(s().id)}>
                      {(x) => (
                        <>
                          <button type="button" onClick={() => props.onState(x.state)} data-journey-path-state={x.state}><span class="vp-no">{r().no.get(x.state)}</span> {stateName(x.state)}</button>
                          <span class="vp-quiet">→</span>
                          <Show when={x.action} fallback={<span class="vp-quiet">no move on the map →</span>}>
                            {(a) => <><Gesture do={a().do} /><span>{onWhat(a())}</span><span class="vp-quiet">→</span></>}
                          </Show>
                        </>
                      )}
                    </For>
                    <b><span class="vp-no">{r().no.get(s().id)}</span> here</b>
                  </div>
                </Show>
                <Show when={s().note}>
                  <p class="rail-prose">{s().note}</p>
                </Show>
              </div>
              <JourneyMove map={props.map} rootPath={props.rootPath} state={s()} fallback={<div class="jr-state-big"><StateWindow map={props.map} state={s()} /></div>} />
              <For each={s().shots.slice(1)}>{(shot) => <ShotFigure shot={shot} alt={s().title} url={(src) => assetUrl(props.rootPath, props.map.file, src)} />}</For>
              <Show when={r().found.get(s().id)!.length || meant().some((f) => f.states.includes(s().id))}>
                <RailSection title="Findings here" count={r().found.get(s().id)!.length}>
                  <div style={{ "--vp-panes": v().panes.length }}>
                    <For each={all() ? r().found.get(s().id)! : r().found.get(s().id)!.slice(0, FEW)}>{(f) => <FindingRow map={props.map} f={f} onFinding={props.onFinding} />}</For>
                    <Show when={!all() && r().found.get(s().id)!.length > FEW}>
                      <button type="button" class="vp-more" onClick={() => setAll(true)}>Show {r().found.get(s().id)!.length - FEW} more</button>
                    </Show>
                  </div>
                  <For each={meant().filter((f) => f.states.includes(s().id))}>{(f) => <Finding f={f} rule />}</For>
                </RailSection>
              </Show>
              <RailSection title="Panes">
                <For each={v().panes.filter((p) => s().shows[p.id])}>
                  {(p) => (
                    <div class="jr-small jr-state-pane">
                      <span class="jr-muted">{p.title}</span>
                      <span>
                        {name(s().shows[p.id])}
                        <Show when={s().marks[p.id]}>
                          <span class="jr-muted"> · marks {s().words[p.id] ?? said(s().about[p.id] ?? null, "nothing")}</span>
                        </Show>
                      </span>
                    </div>
                  )}
                </For>
              </RailSection>
              <For each={surfaces()}>
                {(on) => (
                  <RailSection title={`In ${name(on)}`} count={here().filter((a) => a.in === on).length}>
                    <For each={here().filter((a) => a.in === on)}>{(a) => <Action a={a} />}</For>
                  </RailSection>
                )}
              </For>
            </>
          );
        }}
      </Show>
    </RailPanel>
  );
}
