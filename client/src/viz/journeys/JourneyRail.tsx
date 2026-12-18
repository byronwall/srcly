import { For, Show, createEffect, createMemo, createSignal, on } from "solid-js";
import { CircleDashed, CornerDownRight, EyeOff, MousePointerClick, TriangleAlert, Undo2 } from "lucide-solid";
import { RailPanel, RailRow, RailSection, Signals } from "../../components/rail/Rail";
import {
  assetUrl,
  cumulativeOdds,
  oddsText,
  pathOdds,
  pathSummary,
  pct,
  resultTone,
  stepText,
  stepTone,
  unscoredText,
  usageIndex,
  verbFamily,
  type Expect,
  type FileState,
  type Into,
  type JourneyMap,
  type JourneyPath,
  type Launch,
  type LitPath,
  type Problem,
  type Scenario,
  type Shot,
  type Step,
  type StepUse,
} from "./model";
import { ShotFigure } from "./shots";

// The rail: the map (freshness, scenarios), a scenario (who, question, expected values, paths, the lit
// path's steps, wrong turns), or a surface (controls, files with their freshness, capabilities, moves).

const STATE_LABEL: Record<FileState, string> = {
  current: "current",
  changed: "changed",
  missing: "deleted",
  unstamped: "unstamped",
  "not-in-repo": "not in this repo",
};

const STATUS_LABEL = {
  fresh: "Fresh",
  "needs-review": "Needs review",
  unstamped: "Not stamped yet",
  "no-files": "Not linked to code",
} as const;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** A file as its name with its folder after it, so the part that differs is never the part cut off. */
function FilePath(props: { path: string }) {
  const cut = () => props.path.lastIndexOf("/");
  return (
    <span class="jr-file" title={props.path}>
      <span class="jr-file-name">{props.path.slice(cut() + 1)}</span>
      <Show when={cut() > 0}>
        <span class="jr-file-dir">{props.path.slice(0, cut())}</span>
      </Show>
    </span>
  );
}

export function Verbs(props: { verbs: string[]; table: Record<string, string>; docs?: Record<string, string> }) {
  return (
    <span class="jr-verbs">
      <For each={props.verbs}>{(v) => <span class={`jr-verb jr-verb-${verbFamily(props.table, v)}`} title={props.docs?.[v]}>{v}</span>}</For>
    </span>
  );
}

function Odds(props: { p: number | null; outcome?: string | null; unscored?: number[]; label?: string }) {
  return (
    <span
      class={`jr-odds jr-odds-${resultTone(props.p, props.outcome)}`}
      title={props.unscored?.length ? `Unscored: ${unscoredText(props.unscored)}` : props.label ?? "Estimated odds, not a measurement"}
      data-journey-unscored={props.unscored?.length ? props.unscored.join(",") : undefined}
    >
      {oddsText(props.p, props.outcome, props.unscored)}
    </span>
  );
}

/** A step's outcome and the code it cites, each cite with the line it resolved to (or "not found"). */
export function StepCites(props: { step: Step }) {
  return (
    <Show when={props.step.outcome || props.step.cites?.length}>
      <div class="jr-cites" data-journey-cites>
        <Show when={props.step.outcome}>
          <span class={`jr-outcome jr-outcome-${props.step.outcome}`}>{props.step.outcome === "wrong-result" ? "wrong result" : props.step.outcome}</span>
        </Show>
        <For each={props.step.cites ?? []}>
          {(c) => (
            <code class="jr-cite" classList={{ "jr-cite-missing": c.found === false }} title={c.found === false ? "Not found in the repo" : c.kind === "name" ? "A name used in the file" : "A declaration in the file"}>
              {c.cite}
              {c.found ? `:${c.line}` : c.found === false ? " (not found)" : ""}
            </code>
          )}
        </For>
      </div>
    </Show>
  );
}

/** A step's tags: an observer's check, what is hidden, whether the person was told, and a new feature's uptake. */
export function StepTags(props: { step: Step }) {
  const told = () => props.step.told_text;
  return (
    <Show when={props.step.hidden || told() || props.step.uptake || props.step.check}>
      <div class="jr-tags" data-journey-tags>
        <Show when={props.step.check}>
          <span class="jr-tag" data-journey-check title="An observer (a test or a reviewer) confirms the result here; the person does nothing, so the step is not scored">
            Check: not scored
          </span>
        </Show>
        <Show when={props.step.hidden}>
          <span class="jr-tag jr-tag-hidden" title="The screen gives no sign of this move">
            <EyeOff size={11} class="jr-inline-icon" /> Hidden: {props.step.hidden}
          </span>
        </Show>
        <Show when={told()}>
          <span class="jr-tag" classList={{ "jr-tag-never": props.step.told === false || props.step.told == null }} title="Whether the person was told about the move: its odds turn on it">
            {told()}
          </span>
        </Show>
        <Show when={props.step.uptake}>
          {(u) => (
            <span class="jr-tag jr-tag-uptake" title="P(aware) × P(chooses it over the way they know), right after launch; not part of the step's odds">
              Uptake: {pct(u().aware)} aware × {pct(u().chooses)} choose it · {u().measured ? u().source : "estimate"}
            </span>
          )}
        </Show>
      </div>
    </Show>
  );
}

/** A path's after-launch figures, as one muted line; nothing for a path with no uptake. */
export function LaunchLine(props: { launch?: Launch | null }) {
  return (
    <Show when={props.launch}>
      {(l) => (
        <span class="jr-launch" data-journey-launch title="Right after launch: the product of the steps' aware × chooses, then that times the path's odds">
          {l().text}
        </span>
      )}
    </Show>
  );
}

/** The three kinds of note a scenario or screen carries, each with its own mark everywhere it shows. */
export const GapIcon = () => <CircleDashed size={12} class="jr-kind-icon jr-icon-gap" aria-label="Gap" />;
export const WrongTurnIcon = () => <Undo2 size={12} class="jr-kind-icon jr-icon-wrong" aria-label="Wrong turn" />;
export const ControlIcon = () => <MousePointerClick size={12} class="jr-kind-icon jr-icon-control" aria-label="Control" />;

/**
 * The move that led into a step: the transition's label from the screen before, a hop to a screen that is
 * always there, or a move the map has no transition for. The first step names where the path starts.
 */
export function IntoLine(props: { into?: Into; step: number; name: (id?: string) => string }) {
  return (
    <p class="jr-into jr-small" classList={{ "jr-into-missing": props.into?.how === "missing" }} data-journey-into={props.into?.how ?? (props.step > 1 ? "same" : "start")}>
      <Show when={props.into} fallback={<span class="jr-muted">{props.step > 1 ? `Same screen as step ${props.step - 1}` : "Starts here"}</span>}>
        {(i) => (
          <>
            <Show when={i().how === "missing"} fallback={<CornerDownRight size={12} class="jr-inline-icon" />}>
              <TriangleAlert size={12} class="jr-inline-icon" />
            </Show>
            <span class="jr-muted">from {props.name(i().from)} · </span>
            {i().how === "missing"
              ? "no move on the map"
              : i().label ?? (i().how === "everywhere" ? "on every screen" : i().how === "on-screen" ? "on the same screen" : "a move with no label")}
          </>
        )}
      </Show>
    </p>
  );
}

/** Long lists show their first eight rows, then "Show N more"; the choice stays for that list until it changes. */
const CAP = 8;

const usesLine = (uses: StepUse[]) => {
  const sc = new Set(uses.map((u) => u.scenario)).size;
  return `${plural(uses.length, "step")} in ${plural(sc, "scenario")}`;
};

const EVIDENCE_LABEL = { pass: "Passes", fail: "Fails", stale: "Stale", none: "No result recorded" } as const;

// An expectation's test and its last recorded result: a pass or failure at the commit checked out now, a stale one
// from another commit or an older test, or none. Recorded with `srcly journeys record`; it never changes the odds.
function ExpectEvidence(p: { e: Expect }) {
  const ev = () => p.e.evidence ?? { state: "none" as const };
  return (
    <div class="jr-small jr-expect-test" data-journey-expect-evidence={ev().state}>
      <span class={`jr-evidence jr-evidence-${ev().state}`}>{EVIDENCE_LABEL[ev().state]}</span>
      <Show when={ev().state !== "none"}>
        <span class="jr-muted">
          {" "}
          · {ev().state === "stale" ? `${ev().result} ` : ""}at <code>{(ev().commit ?? "no commit").slice(0, 8)}</code>, {(ev().recorded ?? "").slice(0, 10)}
          {ev().why ? ` · ${ev().why}` : ""}
        </span>
      </Show>
      <div class="jr-muted">
        <code class={p.e.test_found === false ? "jr-warn" : undefined}>{p.e.test}</code>
        {p.e.test_found === false ? " (does not resolve)" : ""}
        <Show when={p.e.fixture}> · fixture <code>{p.e.fixture}</code></Show>
      </div>
    </div>
  );
}

export default function JourneyRail(props: {
  map: JourneyMap;
  rootPath: string;
  scenario: Scenario | null;
  /** The open scenario's number in the map's order. */
  scenarioNo: number | null;
  path: JourneyPath | null;
  /** The open step, 1-based. */
  step: number;
  surface: string | null;
  /** A selected move (transition id) or group (group id) on the graph. */
  edge: string | null;
  group: string | null;
  lit: LitPath;
  onScenario: (id: string | null) => void;
  onPath: (id: string) => void;
  onSurface: (id: string | null) => void;
  onOpen: (file: string) => void;
  onStamp: () => void;
  stamping: boolean;
  /** The graph is showing instead of the step lanes, so the rail lists the steps. */
  showSteps: boolean;
  /** The stage shows the graph, not the scorecard, so the rail lists the scenarios. */
  showScenarios: boolean;
  onProblem: (p: Problem) => void;
  /** Open one step of a scenario's path. */
  onStep: (scenario: string, path: string, step: number) => void;
  /** Open a step of the open path, and light a step on the graph while the pointer is on its row. */
  onPickStep: (step: number) => void;
  onHoverStep: (step: number | null) => void;
  onEdge: (id: string | null) => void;
  onGroup: (id: string | null) => void;
}) {
  const surfaces = createMemo(() => new Map(props.map.surfaces.map((s) => [s.id, s])));
  const name = (id?: string) => (id ? surfaces().get(id)?.title ?? id : "–");
  const usage = createMemo(() => usageIndex(props.map));
  const scenNo = createMemo(() => new Map(props.map.scenarios.map((s, i) => [s.id, i + 1])));
  const scenTitle = (id: string) => props.map.scenarios.find((s) => s.id === id)?.title ?? id;
  const fr = () => props.map.freshness;
  const attention = () => fr().files.filter((f) => f.state === "changed" || f.state === "missing");
  const movedProposals = () => (fr().proposals ?? []).filter((x) => x.state !== "current");
  const elsewhere = () => fr().files.filter((f) => f.state === "not-in-repo").length;
  const Shot = (p: { shot: Shot; alt: string }) => <ShotFigure shot={p.shot} alt={p.alt} url={(src) => assetUrl(props.rootPath, props.map.file, src)} />;
  const [problemsOpen, setProblemsOpen] = createSignal(false);
  // Problems grouped the way `srcly journeys check` groups them: one row per missing move (with every step that
  // needs it) or per message; errors first. Hints are counted, not listed: they are authoring advice.
  const problemGroups = createMemo(() => {
    const groups = new Map<string, Problem[]>();
    for (const p of props.map.problems) {
      if (p.severity === "hint") continue;
      const key = p.code === "missing-move" && p.move ? `move:${p.move.from}>${p.move.to}` : `${p.code}:${p.message}`;
      groups.set(key, [...(groups.get(key) ?? []), p]);
    }
    const rank = (p: Problem) => (p.severity === "error" ? 0 : 1);
    return [...groups.values()].sort((a, b) => rank(a[0]) - rank(b[0]) || b.length - a.length);
  });
  const hints = () => props.map.problems.filter((p) => p.severity === "hint").length;
  // Map-wide gaps that name this scenario, then the scenario's own short gap names the map does not describe.
  const gapsFor = (id: string) => {
    const scen = props.map.scenarios.find((x) => x.id === id);
    const wide = (props.map.gaps ?? []).filter((g) => g.scenarios?.includes(id));
    const named = new Set(wide.map((g) => g.title));
    return [...wide, ...(scen?.gaps ?? []).filter((g) => !named.has(g)).map((title) => ({ title, detail: undefined as string | undefined }))];
  };
  const [contextOpen, setContextOpen] = createSignal(false);
  const [storyOpen, setStoryOpen] = createSignal(false);
  // Which capped list is open in full, by a key naming the list and what it belongs to.
  const [openList, setOpenList] = createSignal<string | null>(null);
  const capped = <T,>(key: string, list: T[]) => (openList() === key ? list : list.slice(0, CAP));
  const More = (p: { list: string; total: number }) => (
    <Show when={p.total > CAP}>
      <button type="button" class="rail-more" onClick={() => setOpenList(openList() === p.list ? null : p.list)} data-journey-more={p.list}>
        {openList() === p.list ? "Show fewer" : `Show ${p.total - CAP} more`}
      </button>
    </Show>
  );
  // Walking the path on the graph (←/→) keeps the open step in view in the rail; pointing at a step never scrolls.
  // Another scenario (j and k, or a row) starts the rail at its top, on the new scenario's name.
  let stepsEl: HTMLOListElement | undefined;
  let lastScenario = props.scenario?.id;
  createEffect(
    on(
      () => [props.step, props.path?.id, props.scenario?.id] as const,
      ([, , scen]) => {
        if (scen !== lastScenario) {
          lastScenario = scen;
          document.querySelector<HTMLElement>("[data-journey-rail]")?.scrollTo({ top: 0 });
          return;
        }
        if (!props.showSteps || !stepsEl) return;
        const li = stepsEl.querySelector<HTMLElement>(`[data-journey-step="${props.step}"]`);
        const pane = stepsEl.closest<HTMLElement>(".rail");
        if (!li || !pane) return;
        const box = pane.getBoundingClientRect();
        const r = li.getBoundingClientRect();
        if (r.top < box.top + 8 || r.bottom > box.bottom - 8) pane.scrollTo({ top: pane.scrollTop + r.top - box.top - box.height / 3 });
      },
      { defer: true },
    ),
  );

  const Freshness = () => (
    <RailSection title="Freshness" data-journey-freshness={fr().status}>
      <p class={`jr-fresh jr-fresh-${fr().status}`}>
        <b>{STATUS_LABEL[fr().status]}</b>
        <span class="jr-muted">
          {fr().stamped ? ` · stamped ${fr().stamped!.slice(0, 10)}` : ""}
          {fr().commit ? ` at ${fr().commit!.slice(0, 8)}` : ""}
          {fr().map_edited ? " · map edited since" : ""}
        </span>
      </p>
      <Show when={fr().status === "no-files"}>
        <p class="jr-muted jr-small jr-note">No surface names the files that draw it, so nothing here can say when the app changed under the map. Add <code>files:</code> to surfaces to keep it checked.</p>
      </Show>
      <Show when={fr().reason}>
        <p class="jr-muted jr-small">Stamped with files changed: {fr().reason}</p>
      </Show>
      <Show when={attention().length}>
        <p class="jr-muted jr-note">{plural(attention().length, "linked file")} changed since the stamp. Review the surfaces below, then stamp the map.</p>
        <For each={attention()}>
          {(f) => (
            <RailRow
              title={<FilePath path={f.path} />}
              sub={f.surfaces.length ? f.surfaces.map(name).join(", ") : `cited by ${(f.steps ?? []).map((c) => `${c.scenario} · step ${c.step}`).join(", ")}`}
              right={<span class="jr-state jr-state-changed">{STATE_LABEL[f.state]}</span>}
              onClick={() => f.surfaces[0] && props.onSurface(f.surfaces[0])}
              data-journey-stale-file={f.path}
            />
          )}
        </For>
      </Show>
      <Show when={movedProposals().length}>
        <p class="jr-muted jr-note">{plural(movedProposals().length, "proposal")} changed since the stamp.</p>
        <For each={movedProposals()}>
          {(x) => (
            <p class="jr-small" data-journey-stale-proposal={x.file}>
              <FilePath path={`${props.map.proposal_folder ?? ""}/${x.file}`} /> <span class="jr-state jr-state-changed">{x.state}</span>
            </p>
          )}
        </For>
      </Show>
      <Show when={fr().coverage === "incomplete"}>
        <p class="jr-muted jr-note" data-journey-coverage="incomplete">
          Stamped before proposals and cited code were recorded, so changes to them are not tracked. Review the map, then stamp it again.
        </p>
      </Show>
      <Show when={elsewhere()}>
        <p class="jr-muted jr-note">{plural(elsewhere(), "linked file")} not in this repo: this map describes another app, so srcly cannot check them.</p>
      </Show>
      <Show when={fr().files.length && elsewhere() < fr().files.length}>
        <button type="button" class="jr-action" disabled={props.stamping} onClick={() => props.onStamp()} data-journey-stamp>
          {props.stamping ? "Stamping…" : fr().status === "fresh" ? "Stamp again" : "Mark reviewed"}
        </button>
      </Show>
    </RailSection>
  );

  // One step: a header line (number, verbs, this step's odds, the share still on the path), then the text at
  // the rail's full width. The row opens the step; the pointer on it lights the step on the graph.
  const Step = (p: { step: Step; i: number; cum: number | null }) => {
    const shots = () => p.step.shots ?? [];
    const n = () => p.i + 1;
    return (
      <li
        class="jr-step"
        classList={{ "jr-step-on": props.step === n() }}
        data-journey-step={n()}
        tabIndex={0}
        aria-current={props.step === n() ? "step" : undefined}
        onClick={(e) => !(e.target as Element).closest("button, a, figure") && props.onPickStep(n())}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget && (e.preventDefault(), props.onPickStep(n()))}
        onPointerEnter={() => props.onHoverStep(n())}
        onPointerLeave={() => props.onHoverStep(null)}
      >
        <div class="jr-step-head">
          <span class={`jr-num jr-kind-${props.path?.kind ?? "click"}`}>{n()}</span>
          <Verbs verbs={p.step.verbs} table={props.map.verbs} docs={props.map.verb_docs} />
          <span class="jr-step-odds">
            <span class={`jr-odds jr-odds-${stepTone(p.step)}`} title="This step's estimated odds">{stepText(p.step)}</span>
            <span class="jr-cum" title="Share still on the path after this step">{p.cum == null ? "" : pct(p.cum)}</span>
          </span>
        </div>
        <div class="jr-step-do">{p.step.do}</div>
        <IntoLine into={props.lit.into.get(n())} step={n()} name={name} />
        <button type="button" class="jr-at" onClick={() => p.step.at && props.onSurface(p.step.at)}>
          {[...(p.step.via ?? []), p.step.at].filter(Boolean).map((id) => name(id)).join(" › ")}
        </button>
        <Show when={p.step.see}>
          <div class="jr-see">Sees: {p.step.see}</div>
        </Show>
        <Show when={p.step.why}>
          <div class="jr-muted jr-small">{p.step.why}</div>
        </Show>
        <Show when={p.step.adds}>
          <div class="jr-adds">{p.step.adds}</div>
        </Show>
        <StepTags step={p.step} />
        <StepCites step={p.step} />
        <For each={shots()}>{(shot) => <Shot shot={shot} alt={`Step ${n()}`} />}</For>
      </li>
    );
  };

  // Steps that use a move or stand on a screen, grouped by scenario: the rows open that step.
  const Uses = (p: { uses: StepUse[]; title: string }) => {
    const byScen = () => {
      const g = new Map<string, StepUse[]>();
      for (const u of p.uses) g.set(`${u.scenario}\u0000${u.path}`, [...(g.get(`${u.scenario}\u0000${u.path}`) ?? []), u]);
      return [...g.values()];
    };
    return (
      <RailSection title={p.title} count={byScen().length} data-journey-uses="">
        <Show when={p.uses.length} fallback={<p class="jr-muted jr-small">No scenario step walks it in this selection.</p>}>
          <For each={capped(`uses:${p.title}:${props.edge ?? ""}`, byScen())}>
            {(us) => (
              <RailRow
                lead={<span class={`jr-dot jr-kind-${us[0].kind}`} />}
                title={
                  <>
                    <span class="jr-scen-num">{scenNo().get(us[0].scenario)}</span> {scenTitle(us[0].scenario)}
                  </>
                }
                sub={`${us[0].pathName} · ${us.length === 1 ? "step" : "steps"} ${us.map((u) => u.step).join(", ")}`}
                onClick={() => props.onStep(us[0].scenario, us[0].path, us[0].step)}
              />
            )}
          </For>
          <More list={`uses:${p.title}:${props.edge ?? ""}`} total={byScen().length} />
        </Show>
      </RailSection>
    );
  };

  const EdgeDetail = (p: { id: string }) => {
    const t = () => props.map.transitions.find((x) => x.id === p.id)!;
    const uses = () => usage().edges.get(p.id) ?? [];
    const proposal = () => props.map.proposals.find((x) => x.id === t().proposal);
    return (
      <>
        <div>
          <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onEdge(null)} title="Back (Esc)" data-journey-crumb="edge">
            ‹ {props.scenario ? props.scenario.title : props.map.title}
          </button>
          <h2 class="rail-title jr-edge-title">
            <button type="button" class="jr-at" onClick={() => props.onSurface(t().from)}>{name(t().from)}</button>
            <span class="jr-muted"> → </span>
            <button type="button" class="jr-at" onClick={() => props.onSurface(t().to)}>{name(t().to)}</button>
          </h2>
          <p class="jr-muted jr-small">
            {["Move", t().status === "proposed" ? `Proposed${proposal() ? ` in ${proposal()!.title}` : ""}` : "Today", t().kind].filter(Boolean).join(" · ")}
          </p>
          <p class="rail-prose" classList={{ "jr-muted": !t().label }}>{t().label ?? "No label: the map does not say what the person clicks."}</p>
        </div>
        <Uses uses={uses()} title="Steps that use it" />
      </>
    );
  };

  const GroupDetail = (p: { id: string }) => {
    const g = () => props.map.groups.find((x) => x.id === p.id)!;
    // The group's screens, most stood-on first: how often scenario steps land on each.
    const members = () =>
      props.map.surfaces
        .filter((s) => s.group === p.id)
        .map((s) => ({ s, uses: usage().surfaces.get(s.id) ?? [] }))
        .sort((a, b) => b.uses.length - a.uses.length);
    const total = () => members().reduce((n, m) => n + m.uses.length, 0);
    return (
      <>
        <div>
          <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onGroup(null)} title="Back (Esc)" data-journey-crumb="group">
            ‹ {props.scenario ? props.scenario.title : props.map.title}
          </button>
          <h2 class="rail-title">{g().label}</h2>
          <p class="jr-muted jr-small">Group · {plural(members().length, "screen")} · scenarios stand here {plural(total(), "time")}</p>
        </div>
        <RailSection title="Screens" count={members().length} data-journey-group-screens="">
          <For each={capped(`group:${p.id}`, members())}>
            {(m) => (
              <RailRow
                lead={<span class="jr-dot" classList={{ "jr-dot-proposed": m.s.status === "proposed" }} />}
                title={m.s.title}
                sub={m.uses.length ? usesLine(m.uses) : "no scenario stands here"}
                right={<span class="jr-small tabular-nums jr-muted">{m.uses.length || "–"}</span>}
                onClick={() => props.onSurface(m.s.id)}
                data-journey-group-screen={m.s.id}
              />
            )}
          </For>
          <More list={`group:${p.id}`} total={members().length} />
        </RailSection>
      </>
    );
  };

  const SurfaceDetail = (p: { id: string }) => {
    const s = () => surfaces().get(p.id)!;
    const files = () => fr().files.filter((f) => f.surfaces.includes(p.id));
    const moves = () => props.map.transitions.filter((t) => t.from === p.id || t.to === p.id);
    // Every scenario step that stands on this surface: where the surface matters to someone's job.
    const usedBy = () =>
      props.map.scenarios.flatMap((sc) =>
        sc.paths
          .map((pa) => ({ sc, pa, steps: pa.steps.flatMap((st, i) => (st.at === p.id ? [i + 1] : [])) }))
          .filter((x) => x.steps.length),
      );
    return (
      <>
        <div>
          <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onSurface(null)} title="Back (Esc)" data-journey-crumb="surface">
            ‹ {props.scenario ? props.scenario.title : props.map.title}
          </button>
          <h2 class="rail-title">{s().title}</h2>
          <p class="jr-muted jr-small">
            {[
              props.map.groups.find((g) => g.id === s().group)?.label,
              s().status === "proposed" ? "Proposed" : null,
              s().effort ? `size ${s().effort!.size}${s().effort!.reason ? `: ${s().effort!.reason!.replace(/\.$/, "")}` : ""}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <Show when={s().note}>
            <p class="rail-prose">{s().note}</p>
          </Show>
        </div>
        <Show when={s().controls.length}>
          <RailSection title="Controls" count={s().controls.length}>
            <ul class="jr-list">
              <For each={s().controls}>
                {(c) => (
                  <li class="jr-noted">
                    <ControlIcon />
                    <span>{c}</span>
                  </li>
                )}
              </For>
            </ul>
          </RailSection>
        </Show>
        <Show when={files().length}>
          <RailSection title="Files" count={files().length} data-journey-files="">
            <For each={files()}>
              {(f) => (
                <RailRow
                  title={<FilePath path={f.path} />}
                  right={<span class={`jr-state jr-state-${f.state}`}>{STATE_LABEL[f.state]}</span>}
                  onClick={() => f.state !== "not-in-repo" && f.state !== "missing" && props.onOpen(f.path)}
                />
              )}
            </For>
          </RailSection>
        </Show>
        <Show when={s().capabilities.length}>
          <RailSection title="Capabilities" count={s().capabilities.length}>
            <For each={s().capabilities}>
              {(cid) => {
                const c = () => props.map.capabilities.ids[cid];
                return (
                  <div class="jr-cap">
                    <span class="jr-path">{cid}</span>
                    <span class="jr-muted jr-small">
                      {c()?.exists ? c()!.title : c()?.exists === false ? "not in docs/capabilities" : "this repo has no capability map"}
                    </span>
                  </div>
                );
              }}
            </For>
          </RailSection>
        </Show>
        <Show when={s().shots.length}>
          <RailSection title="Screenshots" count={s().shots.length}>
            <For each={s().shots}>{(shot) => <Shot shot={shot} alt={s().title} />}</For>
          </RailSection>
        </Show>
        <Show when={usedBy().length}>
          <RailSection title="In scenarios" count={usedBy().length} data-journey-used-by="">
            <For each={capped(`used:${p.id}`, usedBy())}>
              {(u) => (
                <RailRow
                  title={
                    <>
                      <span class="jr-scen-num">{scenNo().get(u.sc.id)}</span> {u.sc.title}
                    </>
                  }
                  sub={`${u.pa.name} · ${u.steps.length === 1 ? "step" : "steps"} ${u.steps.join(", ")}`}
                  right={<Odds p={pathOdds(u.pa)} outcome={u.pa.outcome} unscored={u.pa.unscored_steps} label="Estimated odds of the whole path" />}
                  onClick={() => props.onStep(u.sc.id, u.pa.id, u.steps[0])}
                />
              )}
            </For>
            <More list={`used:${p.id}`} total={usedBy().length} />
          </RailSection>
        </Show>
        <RailSection title="Moves" count={moves().length}>
          <For each={capped(`moves:${p.id}`, moves())}>
            {(t) => (
              <RailRow
                title={t.from === p.id ? `→ ${name(t.to)}` : `← ${name(t.from)}`}
                sub={t.label ?? undefined}
                right={t.status === "proposed" ? <span class="jr-chip-proposed">proposed</span> : undefined}
                onClick={() => props.onEdge(t.id)}
              />
            )}
          </For>
          <More list={`moves:${p.id}`} total={moves().length} />
        </RailSection>
      </>
    );
  };

  // A memo, not an inline ternary: RailPanel reads `close` inside its click handler, and an inline conditional
  // prop would build a computation there, outside any root (Solid warns it is never disposed). A selection gets a ×
  // (Back); an open scenario does not: its crumb, the stage's bar and Esc already close it.
  const close = createMemo(() =>
    props.surface ? { label: "Back", onClick: () => props.onSurface(null) }
      : props.edge ? { label: "Back", onClick: () => props.onEdge(null) }
      : props.group ? { label: "Back", onClick: () => props.onGroup(null) }
      : undefined,
  );
  const edgeOn = createMemo(() => !!props.edge && props.map.transitions.some((t) => t.id === props.edge));
  const groupOn = createMemo(() => !!props.group && props.map.groups.some((g) => g.id === props.group));
  return (
    <RailPanel
      close={close()}
      data-journey-rail={edgeOn() ? "edge" : groupOn() ? "group" : props.surface ? "surface" : props.scenario ? "scenario" : "map"}
    >
      <Show when={edgeOn()}>
        <EdgeDetail id={props.edge!} />
      </Show>
      <Show when={groupOn()}>
        <GroupDetail id={props.group!} />
      </Show>
      <Show when={!edgeOn() && !groupOn()}>
      <Show when={props.surface && surfaces().has(props.surface)} fallback={
        <Show
          when={props.scenario}
          fallback={
            <>
              <div>
                <h2 class="rail-title">{props.map.title}</h2>
                <Show when={props.map.subtitle}>
                  <p class="rail-prose">{props.map.subtitle}</p>
                </Show>
              </div>
              <Signals
                rows={[
                  { label: "Surfaces", value: <span class="tabular-nums">{props.map.surfaces.length}</span> },
                  { label: "Moves", value: <span class="tabular-nums">{props.map.transitions.length}{props.map.scenarios.length ? ` · ${props.map.analysis.unused_moves.length} no scenario uses` : ""}</span> },
                  { label: "File", value: <span class="jr-path">{props.map.file}</span> },
                  {
                    label: "Problems",
                    value: (
                      <span class="tabular-nums">
                        {(["error", "warning", "hint"] as const)
                          .map((sev) => plural(props.map.problems.filter((p) => p.severity === sev).length, sev))
                          .join(" · ")}
                      </span>
                    ),
                  },
                ]}
              />
              <Show when={props.map.context}>
                <RailSection title="Context">
                  <p class="jr-small jr-context" classList={{ "jr-clamp": !contextOpen() }}>{props.map.context}</p>
                  <button type="button" class="rail-more" onClick={() => setContextOpen(!contextOpen())}>
                    {contextOpen() ? "Show less" : "Show all"}
                  </button>
                </RailSection>
              </Show>
              <Show when={props.showScenarios}>
              <RailSection title="Scenarios" count={props.map.scenarios.length}>
                <Show when={props.map.scenarios.length} fallback={<p class="jr-muted jr-small">None yet: this map is the app's graph. Add a scenario to walk a job through it.</p>}>
                  <For each={props.map.scenarios}>
                    {(s) => {
                      const best = () => s.paths.reduce<JourneyPath | null>((b, p) => ((pathOdds(p) ?? -1) > (b ? pathOdds(b) ?? -1 : -1) ? p : b), null);
                      return (
                        <RailRow
                          lead={<span class="jr-scen-num">{scenNo().get(s.id)}</span>}
                          title={s.title}
                          sub={[s.id, s.who].filter(Boolean).join(" · ")}
                          right={<Odds p={best() ? pathOdds(best()!) : null} outcome={best()?.outcome} label="Best path's estimated odds" />}
                          onClick={() => props.onScenario(s.id)}
                          data-journey-scenario={s.id}
                        />
                      );
                    }}
                  </For>
                </Show>
              </RailSection>
              </Show>
              <Freshness />
              <Show when={problemGroups().length || hints()}>
                <RailSection title="Map problems" count={problemGroups().length} data-journey-problems="">
                  <p class="jr-muted jr-small jr-note">
                    Where the map disagrees with itself or with the code. <code>srcly journeys check</code> prints the YAML that fixes each; this view reloads when
                    the file changes.{hints() ? ` Plus ${plural(hints(), "authoring hint")} (check --verbose).` : ""}
                  </p>
                  <For each={problemsOpen() ? problemGroups() : problemGroups().slice(0, 6)}>
                    {(ps) => {
                      const p = ps[0];
                      const steps = () => ps.filter((x) => x.scenario).map((x) => `${x.scenario}${x.step ? ` step ${x.step}` : ""}`);
                      return (
                        <RailRow
                          title={
                            <span class={`jr-small jr-problem-${p.severity}`}>
                              {p.code === "missing-move" && p.move ? `No move from ${name(p.move.from)} to ${name(p.move.to)}` : p.message}
                            </span>
                          }
                          sub={[p.code, ps.length > 1 || p.code === "missing-move" ? `${plural(ps.length, "step")}: ${steps().join(", ")}` : null].filter(Boolean).join(" · ")}
                          onClick={() => props.onProblem(p)}
                          data-journey-problem={p.scenario ? `${p.scenario}:${p.path}:${p.step}` : p.where}
                        />
                      );
                    }}
                  </For>
                  <Show when={problemGroups().length > 6}>
                    <button type="button" class="rail-more" onClick={() => setProblemsOpen(!problemsOpen())}>
                      {problemsOpen() ? "Show fewer" : `Show ${problemGroups().length - 6} more`}
                    </button>
                  </Show>
                </RailSection>
              </Show>
              <Show when={props.map.sources.length}>
                <RailSection title="Sources" count={props.map.sources.length}>
                  <For each={props.map.sources}>
                    {(src) => (
                      <div class="jr-small">
                        <a class="jr-link" href={src.href} target="_blank" rel="noreferrer">{src.label ?? src.href}</a>
                        <Show when={src.note}>
                          <span class="jr-muted"> · {src.note}</span>
                        </Show>
                      </div>
                    )}
                  </For>
                </RailSection>
              </Show>
            </>
          }
        >
          {(scen) => (
            <>
              <div>
                <button type="button" class="jr-crumb rail-kicker" onClick={() => props.onScenario(null)} title="Back to every scenario (Esc)" data-journey-crumb="scenarios">
                  ‹ All scenarios · <Show when={props.scenarioNo}><span class="jr-scen-num">{props.scenarioNo}</span> </Show><span class="jr-scen-id">{scen().id}</span>
                </button>
                <h2 class="rail-title">{scen().title}</h2>
                <Show when={scen().who}>
                  <p class="jr-muted jr-small">{scen().who}</p>
                </Show>
                <Show when={scen().question}>
                  <p class="rail-prose">“{scen().question}”</p>
                </Show>
                <Show when={scen().story}>
                  <p class="jr-small jr-story" classList={{ "jr-clamp3": !storyOpen() }}>{scen().story}</p>
                  <button type="button" class="rail-more" onClick={() => setStoryOpen(!storyOpen())}>
                    {storyOpen() ? "Show less" : "Show all"}
                  </button>
                </Show>
              </div>
              {/* In Steps mode the lane names carry each path's odds; the rail lists paths only beside the graph. */}
              <Show when={props.showSteps}>
              <RailSection title="Paths" count={scen().paths.length}>
                <For each={scen().paths}>
                  {(p) => (
                    <RailRow
                      current={props.path?.id === p.id}
                      lead={<span class={`jr-dot jr-kind-${p.kind}`} />}
                      title={p.name}
                      sub={[p.kind, plural(p.steps.length, "step"), pathSummary(p).worst ? `hardest: step ${pathSummary(p).worst!.step}` : null, p.launch ? `${pct(p.launch.take)} at launch` : null].filter(Boolean).join(" · ")}
                      right={<Odds p={pathOdds(p)} outcome={p.outcome} unscored={p.unscored_steps} label="Estimated odds of the whole path" />}
                      onClick={() => props.onPath(p.id)}
                      data-journey-path={p.id}
                    />
                  )}
                </For>
              </RailSection>
              </Show>
              <Show when={scen().expect.length}>
                <RailSection title="Expected" count={scen().expect.length}>
                  <For each={scen().expect}>
                    {(x) => (
                      <div class="jr-expect" title={x.means}>
                        <div>
                          <span class="jr-expect-v">{x.value}</span>
                          <Show when={x.where}>
                            <span class="jr-muted jr-small"> · {x.where}</span>
                          </Show>
                        </div>
                        <Show when={x.means}>
                          <div class="jr-muted jr-small jr-clamp2">{x.means}</div>
                        </Show>
                        <Show when={x.test}>
                          <ExpectEvidence e={x} />
                        </Show>
                      </div>
                    )}
                  </For>
                </RailSection>
              </Show>
              <Show when={props.showSteps && props.path}>
                {(p) => {
                  const cum = () => cumulativeOdds(p());
                  return (
                    <RailSection title={`Steps · ${p().name}`} count={p().steps.length}>
                      <p class="jr-muted jr-small jr-note">Each step's odds, then the share still on the path. Estimates. Point at a step to light it on the graph.</p>
                      <LaunchLine launch={p().launch} />
                      <Show when={props.lit.unmapped.length}>
                        <p class="jr-warn jr-small">
                          {props.lit.unmapped.map((u) => `Step ${u.step}: no move from ${name(u.from)} to ${name(u.to)} on the map`).join("; ")}
                        </p>
                      </Show>
                      <ol class="jr-steps" ref={stepsEl}>
                        <For each={p().steps}>{(s, i) => <Step step={s} i={i()} cum={cum()[i()]} />}</For>
                      </ol>
                      <Show when={p().end_shots?.length}>
                        <div class="jr-small jr-muted jr-end">At the end</div>
                        <For each={p().end_shots}>{(shot) => <Shot shot={shot} alt="At the end" />}</For>
                      </Show>
                    </RailSection>
                  );
                }}
              </Show>
              <Show when={scen().wrong_turns?.length}>
                <RailSection title="Wrong turns" count={scen().wrong_turns!.length}>
                  <For each={scen().wrong_turns}>
                    {(w) => (
                      <div class="jr-expect jr-noted">
                        <WrongTurnIcon />
                        <div class="min-w-0">
                          <div>{w.turn}</div>
                          <div class="jr-muted jr-small">{[name(w.at), w.cost].filter(Boolean).join(" · ")}</div>
                        </div>
                      </div>
                    )}
                  </For>
                </RailSection>
              </Show>
              <Show when={gapsFor(scen().id).length}>
                <RailSection title="Gaps" count={gapsFor(scen().id).length}>
                  <For each={gapsFor(scen().id)}>
                    {(g) => (
                      <div class="jr-expect jr-noted">
                        <GapIcon />
                        <div class="min-w-0">
                          <div>{g.title}</div>
                          <Show when={g.detail}>
                            <div class="jr-muted jr-small jr-clamp2">{g.detail}</div>
                          </Show>
                        </div>
                      </div>
                    )}
                  </For>
                </RailSection>
              </Show>
            </>
          )}
        </Show>
      }>
        <SurfaceDetail id={props.surface!} />
      </Show>
      </Show>
    </RailPanel>
  );
}
