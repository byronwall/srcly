import { For, Show, createEffect, createMemo, createResource, createSignal, on, onCleanup, onMount } from "solid-js";
import { lens } from "./lens";
import { openLightbox } from "./shots";
import { assetUrl, type JourneyMap, type ViewState } from "./model";
import { hover, reading, setHover, tier } from "./viewport";
import { Gesture, Letter, PaneStrip, Value, onWhat, paneHover, wayBackKey } from "./ViewportMarks";

// The window sheet (`jmode=states`): every state of a dense app as its own screenshot, with what changed since the
// state before it in full color and the rest as pale ink. Under each: what its panes say is picked, the move that
// opens it and the way back. A picked finding (`jfind`) puts its results there instead, and fades the windows it does
// not touch. A window whose panes disagree takes two places and says each answer. Arrow keys move the selected window
// (`jstate`), Enter opens its screenshot.

const MARK_TEXT = { pick: "marks the pick", other: "shows another pick", nothing: "does not mark the pick", unsaid: "the map does not say what it marks" } as const;

/** One state's window with no screenshot: panes at their places, an overlay floating over them. */
export function StateWindow(props: { map: JourneyMap; state: ViewState }) {
  const at = (...places: string[]) => props.map.viewport!.panes.filter((p) => places.includes(p.at) && props.state.shows[p.id]);
  const title = (pane: string) => props.map.surfaces.find((s) => s.id === props.state.shows[pane])?.title ?? props.state.shows[pane];
  const Pane = (p: { id: string }) => {
    const mark = () => props.state.marks[p.id];
    return (
      <div class="jr-pane" classList={{ "jr-pane-changed": props.state.changed.includes(p.id) }} title={[title(p.id), mark() ? MARK_TEXT[mark()] : null].filter(Boolean).join(": ")} data-journey-window-pane={p.id}>
        <span class="jr-pane-title">{title(p.id)}</span>
      </div>
    );
  };
  const strip = (cls: string, ...places: string[]) => (
    <Show when={at(...places).length}>
      <div class={cls}>
        <For each={at(...places)}>{(p) => <Pane id={p.id} />}</For>
      </div>
    </Show>
  );
  return (
    <div class="jr-window">
      {strip("jr-window-strip", "top")}
      <div class="jr-window-row">
        {strip("jr-window-side", "left")}
        {/* A window of charts side by side: a grid, so each keeps a whole line for its name. */}
        {strip(`jr-window-main${at("main").length > 2 ? " jr-window-grid" : ""}`, "main")}
        {strip("jr-window-side", "right")}
      </div>
      {strip("jr-window-strip", "bottom")}
      {strip("jr-window-over", "over")}
    </div>
  );
}

/** The screenshot with what changed standing out, or the drawn window when there is none. */
function WindowPicture(props: { map: JourneyMap; rootPath: string; state: ViewState }) {
  const url = (s: ViewState | undefined) => (s?.shots[0] ? assetUrl(props.rootPath, props.map.file, s.shots[0].src) : null);
  const before = () => reading(props.map).byId.get(props.state.from ?? "");
  const [made] = createResource(
    () => (url(props.state) ? { url: url(props.state)!, before: url(before()) } : null),
    (k) => lens(k.url, k.before),
  );
  const got = () => (made.error ? undefined : made());
  // The picture is kept for the next visit, so each card draws its own copy.
  const copy = (from: () => HTMLCanvasElement, width: number, height: number) => {
    const c = (<canvas width={width} height={height} aria-hidden="true" />) as HTMLCanvasElement;
    createEffect(() => c.getContext("2d")!.drawImage(from(), 0, 0, width, height));
    return c;
  };
  return (
    <Show when={url(props.state) && !made.error} fallback={<StateWindow map={props.map} state={props.state} />}>
      <Show when={got()}>
        {(l) => (
          <>
            {copy(() => l().canvas, 880, 550)}
            <Show when={l().changed.length}>
              <svg class="vp-changed" viewBox="0 0 880 550" aria-hidden="true">
                <For each={l().changed}>{(b) => <><rect class="vp-changed-halo" x={b.x * 880} y={b.y * 550} width={b.w * 880} height={b.h * 550} rx="4" /><rect x={b.x * 880} y={b.y * 550} width={b.w * 880} height={b.h * 550} rx="4" /></>}</For>
              </svg>
            </Show>
            <Show when={l().at}>
              {(at) => (
                <span class="vp-locator" title="A close-up: the box is the part shown">
                  {copy(() => l().whole!, 128, 80)}
                  <i style={{ left: `${at().x * 100}%`, top: `${at().y * 100}%`, width: `${at().w * 100}%`, height: `${at().h * 100}%` }} />
                </span>
              )}
            </Show>
          </>
        )}
      </Show>
    </Show>
  );
}

const MIN_CARD = 236;
const MAX_CARD = 460;
const GAP_X = 16;
const GAP_Y = 14;
const PAD = 14;
/** The title, the pane strip and the three lines: fixed, so a card's height never depends on what it says. */
const TEXT_H = 24 + 12 + 54;

export default function JourneyStates(props: { map: JourneyMap; rootPath: string; state: string | null; finding: string | null; onState: (id: string | null) => void }) {
  const r = () => reading(props.map);
  let host!: HTMLDivElement;
  const [size, setSize] = createSignal({ w: 1000, h: 800 });
  onMount(() => {
    const watch = new ResizeObserver(() => setSize({ w: host.clientWidth, h: host.clientHeight }));
    watch.observe(host);
    onCleanup(() => (watch.disconnect(), setHover({})));
  });
  const split = createMemo(() => new Set(r().states.filter((s) => r().answers(s).length > 1).map((s) => s.id)));
  // The largest cards that show every window at once; else the smallest that still read, and a scroll.
  const grid = createMemo(() => {
    const room = size().w - PAD * 2;
    const most = Math.max(1, Math.floor((room + GAP_X) / (MIN_CARD + GAP_X)));
    const width = (cols: number) => Math.floor(Math.min(MAX_CARD, (room - GAP_X * (cols - 1)) / cols));
    for (let cols = 1; cols < most; cols++) {
      const rows = Math.ceil((r().states.length + (cols > 1 ? split().size : 0)) / cols);
      if (rows * (width(cols) / 1.6 + TEXT_H + GAP_Y) - GAP_Y + PAD * 2 <= size().h) return { cols, w: width(cols) };
    }
    return { cols: most, w: width(most) };
  });

  const finding = createMemo(() => r().finding.get(props.finding ?? "") ?? null);
  const shown = createMemo(() => r().finding.get(hover().finding ?? "") ?? finding());
  const results = createMemo(() => (finding() ? r().results(r().actionsOf(finding()!)) : []));
  const picked = () => (r().byId.has(props.state ?? "") ? props.state : null);

  createEffect(
    on([picked, () => props.finding], ([s]) => {
      const el = s ? host.querySelector(`[data-journey-state="${CSS.escape(s)}"]`) : null;
      el?.scrollIntoView({ block: "nearest" });
    }, { defer: true }),
  );

  const onKey = (e: KeyboardEvent) => {
    if (e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
    const t = e.target instanceof Element ? e.target : null;
    if (t?.closest("input, textarea, select, button, [contenteditable], [role=radiogroup], [role=separator], [role=dialog], [role=menu]") || document.querySelector("[data-journey-lightbox], [role=dialog]")) return;
    const cards = [...host.querySelectorAll<HTMLElement>("[data-journey-state]")];
    const i = cards.findIndex((c) => c.dataset.journeyState === picked());
    let to = i;
    if (e.key === "Enter" && i >= 0) {
      const shot = r().byId.get(picked()!)!.shots[0];
      if (!shot) return;
      e.preventDefault();
      return openLightbox(assetUrl(props.rootPath, props.map.file, shot.full ?? shot.src));
    }
    if (e.key === "ArrowRight") to = i + 1;
    else if (e.key === "ArrowLeft") to = i < 0 ? 0 : i - 1;
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const at = cards[i];
      const down = e.key === "ArrowDown";
      // The nearest card in the next line, by its left edge: a wide card leaves no gap to fall into.
      const line = at && cards.filter((c) => (down ? c.offsetTop > at.offsetTop : c.offsetTop < at.offsetTop));
      const top = line?.length ? (down ? line[0] : line[line.length - 1]).offsetTop : null;
      const near = line?.filter((c) => c.offsetTop === top).sort((a, b) => Math.abs(a.offsetLeft - at.offsetLeft) - Math.abs(b.offsetLeft - at.offsetLeft))[0];
      to = at ? (near ? cards.indexOf(near) : i) : 0;
    } else return;
    e.preventDefault();
    const next = cards[Math.max(0, Math.min(cards.length - 1, to))]?.dataset.journeyState;
    if (next && next !== picked()) props.onState(next);
  };
  onMount(() => window.addEventListener("keydown", onKey));
  onCleanup(() => window.removeEventListener("keydown", onKey));

  /** The windows on the way to the one pointed at (else the picked one), and those it leads to. */
  const path = createMemo(() => {
    const at = hover().state ?? picked();
    if (!at || !r().byId.has(at)) return null;
    return { on: new Set([...r().pathTo(at).map((x) => x.state), at]), to: new Set(r().next(at).map((n) => r().states[n - 1].id)) };
  });

  const Card = (p: { s: ViewState }) => {
    const s = p.s;
    const found = () => r().found.get(s.id)!;
    const trouble = () => r().trouble(s.id);
    const answers = () => r().answers(s);
    const panes = () => r().v.panes.filter((x) => s.shows[x.id]);
    const marked = () => panes().filter((x) => s.marks[x.id] === "pick").length;
    const into = () => r().wayIn(s);
    const next = () => r().next(s.id);
    const wide = () => split().has(s.id) && grid().cols > 1;
    /** Where this window comes in the picked finding's evidence, as the panel numbers it. */
    const steps = () => (finding() ? finding()!.evidence.map((e, i) => (e.state === s.id ? i + 1 : 0)).filter(Boolean) : []);
    const here = () => results().flatMap((x) => [...new Set(x.actions.filter((a) => a.states.includes(s.id)).map((a) => a.in))].map((on) => ({ x, on })));
    const lines = () => [
      ...here().slice(0, 3).map(({ x, on }) => () => (
        <p class="vp-line" title={`${r().name(on)}: ${x.does}`} data-journey-result={x.letter}>
          <Letter r={x} />
          <span class="vp-cut"><b>{r().name(on)}</b> {x.does}</span>
        </p>
      )),
      () => (
        <p class="vp-line">
          <Show
            when={s.pick}
            fallback={
              <Show when={trouble().some((f) => f.rule === "pick-lost")} fallback={<span class="vp-quiet">{s.pick === false ? "Nothing picked" : "Pick not said"}</span>}>
                <span class="vp-bad">Pick lost on the way in</span>
              </Show>
            }
          >
            <Value r={r()} text={s.pick as string} />
            <Show when={!wide()} fallback={<span class="vp-quiet">picked last</span>}>
            <span class={trouble().some((f) => f.rule === "pick-not-marked") ? "vp-bad" : "vp-quiet"}>in {marked()} of {panes().length} panes</span>
            </Show>
          </Show>
          <Show when={next().length}>
            <span class="vp-next" title={`Leads to ${next().map((n) => r().states[n - 1].title).join(", ")}`}>
              → {next().slice(0, 5).join(" ")}
              {next().length > 5 ? ` +${next().length - 5}` : ""}
            </span>
          </Show>
        </p>
      ),
      () => (
        <p class="vp-line">
          <Show when={into()} fallback={<span class="vp-quiet">{s.from ? `From ${r().no.get(s.from)}, move not recorded` : "Where the app opens"}</span>}>
            {(w) => (
              <>
                <span class="vp-quiet vp-keep">{r().no.get(w().from)} →</span>
                <Gesture do={w().action.do} />
                <span class="vp-cut" title={[w().action.do, w().action.object].filter(Boolean).join(" ")}>{onWhat(w().action)}</span>
              </>
            )}
          </Show>
        </p>
      ),
      () => (
        <p class="vp-line">
          <Show when={into()}>
            {(w) => {
              const back = () => w().action.back;
              return (
                <Show when={back() !== false} fallback={<span class="vp-bad">↩ No way back</span>}>
                  <span class="vp-quiet vp-keep">↩</span>
                  <Show when={typeof back() === "string"} fallback={<span class="vp-quiet">{back() ? "There is one" : "Way back not said"}</span>}>
                    <Show when={wayBackKey(back() as string)} fallback={<span class="vp-cut" title={back() as string}>{back()}</span>}>
                      {(k) => <Gesture do={k()} />}
                    </Show>
                  </Show>
                </Show>
              );
            }}
          </Show>
        </p>
      ),
    ].slice(0, 3);
    return (
      <div
        class="vp-card"
        classList={{
          "vp-wide": wide(),
          "vp-trouble": trouble().length > 0,
          "vp-picked": picked() === s.id,
          "vp-hovered": hover().state === s.id,
          "vp-on-path": !!path()?.on.has(s.id),
          "vp-leads": !!path()?.to.has(s.id) && !path()!.on.has(s.id),
          // Pointing at a finding frames its windows; only picking it sets the others back. A fade on hover read as disabled.
          "vp-touched": !!shown() && r().touches(shown()!, s.id),
          "vp-off": !!finding() && shown() === finding() && !r().touches(finding()!, s.id),
        }}
        id={`vp-card-${s.id}`}
        role="option"
        aria-selected={picked() === s.id}
        aria-label={[`${r().no.get(s.id)}. ${s.title}`, s.pick ? `picked: ${s.pick}` : null, answers().length > 1 ? `panes disagree: ${answers().map((a) => `${a.panes.join(", ")} show ${a.text}`).join("; ")}` : null, found().length ? `${found().length} findings` : null].filter(Boolean).join(". ")}
        onClick={() => props.onState(s.id)}
        onPointerEnter={() => setHover({ ...hover(), state: s.id })}
        onPointerLeave={() => setHover({ ...hover(), state: undefined })}
        data-journey-state={s.id}
      >
        <div class="vp-head">
          <Show when={steps().length}>
            <span class="vp-step-no" title={`Step ${steps().join(" and ")} of the finding open in the panel`} data-journey-evidence-no={steps().join(",")}>{steps().join(",")}</span>
          </Show>
          <span class="vp-no">{r().no.get(s.id)}</span>
          <span class="vp-title" title={s.title}>{s.title}</span>
          <Show when={found().length}>
            <span class="vp-ticks" title={`${found().length} finding${found().length === 1 ? "" : "s"}: ${[0, 1, 2].map((t) => ({ t, n: found().filter((f) => tier(f.rule) === t).length })).filter((x) => x.n).map((x) => `${x.n} ${["on the pick or the way back", "with two results", "with no hint"][x.t]}`).join(", ")}`} data-journey-state-count={found().length}>
              <For each={found()}>{(f) => <i class={`vp-tick-${tier(f.rule)}`} />}</For>
              <b>{found().length}</b>
            </span>
          </Show>
        </div>
        <div class="vp-picture">
          <WindowPicture map={props.map} rootPath={props.rootPath} state={s} />
        </div>
        <div class="vp-text">
          <PaneStrip r={r()} state={s} />
          <For each={lines()}>{(l) => l()}</For>
        </div>
        <Show when={wide()}>
          <div class="vp-answers" data-journey-answers-to-pick={answers().length}>
            <p>{answers().length} answers to “what is picked?”</p>
            <For each={answers()}>
              {(a) => (
                <div>
                  <i style={{ background: r().paint(a.text) }} />
                  <b title={a.text}>{a.text}</b>
                  <span title={a.panes.join(", ")}>{a.panes.join(", ")}</span>
                </div>
              )}
            </For>
            <Show when={panes().some((x) => s.marks[x.id] === "nothing")}>
              <div class="vp-answers-none">
                <i />
                <b>No mark</b>
                <span title={panes().filter((x) => s.marks[x.id] === "nothing").map((x) => r().name(s.shows[x.id])).join(", ")}>{panes().filter((x) => s.marks[x.id] === "nothing").map((x) => r().name(s.shows[x.id])).join(", ")}</span>
              </div>
            </Show>
          </div>
        </Show>
      </div>
    );
  };

  return (
    <div class="vp-wrap">
    <p class="vp-legend" data-journey-legend="">
      <span><i class="vp-key-box" /> changed since the window it comes from</span>
      <Show when={r().states.some((s) => r().trouble(s.id).length)}><span><i class="vp-key-box vp-key-trouble" /> pick lost or in doubt</span></Show>
      <span class="vp-legend-gap"><i class="vp-cell vp-cell-none" /> a pane, filled if it marks the pick</span>
      <span>2 → comes from</span>
      <span>→ 5 leads to</span>
      <span>↩ way back</span>
      <span><b class="vp-ticks"><i class="vp-tick-0" /><i class="vp-tick-1" /></b> findings</span>
    </p>
    <div
      ref={host}
      class="vp-sheet"
      style={{ "--vp-w": `${grid().w}px`, "--vp-cols": grid().cols }}
      role="listbox"
      tabIndex={0}
      aria-label="Windows"
      aria-activedescendant={picked() ? `vp-card-${picked()}` : undefined}
      onClick={(e) => e.target === e.currentTarget && props.onState(null)}
      {...paneHover}
      data-journey-states="ready"
    >
      <For each={r().states}>{(s) => <Card s={s} />}</For>
    </div>
    </div>
  );
}
