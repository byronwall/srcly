// The flow reader: one flow's whole call tree as one scroll in call order. The flow list picks
// the flow, the staircase shows each jump to another file, the code column reads every function
// once, and the "Get to par" rail says which merges shorten it. `fread=1` in the URL.
import { For, Show, createEffect, createMemo, createResource, createSignal, on, onCleanup, onMount, untrack } from "solid-js";
import { EyeOff, LayoutGrid } from "lucide-solid";
import "../../components/ui/toolbar.css";
import "./flows.css";
import { fetchFlowTree } from "../../symbols/api";
import type { FlowItem, FlowMap } from "../../symbols/contract";
import { PAGE, base, callsOf, score, stairs, type Layout } from "./model";
import { FlowStairs, STAIR_ROW } from "./FlowStairs";
import { CodeBlock, type FileState } from "./FlowCode";
import { ParRail } from "./ParRail";
import { readHtml, readText } from "./source";

const nf = new Intl.NumberFormat("en-US");
/** Under this width (of the reader) the staircase sits above the code. */
const STACK_PX = 700;
/** Under this width the "Get to par" rail opens over the code from the header. */
const RAIL_PX = 1180;
const LIST_W = 208;

export default function FlowReader(props: {
  rootPath: string;
  map: FlowMap;
  /** The whole group's layout: readers and together groups, as the grid counts them. */
  whole: Layout;
  /** The group's flows, ranked as the grid ranks them. */
  ranked: FlowItem[];
  flow: FlowItem;
  onSelect: (id: string) => void;
  onGrid: () => void;
}) {
  const [hideShared, setHideShared] = createSignal(true);
  const [full, setFull] = createSignal(false);
  const [flipped, setFlipped] = createSignal<ReadonlySet<number>>(new Set());
  const [unfolded, setUnfolded] = createSignal<ReadonlySet<number>>(new Set());
  const [openFolds, setOpenFolds] = createSignal<ReadonlySet<number>>(new Set());
  const [picked, setPicked] = createSignal<number | null>(null);
  const [spy, setSpy] = createSignal<number | null>(null);
  const [files, setFiles] = createSignal<Record<string, FileState>>({});
  const [railOpen, setRailOpen] = createSignal(false);
  const [shown, setShown] = createSignal(PAGE);

  const [tree, { refetch }] = createResource(() => ({ path: props.rootPath, id: props.flow.id }), fetchFlowTree);
  // Keep the last tree on screen while the next one loads, so a switch never blanks the view.
  const t = () => tree.latest;
  const stale = () => tree.loading && t()?.flow.id !== props.flow.id;

  const shared = (f: string) => (props.whole.readers.get(f) ?? 0) >= props.map.sharedAt;
  const tone = (f: string) => (shared(f) ? "var(--plc-on-disabled)" : props.whole.groupOf.has(f) ? "var(--plc-chart-6)" : "var(--plc-chart-1)");
  const sc = createMemo(() => score(props.map, props.whole, props.flow));
  const rows = () => t()?.rows ?? [];
  const st = createMemo(() => stairs(rows(), shared, hideShared(), openFolds()));
  const calls = createMemo(() => callsOf(rows()));
  /** Function id → index of the row that reads it. */
  const openAt = createMemo(() => new Map(rows().flatMap((r, i) => (r.state === "open" ? [[r.id, i] as const] : []))));
  const target = (i: number) => {
    const r = rows()[i];
    return r && r.state !== "cut" ? openAt().get(r.id) : undefined;
  };
  const blocks = createMemo(() => rows().flatMap((r, i) => (r.state === "open" ? [i] : [])));
  const functions = () => blocks().length || props.flow.functions;

  // A new flow starts at its top with nothing picked or opened.
  createEffect(
    on(
      () => t()?.flow.id,
      () => {
        setPicked(null);
        setSpy(blocks()[0] ?? null);
        setFlipped(new Set<number>());
        setUnfolded(new Set<number>());
        setOpenFolds(new Set<number>());
        if (scroller) scroller.scrollTop = 0;
        if (stairBox) stairBox.scrollTop = 0;
      },
    ),
  );
  // The list shows the current flow even when it ranks past the first page.
  createEffect(() => {
    const at = props.ranked.findIndex((f) => f.id === props.flow.id);
    if (at >= shown()) setShown(Math.ceil((at + 1) / PAGE) * PAGE);
  });

  // Each file the flow reads, fetched once and highlighted once (cached across flows).
  createEffect(() => {
    const tr = t();
    if (!tr) return;
    const root = props.rootPath;
    const need = [...new Set(tr.rows.filter((r) => r.state === "open").map((r) => r.file))];
    const have = untrack(files);
    for (const f of need) {
      if (have[f] && have[f].status !== "error") continue;
      setFiles((m) => ({ ...m, [f]: { status: "loading" } }));
      readText(root, f).then(
        (text) => {
          setFiles((m) => ({ ...m, [f]: { status: "ready", text } }));
          void readHtml(root, f, text).then((html) => html && setFiles((m) => ({ ...m, [f]: { status: "ready", text, html } })));
        },
        (e: unknown) => setFiles((m) => ({ ...m, [f]: { status: "error", error: e instanceof Error ? e.message : String(e) } })),
      );
    }
  });
  const lines = (f: string) => {
    const s = files()[f];
    return s?.status === "ready" ? s.text.length : undefined;
  };

  let root!: HTMLDivElement;
  let scroller!: HTMLDivElement;
  let stairBox: HTMLDivElement | undefined;
  const [width, setWidth] = createSignal(1200);
  const [height, setHeight] = createSignal(600);
  onMount(() => {
    const ro = new ResizeObserver(() => {
      setWidth(root.clientWidth);
      setHeight(scroller.clientHeight);
    });
    ro.observe(root);
    ro.observe(scroller);
    onCleanup(() => ro.disconnect());
  });
  const stacked = () => width() - LIST_W < STACK_PX;
  const railBeside = () => width() >= RAIL_PX;
  const nameW = () => (stacked() ? 200 : 150);

  const blockEl = (i: number) => scroller?.querySelector<HTMLElement>(`[data-code-index="${i}"]`);
  const jump = (i: number) => {
    const at = target(i);
    if (at === undefined) return;
    setPicked(at);
    const el = blockEl(at);
    if (!el) return;
    const top = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 8;
    scroller.scrollTo({ top });
  };
  // Scroll-spy: the function at the top of the code is marked in the staircase, which keeps it in view.
  // A few hundred rect reads per scroll event at most: cheap enough to do in the event.
  const onScroll = () => {
    const edge = scroller.getBoundingClientRect().top + 24;
    let cur: number | null = blocks()[0] ?? null;
    for (const el of scroller.querySelectorAll<HTMLElement>("[data-code-index]")) {
      if (el.getBoundingClientRect().top > edge) break;
      cur = Number(el.dataset.codeIndex);
    }
    setSpy(cur);
  };
  createEffect(
    on(spy, (i) => {
      if (i === null || !stairBox) return;
      const row = stairBox.querySelector<HTMLElement>(`[data-stair-index="${i}"]`);
      if (!row) return;
      // Only the staircase's own scroll moves: never the code's.
      const box = stairBox.getBoundingClientRect();
      const r = row.getBoundingClientRect();
      const head = 120;
      if (r.top < box.top + head) stairBox.scrollTop -= box.top + head - r.top;
      else if (r.bottom > box.bottom) stairBox.scrollTop += r.bottom - box.bottom + STAIR_ROW;
    }),
  );

  // Keys: j/k or ↑/↓ move through the functions, Enter reads the one picked, Esc goes back to the grid.
  const onKey = (e: KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || document.querySelector('[aria-modal="true"]')) return;
    const el = e.target as HTMLElement | null;
    if (el?.closest("input, textarea, select, [contenteditable=true], [role=dialog]")) return;
    const order = st().items.flatMap((s) => (s.kind === "row" && s.row.state === "open" ? [s.i] : []));
    if (e.key === "j" || e.key === "ArrowDown" || e.key === "k" || e.key === "ArrowUp") {
      if (!order.length) return;
      e.preventDefault();
      const by = e.key === "j" || e.key === "ArrowDown" ? 1 : -1;
      const from = picked() ?? spy();
      const at = from === null ? -1 : order.indexOf(from);
      const next = order[Math.max(0, Math.min(order.length - 1, at < 0 ? 0 : at + by))];
      setPicked(next);
      stairBox?.querySelector<HTMLElement>(`[data-stair-index="${next}"]`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter" && picked() !== null && !el?.closest("button, a")) {
      e.preventDefault();
      jump(picked()!);
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (railOpen()) setRailOpen(false);
      else props.onGrid();
    }
  };
  onMount(() => {
    window.addEventListener("keydown", onKey);
    onCleanup(() => window.removeEventListener("keydown", onKey));
  });

  const toggle = (set: (fn: (s: ReadonlySet<number>) => ReadonlySet<number>) => void, i: number) =>
    set((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  const note = (f: string) => {
    if (shared(f)) return { text: `shared · in ${nf.format(props.whole.readers.get(f) ?? 0)} flows` };
    const g = props.whole.groupOf.get(f);
    if (g === undefined) return { text: "" };
    const others = props.map.together[g].files.filter((x) => x !== f);
    return { text: `travels with ${others.map(base).join(", ")}`, title: others.join("\n") };
  };
  const maxFiles = () => Math.max(1, ...props.ranked.slice(0, 1).map((f) => f.files.length), props.flow.files.length);

  const par = () => (
    <ParRail
      map={props.map}
      root={props.rootPath}
      flow={props.flow}
      read={sc().read.length}
      shared={sc().shared.length}
      par={sc().par}
      merges={sc().merges}
      lines={lines}
      over={!railBeside()}
      close={railBeside() ? undefined : { label: "Close Get to par", onClick: () => setRailOpen(false) }}
    />
  );

  const stairsEl = () => (
    <FlowStairs
      cols={st().cols}
      items={st().items}
      tone={tone}
      shared={shared}
      picked={picked()}
      spy={spy()}
      target={target}
      nameW={nameW()}
      onPick={jump}
      onFold={(i) => toggle(setOpenFolds, i)}
    />
  );

  return (
    <div ref={root} class="relative flex h-full min-h-0 w-full" data-flow-reader="" data-flow-reader-state={tree.error ? "error" : tree.loading ? "loading" : "ready"}>
      {/* Flow list: the group's flows ranked as the grid ranks them. A click reads another flow. */}
      <nav class="flex shrink-0 flex-col overflow-y-auto border-r border-[var(--plc-border)] px-2 pb-4 pt-3" style={{ width: `${LIST_W}px`, "scrollbar-gutter": "stable" }} aria-label="Flows" data-flow-list="">
        <div class="mb-1 flex items-baseline justify-between px-1.5 text-[10.5px] font-semibold uppercase tracking-[0.06em] text-[var(--plc-on-muted)]">
          <span>
            Flows <span class="font-normal tabular-nums text-[var(--plc-on-subtle)]">{nf.format(props.ranked.length)}</span>
          </span>
          <span class="font-normal normal-case tracking-normal text-[var(--plc-on-subtle)]" title="All files the flow reads · the ones that are not shared code">
            all · to read
          </span>
        </div>
        <For each={props.ranked.slice(0, shown())}>
          {(f) => (
            <button type="button" class="flow-pick" aria-current={f.id === props.flow.id ? "true" : undefined} title={`${f.name} · ${f.file}:${f.line}`} data-flow-pick={f.id} onClick={() => props.onSelect(f.id)}>
              <span class="truncate" classList={{ "font-medium": f.id === props.flow.id }}>
                {f.name}
              </span>
              <span class="relative h-[4px] rounded-full bg-[var(--plc-surface-muted)]">
                <span class="absolute inset-y-0 left-0 rounded-full bg-[var(--plc-chart-1)]" style={{ width: `${Math.min(1, f.files.length / maxFiles()) * 100}%` }} />
              </span>
              <span class="text-right font-mono text-[11px] tabular-nums">{f.files.length}</span>
              <span class="text-right font-mono text-[11px] tabular-nums text-[var(--plc-on-subtle)]">{f.files.filter(([x]) => !shared(x)).length}</span>
            </button>
          )}
        </For>
        <Show when={shown() < props.ranked.length}>
          <button type="button" class="rail-more mt-1 px-1.5" onClick={() => setShown((n) => n + PAGE)} data-flow-list-more="">
            Show {nf.format(Math.min(PAGE, props.ranked.length - shown()))} more of {nf.format(props.ranked.length - shown())}
          </button>
        </Show>
      </nav>

      <div class="flex min-w-0 flex-1 flex-col">
        {/* Header: where this flow starts, what it costs to read, and the switches. */}
        <header class="shrink-0 border-b border-[var(--plc-border)] px-5 pb-2.5 pt-3" data-flow-header="">
          <div class="flex items-center gap-3">
            <div class="min-w-0 flex-1 truncate text-[12px] text-[var(--plc-on-subtle)]" title={`${props.flow.file}:${props.flow.line}`}>
              Flow · {props.map.group} · {base(props.flow.file)}
            </div>
            <button type="button" class="cap-weak" title="Back to the flows × files grid (Esc)" onClick={() => props.onGrid()} data-flow-grid="">
              <LayoutGrid size={13} /> Grid
            </button>
          </div>
          <div class="truncate font-mono text-[17px] font-semibold leading-[1.35]" data-flow-reader-title="">
            {props.flow.name}
          </div>
          <div class="mt-1.5 flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[13px] tabular-nums">
            <span class="min-w-[21ch]" data-flow-files="">
              Files to read <b class="font-semibold">{nf.format(sc().read.length)}</b> <span class="text-[var(--plc-on-subtle)]">+ {nf.format(sc().shared.length)} shared</span>
            </span>
            <Show when={!railBeside()} fallback={<span class="min-w-[6ch]" data-flow-par-count="">par {nf.format(sc().par)}</span>}>
              <button type="button" class="rail-link min-w-[6ch] text-left !font-sans !text-[13px]" aria-expanded={railOpen()} onClick={() => setRailOpen((v) => !v)} data-flow-par-count="">
                par {nf.format(sc().par)}
              </button>
            </Show>
            <span class="min-w-[13ch]" data-flow-functions="">{nf.format(functions())} functions</span>
            <span class="flex items-center gap-2">
              <button type="button" class="cap-weak" aria-pressed={hideShared()} title="Fold functions in shared files and leave them out of the staircase" onClick={() => setHideShared((v) => !v)} data-flow-hide-shared="">
                <EyeOff size={13} /> Hide shared · {nf.format(sc().shared.length)}
              </button>
              <div class="cap-seg" role="radiogroup" aria-label="Code shown">
                <button type="button" role="radio" aria-checked={!full()} title="Each function's signature and the lines that make calls" onClick={() => setFull(false)} data-flow-excerpts="">
                  Excerpts
                </button>
                <button type="button" role="radio" aria-checked={full()} title="Every line of every function" onClick={() => setFull(true)} data-flow-full="">
                  Full
                </button>
              </div>
            </span>
          </div>
          <p class="m-0 mt-1 text-[11.5px] text-[var(--plc-on-subtle)]" data-flow-limits="">
            <Show when={props.flow.cut}>{nf.format(props.flow.cut!)} calls past {props.map.depth} hops not followed. </Show>
            Calls through a registry or dynamic dispatch are not followed.
          </p>
        </header>

        <div ref={scroller} class="min-h-0 flex-1 overflow-y-auto" style={{ "scrollbar-gutter": "stable" }} onScroll={onScroll} data-flow-scroll="">
          <Show when={tree.error && !t()}>
            <div class="flex max-w-[640px] flex-col items-start gap-2 px-5 py-6 text-[13px]" data-flow-tree-error="">
              <div class="font-semibold">This flow's call tree could not be read</div>
              <p class="m-0 font-mono text-[12px] text-[var(--plc-on-muted)] [overflow-wrap:anywhere]">{String((tree.error as Error)?.message ?? tree.error)}</p>
              <button type="button" class="rail-action cursor-pointer" onClick={() => refetch()}>
                Try again
              </button>
            </div>
          </Show>
          <Show when={!t() && !tree.error}>
            <div class="px-5 py-6 text-[13px] text-[var(--plc-on-subtle)]" data-flow-tree-loading="">
              Reading {props.flow.name}'s call tree…
            </div>
          </Show>
          <Show when={t()}>
            <div class="flex transition-opacity duration-150" classList={{ "flex-col": stacked(), "opacity-50": stale() }}>
              <div
                ref={stairBox}
                class="shrink-0 overflow-auto pl-4 pr-2"
                classList={{ "sticky top-0 self-start border-r border-[var(--plc-divider)]": !stacked(), "max-h-[34vh] border-b border-[var(--plc-divider)] pb-2": stacked() }}
                style={stacked() ? undefined : { height: `${height()}px`, "max-width": "52%" }}
                data-flow-stairs-box=""
              >
                {stairsEl()}
                <div class="h-4" />
              </div>
              <div class="flex min-w-0 flex-1 flex-col gap-3 px-4 pb-10 pt-3" data-flow-code="">
                <For each={blocks()}>
                  {(i) => {
                    const r = rows()[i];
                    const n = note(r.file);
                    return (
                      <CodeBlock
                        row={r}
                        i={i}
                        calls={calls().get(i) ?? []}
                        file={files()[r.file]}
                        full={full() !== flipped().has(i)}
                        folded={hideShared() && shared(r.file) && !unfolded().has(i)}
                        note={n.text}
                        noteTitle={n.title}
                        picked={picked() === i}
                        onToggle={() => toggle(setFlipped, i)}
                        onUnfold={() => toggle(setUnfolded, i)}
                        onCall={jump}
                      />
                    );
                  }}
                </For>
              </div>
            </div>
          </Show>
        </div>
      </div>

      <Show when={railBeside() || railOpen()}>{par()}</Show>
    </div>
  );
}
