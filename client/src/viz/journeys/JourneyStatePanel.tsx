import { For, Show, createEffect, createMemo, createSignal, on } from "solid-js";
import { ChevronLeft, ChevronRight } from "lucide-solid";
import { RailPanel, RailRow, RailSection } from "../../components/rail/Rail";
import { StateWindow } from "./JourneyStates";
import { ShotFigure } from "./shots";
import { FINDING_LABEL, actionText, assetUrl, type JourneyMap, type ViewAction, type ViewFinding } from "./model";

// Beside States and Controls: every finding under the one change that would close it, then what the map does not say
// and the routes to one result. A finding (`jfind`) opens on its screenshots, in the order it happens; j and k step
// through them. A state (`jstate`) opens on its screenshot, what each pane shows, and what the person can do there.

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
const said = (v: string | boolean | null, none: string) => (v === null ? "not said" : v === false ? none : v === true ? "yes" : v);

export default function JourneyStatePanel(props: {
  map: JourneyMap;
  rootPath: string;
  state: string | null;
  finding: string | null;
  onState: (id: string | null) => void;
  onFinding: (id: string | null) => void;
  onOpenCite: (file: string, line?: number) => void;
}) {
  const v = () => props.map.viewport!;
  const name = (id: string | null) => (id ? props.map.surfaces.find((s) => s.id === id)?.title ?? id : "Anywhere");
  const stateName = (id: string) => v().states.find((s) => s.id === id)?.title ?? id;
  const state = createMemo(() => v().states.find((s) => s.id === props.state) ?? null);
  const open = createMemo(() => v().findings.filter((f) => !f.meant));
  const meant = createMemo(() => v().findings.filter((f) => f.meant));
  const byId = (id: string) => v().findings.find((f) => f.id === id);
  const finding = createMemo(() => (state() ? null : byId(props.finding ?? "") ?? null));
  // The rail's order, which j and k follow too.
  const order = createMemo(() => v().changes.flatMap((c) => c.findings));
  const change = createMemo(() => v().changes.find((c) => c.findings.includes(finding()?.id ?? "")));
  const close = createMemo(() => (state() || finding() ? { label: "Back (Esc)", onClick: () => (state() ? props.onState(null) : props.onFinding(null)) } : undefined));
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
    return (
      <>
        <div>
          <div class="jr-find-nav">
            <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onFinding(null)} title="Back (Esc)" data-journey-crumb="findings">
              ‹ Every finding
            </button>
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
          <p class="rail-prose">{p.f.text}</p>
        </div>
        <section class="jr-evidence" data-journey-evidence="">
          <For each={p.f.evidence}>
            {(e, i) => {
              const s = () => v().states.find((x) => x.id === e.state)!;
              return (
                <div>
                  <button type="button" class="jr-evidence-say" onClick={() => props.onState(e.state)} title={`Open ${s().title}`} data-journey-evidence-state={e.state}>
                    <span class="jr-evidence-no">{i() + 1}</span> {e.say}
                  </button>
                  <Show when={s().shots[0]} fallback={<div class="jr-state-big"><StateWindow map={props.map} state={s()} /></div>}>
                    {(shot) => <ShotFigure shot={shot()} alt={s().title} caption={false} url={(src) => assetUrl(props.rootPath, props.map.file, src)} />}
                  </Show>
                </div>
              );
            }}
          </For>
        </section>
        <Show when={change()} fallback={<p class="rail-prose">Intended: {p.f.meant}</p>}>
          {(c) => (
            <RailSection title="What would close it">
              <p class="rail-prose">
                {c().text}.{c().findings.length > 1 ? ` It closes ${c().findings.length} findings.` : ""}
              </p>
              <button type="button" class="jr-tool jr-copy" onClick={() => copy(c().brief)} data-journey-copy>
                {copied() ? "Copied" : "Copy as a task"}
              </button>
            </RailSection>
          )}
        </Show>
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
      <Show
        when={state()}
        fallback={
          <Show when={!finding()} fallback={<FindingDetail f={finding()!} />}>
            <div>
              <h2 class="rail-title">{plural(open().length, "finding")}{v().changes.length ? `, ${plural(v().changes.length, "change")}` : ""}</h2>
              <p class="jr-muted jr-small">
                What the screen does in {v().states.length} states and {v().actions.length} actions. No finding changes a path's odds.
              </p>
            </div>
            <For each={v().changes}>
              {(c) => (
                <section data-journey-change={c.rule}>
                  <h3 class="jr-change">{c.text}</h3>
                  <For each={c.findings}>{(id) => <Finding f={byId(id)!} />}</For>
                </section>
              )}
            </For>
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
                <p class="jr-muted jr-small jr-note">A choice the app gives people, never a finding.</p>
                <For each={v().routes}>
                  {(r) => (
                    <div class="jr-state-action">
                      <b>{[r.does, r.object].filter(Boolean).join(" · ")}</b>
                      <For each={r.ways}>
                        {(w) => (
                          <div class="jr-small">
                            {w.do} in {name(w.in)}
                            <span class="jr-muted">
                              {" "}
                              · {w.states.length} of {v().states.length} states · hint: {said(w.hint, "none")}
                              {w.one_meaning ? "" : " · means other things elsewhere"}
                            </span>
                          </div>
                        )}
                      </For>
                    </div>
                  )}
                </For>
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
                <h2 class="rail-title">{s().title}</h2>
                <p class="jr-muted jr-small">
                  {[s().from ? `From ${stateName(s().from!)}` : "Where the app opens", s().pick ? `picked: ${s().pick}` : s().pick === false ? "nothing picked" : "the map does not say what is picked"].join(" · ")}
                </p>
                <Show when={s().note}>
                  <p class="rail-prose">{s().note}</p>
                </Show>
              </div>
              <Show when={s().shots.length} fallback={<div class="jr-state-big"><StateWindow map={props.map} state={s()} /></div>}>
                <For each={s().shots}>{(shot) => <ShotFigure shot={shot} alt={s().title} url={(src) => assetUrl(props.rootPath, props.map.file, src)} />}</For>
              </Show>
              <Show when={v().findings.some((f) => f.states.includes(s().id))}>
                <RailSection title="Findings here" count={open().filter((f) => f.states.includes(s().id)).length}>
                  <For each={v().findings.filter((f) => f.states.includes(s().id))}>{(f) => <Finding f={f} rule />}</For>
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
