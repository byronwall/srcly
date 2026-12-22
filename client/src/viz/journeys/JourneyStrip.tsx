import { For, Show, createEffect, createMemo, createSignal, on, onCleanup, onMount, type JSX } from "solid-js";
import { Portal } from "solid-js/web";
import { ChevronLeft, ChevronRight, EyeOff, X } from "lucide-solid";
import { assetUrl, evidenceText, oddsText, pathSummary, pct, resultTone, stepProblems, stepText, stepTone, unscoredText, type JourneyMap, type JourneyPath, type LitPath, type Scenario } from "./model";
import { GapIcon, LaunchLine, Verbs, WrongTurnIcon } from "./JourneyRail";
import { ShotFigure } from "./shots";
import JourneyVerdict from "./JourneyVerdict";
import JourneyScenarioNav from "./JourneyScenarioNav";
import JourneyStepDetail, { stepHasMore } from "./JourneyStepDetail";

// A scenario's paths as lanes of step cards, read left to right, one lane per path so today and the proposal
// compare at a glance: every card is the same width, so step N sits at the same place in every lane and a longer
// lane is a longer walk. Over the lanes, what the scenario asks and expects beside the verdict. Under the lanes,
// the selected step in full, placed under its card so the eye drops straight down to it; a screen opened from it
// (S, or a screen's name) sits beside it, never in its place. Pointing at another card for a moment previews it
// without selecting it. JourneysView owns the walking keys (←/→ step, ↑/↓ path, j/k scenario) and Esc's last
// levels; the strip owns Space (preview where the path ends), S (the step's screen) and O (its code).

const PREVIEW_OPEN_MS = 380;
const PREVIEW_CLOSE_MS = 150;

type Preview = { path: string; step: number; how: "hover" | "key"; left: number; top?: number; bottom?: number };

const EVIDENCE_WORD = { pass: "Passes", fail: "Fails", stale: "Stale", none: "Not run" } as const;

export default function JourneyStrip(props: {
  map: JourneyMap;
  rootPath: string;
  scenario: Scenario;
  /** The scenario's number in the map's order, shown beside its ID, and how many the map has. */
  number: number | null;
  total: number;
  /** The previous or next scenario in map order, or one picked from the list. */
  onScenarioStep: (delta: 1 | -1) => void;
  onScenarioPick: (id: string) => void;
  path: JourneyPath;
  /** The open path as the graph lights it: the move that led into each step. */
  lit: LitPath;
  /** 1-based; one past the last step is the end of the path. */
  step: number;
  onPick: (path: string, step: number) => void;
  /** The screen open beside the step (`jsurf`), and the panel that shows it. */
  surface: string | null;
  inspect?: JSX.Element;
  onSurface: (id: string | null) => void;
  onOpenCite: (file: string, line?: number) => void;
  /** Back to every scenario (the crumb, and Esc in the view). */
  onClose: () => void;
}) {
  let lanes!: HTMLDivElement;
  let band!: HTMLDivElement;
  let stepBox: HTMLDivElement | undefined;
  let sideBox: HTMLDivElement | undefined;
  const surfaces = createMemo(() => new Map(props.map.surfaces.map((s) => [s.id, s])));
  const name = (id?: string) => (id ? surfaces().get(id)?.title ?? id : "–");
  const url = (src: string) => assetUrl(props.rootPath, props.map.file, src);
  const clampStep = (p: JourneyPath, n: number) => Math.max(1, Math.min(n, p.steps.length + 1));
  const atEnd = () => props.step > props.path.steps.length;
  const facts = (p: JourneyPath) => props.map.analysis?.scenarios.find((x) => x.id === props.scenario.id)?.paths.find((x) => x.id === p.id);
  const pathById = (id: string) => props.scenario.paths.find((p) => p.id === id);
  const cardEl = (pid: string, n: number) => lanes?.querySelector<HTMLElement>(`[data-journey-card="${CSS.escape(pid)}:${n}"]`) ?? null;

  // Keep a card in view inside the lanes, clear of the sticky lane names; never scroll the page.
  const reveal = (card: HTMLElement | null) => {
    if (!card) return;
    const head = lanes.querySelector<HTMLElement>(".jr-lane-head")?.offsetWidth ?? 0;
    const box = lanes.getBoundingClientRect();
    const r = card.getBoundingClientRect();
    if (r.left < box.left + head + 8 || r.right > box.right - 8) {
      const mid = box.left + head + (box.width - head) / 2;
      lanes.scrollBy({ left: r.left + r.width / 2 - mid });
    }
  };

  // The step's detail sits under its card, clamped to the band; the open screen takes whichever side has room.
  const [spot, setSpot] = createSignal({ left: 0, side: 0, notch: 40, notched: true });
  const place = () => {
    const card = cardEl(props.path.id, props.step);
    if (!card || !band || !stepBox) return;
    const pad = 16;
    const gap = 12;
    const br = band.getBoundingClientRect();
    const cr = card.getBoundingClientRect();
    const w = band.clientWidth - pad * 2;
    const bw = stepBox.offsetWidth;
    const sideEl = sideBox?.isConnected ? sideBox : undefined;
    const sw = sideEl?.offsetWidth ?? 0;
    let left = Math.max(0, Math.min(cr.left - br.left - pad - 1, w - bw));
    let side = 0;
    if (sideEl) {
      if (left + bw + gap + sw <= w) side = left + bw + gap;
      else if (left - gap - sw >= 0) side = left - gap - sw;
      else {
        side = Math.max(0, w - sw);
        left = Math.max(0, side - gap - bw);
      }
    }
    const notch = cr.left + cr.width / 2 - br.left - pad - left;
    setSpot({ left: Math.round(left), side: Math.round(side), notch: Math.round(Math.max(18, Math.min(bw - 18, notch))), notched: notch >= 10 && notch <= bw - 10 });
  };
  createEffect(
    on(
      () => [props.path.id, props.step, props.surface, !!props.inspect] as const,
      () => {
        reveal(cardEl(props.path.id, props.step));
        place();
      },
    ),
  );
  onMount(() => {
    const ro = new ResizeObserver(() => place());
    ro.observe(band);
    if (stepBox) ro.observe(stepBox);
    onCleanup(() => ro.disconnect());
  });

  // Preview: a pointer resting on another card shows that step over the page; the selection and the URL stay.
  const [preview, setPreview] = createSignal<Preview | null>(null);
  let openT = 0;
  let closeT = 0;
  const stopTimers = () => {
    window.clearTimeout(openT);
    window.clearTimeout(closeT);
  };
  const hidePreview = () => {
    stopTimers();
    setPreview(null);
  };
  const showPreview = (pid: string, n: number, how: Preview["how"]) => {
    const card = cardEl(pid, n);
    if (!card) return;
    const r = card.getBoundingClientRect();
    const width = 440;
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8));
    const below = window.innerHeight - r.bottom;
    setPreview(below > 300 || below > r.top ? { path: pid, step: n, how, left, top: r.bottom + 6 } : { path: pid, step: n, how, left, bottom: window.innerHeight - r.top + 6 });
  };
  const onCardEnter = (pid: string, n: number) => {
    stopTimers();
    const p = pathById(pid);
    const s = p?.steps[n - 1];
    const selected = pid === props.path.id && n === props.step;
    if (!p || !s || selected || !stepHasMore(props.scenario, s)) {
      if (preview()?.how === "hover") closeT = window.setTimeout(hidePreview, PREVIEW_CLOSE_MS);
      return;
    }
    const cur = preview();
    if (cur && cur.path === pid && cur.step === n) return;
    openT = window.setTimeout(() => showPreview(pid, n, "hover"), cur ? 0 : PREVIEW_OPEN_MS);
  };
  const onCardLeave = (e: PointerEvent) => {
    window.clearTimeout(openT);
    const to = e.relatedTarget as Node | null;
    if (preview()?.how === "hover" && !(to instanceof Node && document.querySelector("[data-journey-preview]")?.contains(to))) {
      closeT = window.setTimeout(hidePreview, PREVIEW_CLOSE_MS);
    }
  };
  // Space: preview where the open path ends (its break, or its last step) without moving the selection.
  const togglePreviewEnd = () => {
    if (preview()?.how === "key") return hidePreview();
    const p = props.path;
    const n = p.outcome_step ?? p.steps.length;
    if (!n || n === props.step) return;
    reveal(cardEl(p.id, n));
    showPreview(p.id, n, "key");
  };
  const pick = (pid: string, n: number) => {
    hidePreview();
    props.onPick(pid, n);
  };
  // A new selection, scenario or path closes a preview that pointed at the old one.
  createEffect(on(() => [props.scenario.id, props.path.id, props.step] as const, () => hidePreview(), { defer: true }));
  onCleanup(stopTimers);

  // Keys the strip owns. Esc closes a preview first (capturing, ahead of the view's Esc); the rest leave text
  // fields, menus, dialogs, the lightbox and the code viewer alone.
  const onKey = (e: KeyboardEvent) => {
    if (e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey) return;
    const t = e.target instanceof Element ? e.target : null;
    if (t?.closest("input, textarea, select, [contenteditable], [role=listbox], [role=menu], [role=dialog], .jr-lightbox")) return;
    if (document.querySelector("[data-journey-lightbox], [data-code-file]") || new URLSearchParams(window.location.search).has("code")) return;
    if (e.key === "Escape") {
      if (!preview()) return;
      hidePreview();
    } else if (e.shiftKey) return;
    else if (e.key === " ") togglePreviewEnd();
    else if (e.key === "s" || e.key === "S") {
      const at = props.path.steps[props.step - 1]?.at;
      if (!at) return;
      hidePreview();
      props.onSurface(props.surface === at ? null : at);
    } else if (e.key === "o" || e.key === "O") {
      const c = props.path.steps[props.step - 1]?.cites?.find((x) => x.file && x.found !== false);
      if (!c) return;
      hidePreview();
      props.onOpenCite(c.file!, c.line ?? undefined);
    } else return;
    e.preventDefault();
    e.stopPropagation();
  };
  onMount(() => window.addEventListener("keydown", onKey, true));
  onCleanup(() => window.removeEventListener("keydown", onKey, true));

  // Everything the scenario says about itself, one click from the brief: the story, every expectation, wrong turn
  // and gap.
  const [briefOpen, setBriefOpen] = createSignal<{ top: number; left: number } | null>(null);
  let briefBtn: HTMLButtonElement | undefined;
  let briefPop: HTMLDivElement | undefined;
  const closeBrief = (e: PointerEvent) => {
    const t = e.target as Node;
    if (!briefPop?.contains(t) && !briefBtn?.contains(t)) setBriefOpen(null);
  };
  createEffect(() => {
    if (!briefOpen()) return;
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setBriefOpen(null);
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("pointerdown", closeBrief, true);
    window.addEventListener("keydown", esc, true);
    onCleanup(() => {
      window.removeEventListener("pointerdown", closeBrief, true);
      window.removeEventListener("keydown", esc, true);
    });
  });
  const gaps = () => {
    const wide = (props.map.gaps ?? []).filter((g) => g.scenarios?.includes(props.scenario.id));
    const named = new Set(wide.map((g) => g.title));
    return [...wide, ...(props.scenario.gaps ?? []).filter((g) => !named.has(g)).map((title) => ({ title, detail: undefined as string | undefined }))];
  };
  const firstTurn = () => props.scenario.wrong_turns?.[0];
  const expectLine = () => props.scenario.expect.map((x) => [x.value, x.where].filter(Boolean).join(" · ")).join("; ");

  const previewPath = () => (preview() ? pathById(preview()!.path) : undefined);

  return (
    <div class="jr-strip" data-journey-strip={props.scenario.id}>
      <JourneyScenarioNav
        scenario={props.scenario}
        number={props.number}
        total={props.total}
        scenarios={props.map.scenarios}
        onScenarioPick={props.onScenarioPick}
        onClose={props.onClose}
        onScenarioStep={props.onScenarioStep}
      />
      <div class="jr-head">
        <div class="jr-brief" data-journey-brief>
          <div class="jr-brief-line">
            <span class="jr-verdict-label">Asks</span>
            <span class="jr-brief-text">
              <Show when={props.scenario.question} fallback={<span class="jr-muted">–</span>}>
                <span class="jr-brief-q">“{props.scenario.question}”</span>
              </Show>
              <Show when={props.scenario.who}>
                <span class="jr-muted"> · {props.scenario.who}</span>
              </Show>
            </span>
            <button
              type="button"
              ref={briefBtn}
              class="jr-tool jr-brief-more"
              classList={{ "jr-tool-on": !!briefOpen() }}
              aria-expanded={!!briefOpen()}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                if (briefOpen()) return setBriefOpen(null);
                const r = briefBtn!.getBoundingClientRect();
                setBriefOpen({ top: r.bottom + 4, left: Math.max(8, r.right - 520) });
              }}
              title="The scenario's story, every expected result, wrong turn and gap"
              data-journey-brief-more
            >
              Story
            </button>
          </div>
          <div class="jr-brief-line">
            <span class="jr-verdict-label">Expects</span>
            <span class="jr-brief-text">
              <Show when={props.scenario.expect.length} fallback={<span class="jr-muted">–</span>}>
                {/* The recorded test result first, so a long expectation never cuts it off. */}
                <For each={props.scenario.expect.filter((x) => x.test)}>
                  {(x) => (
                    <span
                      class={`jr-evidence jr-evidence-${x.evidence?.state ?? "none"}`}
                      title={`${evidenceText(x)} · ${x.test}${x.fixture ? ` · fixture ${x.fixture}` : ""}${x.evidence?.why ? ` · ${x.evidence.why}` : ""}`}
                      data-journey-expect-evidence={x.evidence?.state ?? "none"}
                    >
                      {EVIDENCE_WORD[x.evidence?.state ?? "none"]}
                      {" · "}
                    </span>
                  )}
                </For>
                <b>{expectLine()}</b>
              </Show>
            </span>
          </div>
          <div class="jr-brief-line">
            <span class="jr-verdict-label">Wrong turn</span>
            <span class="jr-brief-turn">
              <Show when={firstTurn()} fallback={<span class="jr-muted">{gaps().length ? `None named · ${gaps().length} gap${gaps().length === 1 ? "" : "s"}` : "–"}</span>}>
                {(w) => (
                  <>
                    <WrongTurnIcon />
                    <span class="jr-brief-clamp">
                      {w().turn}
                      <Show when={w().cost}>
                        <span class="jr-muted"> → </span>
                        <span class="jr-brief-cost">{w().cost}</span>
                      </Show>
                      <Show when={(props.scenario.wrong_turns?.length ?? 0) > 1}>
                        <span class="jr-muted"> · {props.scenario.wrong_turns!.length - 1} more</span>
                      </Show>
                    </span>
                  </>
                )}
              </Show>
            </span>
          </div>
        </div>
        <JourneyVerdict map={props.map} scenario={props.scenario} path={props.path} onPick={pick} />
      </div>
      <div class="jr-lanes" ref={lanes} onScroll={() => (place(), preview()?.how === "hover" && hidePreview())}>
        {/* One grid column as wide as the longest lane, so every lane's sticky name stays put while they scroll. */}
        <div class="jr-lanes-grid">
          <For each={props.scenario.paths}>
            {(p) => {
              const sum = () => pathSummary(p);
              const issues = () => stepProblems(props.map, props.scenario.id, p.id);
              const f = () => facts(p);
              const stale = () => new Set((props.map.analysis?.scenarios.find((x) => x.id === props.scenario.id)?.stale_steps ?? []).filter((x) => x.path === p.id).map((x) => x.step));
              const current = () => p.id === props.path.id;
              const breakAt = () => (p.outcome ? p.outcome_step ?? null : null);
              return (
                <div class={`jr-lane jr-kind-${p.kind}`} classList={{ "jr-lane-current": current() }} data-journey-lane={p.id}>
                  <div class="jr-lane-head">
                    <button type="button" class="jr-lane-name" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(p.id, clampStep(p, props.step))} title={`Show ${p.name}`} data-journey-lane-name={p.id}>
                      <span class="jr-dot" />
                      <span class="jr-lane-title">{p.name}</span>
                    </button>
                    <span class="jr-lane-meta">
                      <Show when={p.user === "power"}>
                        <span class="jr-muted" data-journey-lane-user>power user · </span>
                      </Show>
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
                    {/* The path's funnel: one tick per step, as tall as the share still on the path after it. A tick
                        selects its step; the break and the biggest drop are red. */}
                    <span class="jr-funnel">
                      <For each={f()?.survival ?? []}>
                        {(left, i) => (
                          <button
                            type="button"
                            class="jr-funnel-bar"
                            classList={{
                              "jr-funnel-drop": breakAt() === i() + 1 || (!breakAt() && f()?.biggest_loss?.step === i() + 1),
                              "jr-funnel-on": current() && props.step === i() + 1,
                              "jr-funnel-unknown": left == null,
                            }}
                            style={left == null ? undefined : { "--h": `${Math.max(1, Math.round(left * 16))}px` }}
                            onMouseDown={(e) => e.preventDefault()}
                            onClick={() => pick(p.id, i() + 1)}
                            aria-label={`Step ${i() + 1}: ${left == null ? "no estimate yet" : `${pct(left)} still on the path`}`}
                            title={`Step ${i() + 1}: ${left == null ? "no estimate yet" : `${pct(left)} still on the path`}`}
                            data-journey-tick={`${p.id}:${i() + 1}`}
                          />
                        )}
                      </For>
                    </span>
                    <Show
                      when={breakAt()}
                      fallback={
                        <Show when={f()?.biggest_loss} fallback={<span class="jr-lane-worst">{"\u00a0"}</span>}>
                          {(l) => (
                            <button type="button" class="jr-lane-worst jr-lane-jump" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(p.id, l().step)} data-journey-drop={`${p.id}:${l().step}`}>
                              Biggest drop <b class="tabular-nums">step {l().step}</b> · {Math.round(l().lost * 100)} of 100
                            </button>
                          )}
                        </Show>
                      }
                    >
                      {(n) => (
                        <button type="button" class="jr-lane-worst jr-lane-jump" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(p.id, n())} data-journey-drop={`${p.id}:${n()}`}>
                          Breaks at <b class="jr-lane-break tabular-nums">step {n()}</b>
                        </button>
                      )}
                    </Show>
                  </div>
                  <div class="jr-cards">
                    <For each={p.steps}>
                      {(s, i) => {
                        const n = () => i() + 1;
                        const problem = () => issues().get(n());
                        // The card where the path loses the most people, the same step the verdict and the funnel name.
                        const worst = () => !breakAt() && f()?.biggest_loss?.step === n();
                        const breaks = () => breakAt() === n();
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
                              classList={{
                                "jr-card-on": on(),
                                "jr-card-adds": !!s.adds,
                                "jr-card-worst": worst(),
                                "jr-card-break": breaks(),
                                "jr-card-after": !!breakAt() && n() > breakAt()!,
                                "jr-card-stale": stale().has(n()),
                                "jr-card-previewed": preview()?.path === p.id && preview()?.step === n(),
                              }}
                              onMouseDown={(e) => e.preventDefault()}
                              onClick={() => pick(p.id, n())}
                              onPointerEnter={() => onCardEnter(p.id, n())}
                              onPointerLeave={onCardLeave}
                              data-journey-card={`${p.id}:${n()}`}
                              data-journey-card-more={stepHasMore(props.scenario, s) ? "" : undefined}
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
                                <Show
                                  when={breaks()}
                                  fallback={
                                    <span class={`jr-card-est jr-odds-${stepTone(s)}`} data-journey-step-outcome={s.outcome ?? undefined}>
                                      {worst() ? "▼ " : ""}
                                      {stepText(s)}
                                    </span>
                                  }
                                >
                                  <span class="jr-card-badge" data-journey-step-outcome={s.outcome ?? undefined}>
                                    {s.outcome === "blocked" ? "Not possible" : "Wrong"}
                                  </span>
                                </Show>
                              </span>
                              <span class="jr-card-do">
                                <Verbs verbs={s.verbs} table={props.map.verbs} docs={props.map.verb_docs} /> {s.do}
                              </span>
                              <span class="jr-card-see">{s.see ?? "\u00a0"}</span>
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
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => pick(p.id, p.steps.length + 1)}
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
        <span>% on a card: the estimated chance a read-in person gets that step right</span>
        <span>Ticks by a path's name: the share still on the path; click one to open its step</span>
        <span>
          <span class="jr-odds jr-odds-lo">under 40%</span> · <span class="jr-odds jr-odds-mid">under 70%</span>
        </span>
        <span>▼ where the path loses the most people</span>
        <span>
          <span class="jr-legend-q">?</span> a move the map has no transition for
        </span>
        <span>←/→ step · ↑/↓ path · j/k scenario · Space where it ends · S screen · O code · Esc back</span>
      </p>

      <div class="jr-band" ref={band} data-journey-band>
        <div class="jr-band-track" style={{ "--jr-notch": `${spot().notch}px` }}>
          <div
            ref={stepBox}
            class="jr-detail"
            classList={{ "jr-detail-notched": spot().notched, "jr-detail-shots": !atEnd() && !!props.path.steps[props.step - 1]?.shots.length }}
            style={{ transform: `translateX(${spot().left}px)` }}
            data-journey-detail={`${props.path.id}:${props.step}`}
          >
            <div class="jr-detail-nav">
              <button type="button" class="jr-tool jr-tool-icon" disabled={props.step <= 1} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(props.path.id, props.step - 1)} title="Previous step (←)" data-journey-prev>
                <ChevronLeft size={14} />
              </button>
              <button type="button" class="jr-tool jr-tool-icon" disabled={atEnd()} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(props.path.id, props.step + 1)} title="Next step (→)" data-journey-next>
                <ChevronRight size={14} />
              </button>
            </div>
            <Show
              when={!atEnd()}
              fallback={
                <div class="jr-sd" data-journey-step-detail={`${props.path.id}:end`}>
                  <div class="jr-sd-head">
                    <span class="jr-muted tabular-nums">End of the path · {props.path.name}</span>
                  </div>
                  <p class="jr-sd-do">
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
                  <Show when={props.path.end_shots.length}>
                    <div class="jr-sd-shots">
                      <For each={props.path.end_shots}>{(shot) => <ShotFigure shot={shot} alt="At the end" url={url} />}</For>
                    </div>
                  </Show>
                </div>
              }
            >
              <JourneyStepDetail
                map={props.map}
                rootPath={props.rootPath}
                scenario={props.scenario}
                path={props.path}
                step={props.step}
                lit={props.lit}
                mode="detail"
                inspecting={props.surface}
                onSurface={(id) => (hidePreview(), props.onSurface(id))}
                onOpenCite={props.onOpenCite}
              />
            </Show>
          </div>
          <Show when={props.inspect && props.surface}>
            <div ref={(el) => ((sideBox = el), queueMicrotask(place))} class="jr-inspect" style={{ transform: `translateX(${spot().side}px)` }} data-journey-inspect={props.surface!} data-journey-inspect-foreign={props.surface !== props.path.steps[props.step - 1]?.at ? "" : undefined}>
              <div class="jr-inspect-label">
                <span>
                  Inspecting screen
                  <Show when={props.surface !== props.path.steps[props.step - 1]?.at}>
                    <span class="jr-muted"> (not this step's)</span>
                  </Show>
                </span>
                <button type="button" class="jr-tool" onMouseDown={(e) => e.preventDefault()} onClick={() => props.onSurface(null)} data-journey-inspect-back>
                  Back to step {props.step} <kbd class="jr-kbd">Esc</kbd>
                </button>
              </div>
              {props.inspect}
            </div>
          </Show>
        </div>
      </div>

      <Show when={preview() && previewPath()}>
        <Portal>
          <div
            class="jr-preview"
            style={{ left: `${preview()!.left}px`, top: preview()!.top != null ? `${preview()!.top}px` : undefined, bottom: preview()!.bottom != null ? `${preview()!.bottom}px` : undefined }}
            onPointerEnter={() => window.clearTimeout(closeT)}
            onPointerLeave={() => preview()?.how === "hover" && (closeT = window.setTimeout(hidePreview, PREVIEW_CLOSE_MS))}
            data-journey-preview={`${preview()!.path}:${preview()!.step}`}
          >
            <JourneyStepDetail
              map={props.map}
              rootPath={props.rootPath}
              scenario={props.scenario}
              path={previewPath()!}
              step={preview()!.step}
              lit={props.lit}
              mode="preview"
              onSurface={(id) => (hidePreview(), props.onSurface(id))}
              onOpenCite={(f, l) => (hidePreview(), props.onOpenCite(f, l))}
            />
            <p class="jr-preview-foot jr-muted">
              Preview · step {props.step} stays selected · click the card to select it
              <button type="button" class="jr-tool jr-tool-icon" onMouseDown={(e) => e.preventDefault()} onClick={hidePreview} aria-label="Close the preview" title="Close (Esc)">
                <X size={12} />
              </button>
            </p>
          </div>
        </Portal>
      </Show>

      <Show when={briefOpen()}>
        {(at) => (
          <Portal>
            <div ref={briefPop} class="jr-brief-pop" style={{ top: `${at().top}px`, left: `${at().left}px` }} data-journey-brief-pop>
              <h3 class="jr-brief-pop-title">{props.scenario.title}</h3>
              <Show when={props.scenario.who}>
                <p class="jr-muted jr-small">{props.scenario.who}</p>
              </Show>
              <Show when={props.scenario.question}>
                <p>“{props.scenario.question}”</p>
              </Show>
              <Show when={props.scenario.story}>
                <p class="jr-small">{props.scenario.story}</p>
              </Show>
              <Show when={props.scenario.expect.length}>
                <h4 class="rail-h">Expected</h4>
                <For each={props.scenario.expect}>
                  {(x) => (
                    <div class="jr-expect">
                      <div>
                        <span class="jr-expect-v">{x.value}</span>
                        <Show when={x.where}>
                          <span class="jr-muted jr-small"> · {x.where}</span>
                        </Show>
                      </div>
                      <Show when={x.means}>
                        <div class="jr-muted jr-small">{x.means}</div>
                      </Show>
                    </div>
                  )}
                </For>
              </Show>
              <Show when={props.scenario.wrong_turns?.length}>
                <h4 class="rail-h">Wrong turns</h4>
                <For each={props.scenario.wrong_turns}>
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
              </Show>
              <Show when={gaps().length}>
                <h4 class="rail-h">Gaps</h4>
                <For each={gaps()}>
                  {(g) => (
                    <div class="jr-expect jr-noted">
                      <GapIcon />
                      <div class="min-w-0">
                        <div>{g.title}</div>
                        <Show when={g.detail}>
                          <div class="jr-muted jr-small">{g.detail}</div>
                        </Show>
                      </div>
                    </div>
                  )}
                </For>
              </Show>
            </div>
          </Portal>
        )}
      </Show>
    </div>
  );
}

