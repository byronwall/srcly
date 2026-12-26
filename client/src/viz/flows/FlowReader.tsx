// The flow reader: one flow's whole call tree as one scroll in call order. The flow list picks
// the flow, the staircase shows each jump to another file, the code column reads every function
// once with a marker at each hop, and "Get to par" previews the merges that shorten it. `fread=1`.
import { RightPanel, viewAreaWidth } from "../rightPanel";
import { For, Show, createEffect, createMemo, createResource, createSignal, on, onCleanup, onMount, untrack } from "solid-js";
import { ArrowLeft, Check, Copy, EyeOff, Info, LayoutGrid, Search } from "lucide-solid";
import "../../components/ui/toolbar.css";
import "./flows.css";
import { HoverCard } from "../../components/rail/Rail";
import { fetchFlowTree } from "../../symbols/api";
import type { FlowItem, FlowMap } from "../../symbols/contract";
import { PAGE, base, callsOf, chain, dirOf, find, joins, label, parents, preview, score, stairs, stem, type Layout } from "./model";
import { CELL, FlowStairs, STAIR_ROW, useCard } from "./FlowStairs";
import { CodeBlock, HopMarker, type FileState } from "./FlowCode";
import { ParRail } from "./ParRail";
import { flowMarkdown, readHtml, readText } from "./source";

const nf = new Intl.NumberFormat("en-US");
const plural = (n: number, word: string) => `${nf.format(n)} ${word}${n === 1 ? "" : "s"}`;
/** Under this width (of the reader) the staircase sits above the code. */
const STACK_PX = 700;
/** At this width (of the reader, about a 1700px window) the "Get to par" rail sits beside the code; under it, it opens from the header. */
const RAIL_PX = 1380;
const LIST_W = 192;
/** The code column keeps at least this much when the reader has room; the staircase scrolls sideways instead. */
const CODE_MIN = 760;
/** The breadcrumb's height, kept above the code so a jump lands under it. */
const CRUMB_H = 26;

const STATE_HINT = {
  open: "read here",
  again: "read above, where it is first called",
  later: "read below, under a nearer caller",
  recursion: "one of its own callers",
  cut: `past the depth limit, so not followed`,
} as const;

export default function FlowReader(props: {
  rootPath: string;
  map: FlowMap;
  /** The whole group's layout: readers and together groups, as the grid counts them. */
  whole: Layout;
  /** The group's flows, ranked as the grid ranks them. */
  ranked: FlowItem[];
  /** The function the reader starts at: a flow of the group, or any function ("Read from here"). */
  id: string;
  /** The group's flow for `id`, when it is one. */
  flow?: FlowItem;
  /** The flow read before "Read from here", to go back to. */
  back?: { name: string; go: () => void };
  onSelect: (id: string) => void;
  onRead: (id: string) => void;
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
  const [chosen, setChosen] = createSignal<ReadonlySet<number>>(new Set());
  const [hoverMerge, setHoverMerge] = createSignal<number | null>(null);
  const [pickedCol, setPickedCol] = createSignal<string | null>(null);
  const [query, setQuery] = createSignal("");
  const [copied, setCopied] = createSignal<string | null>(null);

  const [tree, { refetch }] = createResource(() => ({ path: props.rootPath, id: props.id }), fetchFlowTree);
  // Keep the last tree on screen while the next one loads, so a switch never blanks the view.
  const t = () => (tree.error ? undefined : tree.latest);
  const stale = () => tree.loading && t()?.flow.id !== props.id;
  /** The flow being read: the group's item, else the one the server sent with the tree. */
  const fl = () => props.flow ?? t()?.flow;

  const shared = (f: string) => (props.whole.readers.get(f) ?? 0) >= props.map.sharedAt;
  const tone = (f: string) => (shared(f) ? "var(--plc-on-disabled)" : props.whole.groupOf.has(f) ? "var(--plc-chart-6)" : "var(--plc-chart-1)");
  const sc = createMemo(() => {
    const f = fl();
    return f ? score(props.map, props.whole, f) : undefined;
  });
  const pv = createMemo(() => (sc() ? preview(sc()!, chosen()) : undefined));
  const join = createMemo(() => joins(sc()?.merges ?? [], chosen()));
  const col = (f: string) => join().get(f) ?? f;
  const lit = createMemo(() => {
    const k = hoverMerge();
    const m = k === null ? undefined : sc()?.merges[k];
    return m ? new Set(m.files) : null;
  });
  const rows = () => t()?.rows ?? [];
  const up = createMemo(() => parents(rows()));
  const found = createMemo(() => (query().trim() ? find(rows(), up(), query()) : undefined));
  const st = createMemo(() => stairs(rows(), shared, hideShared(), openFolds(), join(), found()?.keep));
  const calls = createMemo(() => callsOf(rows()));
  /** Function id → index of the row that reads it. */
  const openAt = createMemo(() => new Map(rows().flatMap((r, i) => (r.state === "open" ? [[r.id, i] as const] : []))));
  const target = (i: number) => {
    const r = rows()[i];
    return r && r.state !== "cut" ? openAt().get(r.id) : undefined;
  };
  const blocks = createMemo(() => rows().flatMap((r, i) => (r.state === "open" ? [i] : [])));
  /** The code blocks, as fresh objects per tree: a list keyed by index would keep the last tree's rows. */
  const blockRows = createMemo(() => blocks().map((i, k) => ({ i, r: rows()[i], prev: k > 0 ? rows()[blocks()[k - 1]].file : undefined })));
  /** Every file the flow reads code in: the staircase's widest set of columns. */
  const allFiles = createMemo(() => [...new Set(blocks().map((i) => rows()[i].file))]);
  const functions = () => blocks().length || fl()?.functions || 0;

  // A new flow starts at its top with nothing picked, opened or previewed.
  createEffect(
    on(
      () => t()?.flow.id,
      () => {
        setPicked(null);
        setSpy(blocks()[0] ?? null);
        setFlipped(new Set<number>());
        setUnfolded(new Set<number>());
        setOpenFolds(new Set<number>());
        setChosen(new Set<number>());
        setPickedCol(null);
        setQuery("");
        if (scroller) scroller.scrollTop = 0;
        if (stairBox) stairBox.scrollTop = 0;
      },
    ),
  );
  // The list shows the current flow even when it ranks past the first page.
  createEffect(() => {
    const at = props.ranked.findIndex((f) => f.id === props.id);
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
  let findBox: HTMLInputElement | undefined;
  let parBtn: HTMLButtonElement | undefined;
  let crumbOuter: HTMLDivElement | undefined;
  let crumbInner: HTMLDivElement | undefined;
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
  // The rail sits beside the view, in the view area's right panel; the view area's width includes it.
  const railBeside = () => viewAreaWidth() >= RAIL_PX;
  const area = () => viewAreaWidth() - LIST_W - (railBeside() ? 320 : 0);
  const stacked = () => area() < STACK_PX;
  const nameW = () => (stacked() ? 200 : 150);
  // The staircase box takes its width from every file the flow reads, capped so the code keeps
  // CODE_MIN: merges, Hide shared and search change what is inside it, never its width.
  const stairW = () => {
    const natural = nameW() + Math.max(1, allFiles().length) * CELL + 6 + 16;
    const cap = Math.max(nameW() + 8 * CELL + 22, Math.min(area() * 0.45, area() - CODE_MIN));
    return Math.min(natural, cap);
  };
  /** The code column's width: under 640px a callee follows its call instead of pinning to the right edge over the code. */
  const codeW = () => (stacked() ? area() : area() - stairW()) - 32;
  const narrow = () => viewAreaWidth() < 1000;
  // The head is as tall as the longest file stem needs (40 to 120px), from every file, so nothing it shows moves the rows.
  const headH = createMemo(() => Math.round(Math.min(120, Math.max(64, ...allFiles().map((c) => stem(c).length * 6.2 + 10)))));

  const blockEl = (i: number) => scroller?.querySelector<HTMLElement>(`[data-code-index="${i}"]`);
  const scrollToBlock = (i: number) => {
    const el = blockEl(i);
    if (!el) return;
    const top = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - CRUMB_H - 6;
    scroller.scrollTo({ top });
  };
  const jump = (i: number) => {
    const at = target(i);
    if (at === undefined) return;
    setPicked(at);
    scrollToBlock(at);
  };
  // A stair row: open rows go to their code, a call not followed starts the reader there.
  const pickRow = (i: number) => {
    const r = rows()[i];
    if (r?.state === "cut") props.onRead(r.id);
    else jump(i);
  };
  // Scroll-spy: the function at the top of the code is marked in the staircase, which keeps it in view.
  // A few hundred rect reads per scroll event at most: cheap enough to do in the event.
  const onScroll = () => {
    const edge = scroller.getBoundingClientRect().top + CRUMB_H + 24;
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
      const head = headH();
      if (r.top < box.top + head) stairBox.scrollTop -= box.top + head - r.top;
      else if (r.bottom > box.bottom) stairBox.scrollTop += r.bottom - box.bottom + STAIR_ROW;
    }),
  );

  // The breadcrumb: the call chain down to the function at the top of the code.
  const crumbs = createMemo(() => {
    const i = spy();
    // A new tree can arrive before the spy moves to it: its index may not be a row of this one.
    return i === null || i >= rows().length ? [] : chain(up(), i);
  });
  const [crumbCut, setCrumbCut] = createSignal(false);
  createEffect(
    on(crumbs, () => queueMicrotask(() => crumbOuter && crumbInner && setCrumbCut(crumbInner.offsetWidth > crumbOuter.clientWidth - 32))),
  );
  createEffect(on(width, () => crumbOuter && crumbInner && setCrumbCut(crumbInner.offsetWidth > crumbOuter.clientWidth - 32)));
  const crumbCard = useCard<number>();
  const infoCard = useCard<number>();

  // Search: filters the staircase; clearing it puts the staircase back where it was.
  let savedTop: number | null = null;
  const setFind = (q: string) => {
    if (!query().trim() && q.trim() && stairBox) savedTop = stairBox.scrollTop;
    setQuery(q);
    if (!q.trim() && savedTop !== null) {
      const top = savedTop;
      savedTop = null;
      queueMicrotask(() => stairBox && (stairBox.scrollTop = top));
    }
  };

  const togglePick = (c: string) => setPickedCol((p) => (p === c ? null : c));

  // Keys: j/k or ↑/↓ move through the functions, Enter reads the one picked, / searches,
  // Esc closes the par popover, then clears a picked file, then goes back to the grid.
  const onKey = (e: KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || document.querySelector('[aria-modal="true"]')) return;
    const el = e.target as HTMLElement | null;
    if (el?.closest("input, textarea, select, [contenteditable=true]")) return;
    const order = st().items.flatMap((s) => (s.kind === "row" && s.row.state === "open" ? [s.i] : []));
    if (e.key === "/") {
      e.preventDefault();
      findBox?.focus();
      findBox?.select();
    } else if (e.key === "j" || e.key === "ArrowDown" || e.key === "k" || e.key === "ArrowUp") {
      if (!order.length) return;
      e.preventDefault();
      const by = e.key === "j" || e.key === "ArrowDown" ? 1 : -1;
      const from = picked() ?? spy();
      const at = from === null ? -1 : order.indexOf(from);
      const next = order[Math.max(0, Math.min(order.length - 1, at < 0 ? 0 : at + by))];
      setPicked(next);
      stairBox?.querySelector<HTMLElement>(`[data-stair-index="${next}"]`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter" && picked() !== null && !el?.closest("button, a, label")) {
      e.preventDefault();
      jump(picked()!);
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (railOpen()) setRailOpen(false);
      else if (pickedCol() !== null) setPickedCol(null);
      else props.onGrid();
    }
  };
  onMount(() => {
    window.addEventListener("keydown", onKey);
    onCleanup(() => window.removeEventListener("keydown", onKey));
  });
  // The par popover closes on a click outside it (and outside its button).
  const onDown = (e: PointerEvent) => {
    if (!railOpen()) return;
    const el = e.target as HTMLElement;
    if (el.closest("[data-flow-par-pop], [data-flow-par-count]")) return;
    setRailOpen(false);
  };
  onMount(() => {
    window.addEventListener("pointerdown", onDown);
    onCleanup(() => window.removeEventListener("pointerdown", onDown));
  });
  const [popAt, setPopAt] = createSignal({ left: 0, top: 0 });
  const openPar = () => {
    if (railOpen()) return setRailOpen(false);
    if (parBtn) {
      const b = parBtn.getBoundingClientRect();
      const r = root.getBoundingClientRect();
      // Over the code, clear of the staircase, so a previewed merge shows its columns join.
      const clear = stairBox && !stacked() ? stairBox.getBoundingClientRect().right - r.left + 8 : 0;
      setPopAt({ left: Math.max(8, Math.min(Math.max(b.left - r.left - 8, clear), r.width - 392)), top: b.bottom - r.top + 6 });
    }
    setRailOpen(true);
  };

  const toggle = (set: (fn: (s: ReadonlySet<number>) => ReadonlySet<number>) => void, i: number) =>
    set((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  const note = (f: string): { text: string; tone: "together" | "shared" | "other" } => {
    if (shared(f)) return { text: `shared · in ${nf.format(props.whole.readers.get(f) ?? 0)} flows`, tone: "shared" };
    const g = props.whole.groupOf.get(f);
    if (g === undefined) return { text: "", tone: "other" };
    return { text: `travels with ${props.map.together[g].files.filter((x) => x !== f).map(base).join(", ")}`, tone: "together" };
  };
  const maxFiles = () => Math.max(1, ...props.ranked.slice(0, 1).map((f) => f.files.length), fl()?.files.length ?? 1);

  const copyAll = async () => {
    const s = sc();
    // While the next tree loads, the name is the new flow's and the rows are the old one's.
    if (!s || stale()) return;
    const out = await flowMarkdown({
      root: props.rootPath,
      name: label({ id: props.id, name: fl()?.name ?? props.id }),
      head: `files to read ${s.read.length} + ${s.shared.length} shared · par ${s.par} · ${plural(functions(), "function")}`,
      rows: rows(),
      up: up(),
      skip: hideShared() ? shared : () => false,
      skipped: hideShared() ? s.shared : [],
    });
    await navigator.clipboard.writeText(out.text);
    setCopied(`${plural(out.functions, "function")} · ${nf.format(out.lines)} lines`);
    window.setTimeout(() => setCopied(null), 2400);
  };

  const par = (pop: boolean) => (
    <ParRail
      map={props.map}
      root={props.rootPath}
      par={sc()?.par ?? 0}
      merges={sc()?.merges ?? []}
      chosen={chosen()}
      lines={lines}
      pop={pop}
      close={() => setRailOpen(false)}
      onToggle={(k) => toggle(setChosen, k)}
      onAll={() => setChosen(new Set((sc()?.merges ?? []).map((_, k) => k)))}
      onClear={() => setChosen(new Set<number>())}
      onHover={setHoverMerge}
    />
  );

  const colCard = (c: string) => {
    const fs = st().members.get(c) ?? [c];
    const here = (f: string) => blocks().filter((i) => rows()[i].file === f).length;
    return (
      <div class="mt-1.5 flex flex-col gap-1.5 text-[12px] tabular-nums">
        <For each={fs}>
          {(f) => (
            <div>
              <div class="font-mono text-[11.5px] [overflow-wrap:anywhere]">{f}</div>
              <div class="text-[var(--plc-on-muted)]">
                {plural(here(f), "function")} of this flow · read by {nf.format(props.whole.readers.get(f) ?? 0)} of {nf.format(props.map.flows.length)} flows
                {shared(f) ? " · shared code" : ""}
              </div>
              <Show when={note(f).tone === "together"}>
                <div class="text-[var(--plc-chart-6)]">{note(f).text}</div>
              </Show>
            </div>
          )}
        </For>
      </div>
    );
  };
  const rowCard = (i: number) => {
    const r = rows()[i];
    if (!r) return null;
    const p = up()[i];
    const caller = p >= 0 ? rows()[p] : undefined;
    return (
      <div class="mt-1 flex flex-col gap-0.5 text-[12px] tabular-nums">
        <div class="font-mono text-[11.5px] text-[var(--plc-on-muted)] [overflow-wrap:anywhere]">
          {r.file}:{r.declLine}
        </div>
        <div class="text-[var(--plc-on-muted)]">
          {plural(r.endLine - r.line + 1, "line")} · {STATE_HINT[r.state]}
        </div>
        <Show when={caller}>
          {(c) => (
            <div class="text-[var(--plc-on-muted)]">
              Called from <span class="font-medium text-[var(--plc-on-surface)]">{label(c())}</span> at line{r.at.length === 1 ? "" : "s"} {r.at.join(", ")}
            </div>
          )}
        </Show>
        <div class="rail-card-foot !mt-1.5">{r.state === "cut" ? "Click: read from here" : r.state === "open" ? "Click: go to its code" : "Click: go to where it is read"}</div>
      </div>
    );
  };

  const findEl = (
    <label class="flow-find" data-flow-find="">
      <Search size={12} aria-hidden="true" class="shrink-0" />
      <input
        ref={findBox}
        type="search"
        placeholder="Find"
        aria-label="Find a function or file in this flow"
        value={query()}
        onInput={(e) => setFind(e.currentTarget.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            if (query()) setFind("");
            else e.currentTarget.blur();
          } else if (e.key === "Enter") {
            const first = found()?.hits.find((i) => target(i) !== undefined);
            if (first === undefined) return;
            e.preventDefault();
            jump(first);
          }
        }}
        data-flow-find-input=""
      />
      {/* The slot keeps room for the widest count, so the field never resizes as you type. */}
      <span class="flex justify-end" style={{ "min-width": `${String(rows().length).length * 2 * 6.5 + 18}px` }}>
        <Show when={found()} fallback={<kbd>/</kbd>}>
          {(f) => (
            <span class="flow-find-count" data-flow-find-count="">
              {nf.format(f().hits.length)} of {nf.format(rows().length)}
            </span>
          )}
        </Show>
      </span>
    </label>
  );

  return (
    <div ref={root} class="relative flex h-full min-h-0 w-full" data-flow-reader="" data-flow-reader-state={tree.error ? "error" : tree.loading ? "loading" : "ready"}>
      {/* Flow list: the group's flows ranked as the grid ranks them. A click reads another flow. */}
      <nav class="flex shrink-0 flex-col overflow-y-auto border-r border-[var(--plc-border)] px-1.5 pb-4 pt-3" style={{ width: `${LIST_W}px`, "scrollbar-gutter": "stable" }} aria-label="Flows" data-flow-list="">
        <div class="mb-1 flex items-baseline justify-between px-1.5 text-[10.5px] font-semibold text-[var(--plc-on-muted)]">
          <span>
            Flows <span class="font-normal tabular-nums text-[var(--plc-on-subtle)]">{nf.format(props.ranked.length)}</span>
          </span>
          <span class="font-normal normal-case tracking-normal text-[var(--plc-on-subtle)]">files · to read</span>
        </div>
        <For each={props.ranked.slice(0, shown())}>
          {(f) => (
            <button type="button" class="flow-pick" aria-current={f.id === props.id ? "true" : undefined} data-flow-pick={f.id} onClick={() => props.onSelect(f.id)}>
              <span class="truncate" classList={{ "font-medium": f.id === props.id }}>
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
        <header class="shrink-0 border-b border-[var(--plc-border)] px-5 pb-2 pt-2.5" data-flow-header="">
          <div class="flex h-[26px] items-center gap-3">
            <div class="flex min-w-0 flex-1 items-center gap-2 text-[12px] text-[var(--plc-on-subtle)]">
              <Show
                when={props.flow}
                fallback={
                  <span class="shrink-0" data-flow-outside="">
                    Not one of the {props.map.group} flows
                  </span>
                }
              >
                <span class="truncate">
                  Flow · {props.map.group}
                </span>
              </Show>
              <Show when={props.back}>
                {(b) => (
                  <button type="button" class="cap-weak min-w-0 !text-[var(--plc-accent)]" onClick={() => b().go()} data-flow-back="">
                    <ArrowLeft size={13} class="shrink-0" /> <span class="truncate">Back to {b().name}</span>
                  </button>
                )}
              </Show>
            </div>
            <button type="button" class="cap-weak justify-center" classList={{ "w-[212px]": !narrow(), "w-[92px]": narrow() }} disabled={!t() || stale()} onClick={() => void copyAll()} data-flow-copy-all="" data-copied={copied() ? "true" : undefined}>
              <Show when={copied()} fallback={<><Copy size={13} /> {narrow() ? "Copy all" : "Copy as one file"}</>}>
                {(c) => (
                  <>
                    <Check size={13} class="text-[var(--plc-success)]" /> <span class="truncate tabular-nums">{narrow() ? "Copied" : c()}</span>
                  </>
                )}
              </Show>
            </button>
            <button type="button" class="cap-weak" onClick={() => props.onGrid()} data-flow-grid="">
              <LayoutGrid size={13} /> Grid
            </button>
          </div>
          <div class="flex min-w-0 items-baseline gap-2.5">
            <span class="min-w-0 max-w-full shrink-0 truncate font-mono text-[17px] font-semibold leading-[1.35]" data-flow-reader-title="">
              {label({ id: props.id, name: fl()?.name ?? props.id.slice(props.id.indexOf("#") + 1) })}
            </span>
            <span class="min-w-0 truncate font-mono text-[11.5px] text-[var(--plc-on-subtle)]">
              {fl() ? `${dirOf(fl()!.file)}/${base(fl()!.file)}:${fl()!.line}` : ""}
            </span>
          </div>
          <div class="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[13px] tabular-nums">
            <span class="whitespace-nowrap" data-flow-files="">
              Files to read <b class="font-semibold">{nf.format(sc()?.read.length ?? 0)}</b>
              <span class="inline-block min-w-[4.6ch] pl-1 font-semibold text-[var(--plc-chart-6)]" style={{ visibility: chosen().size ? "visible" : "hidden" }} data-flow-files-preview="">
                → {nf.format(pv()?.read ?? 0)}
              </span>
              <span class="text-[var(--plc-on-subtle)]">+ {nf.format(sc()?.shared.length ?? 0)} shared</span>
            </span>
            <Show
              when={!railBeside()}
              fallback={
                <span class="min-w-[6ch]" data-flow-par-count="">
                  par {nf.format(sc()?.par ?? 0)}
                </span>
              }
            >
              <button
                ref={parBtn}
                type="button"
                class="cap-weak min-w-[132px] !text-[13px] !text-[var(--plc-on-surface)]"
                aria-expanded={railOpen()}
                aria-pressed={railOpen()}
                onClick={openPar}
                data-flow-par-count=""
              >
                par {nf.format(sc()?.par ?? 0)} <span class="text-[var(--plc-on-subtle)]">· {plural(sc()?.merges.length ?? 0, "merge")}</span>
              </button>
            </Show>
            <span class="inline-flex min-w-[26ch] items-center gap-1 whitespace-nowrap" data-flow-functions="">
              {plural(functions(), "function")}
              <Show when={fl()?.cut}>
                <span class="text-[var(--plc-on-subtle)]">· {nf.format(fl()!.cut!)} not followed</span>
              </Show>
              <button
                type="button"
                class="flow-info"
                aria-label="What the reader follows"
                onPointerEnter={(e) => infoCard.enter(e.currentTarget, 0)}
                onPointerLeave={infoCard.leave}
                onFocus={(e) => infoCard.focus(e.currentTarget, 0)}
                onBlur={infoCard.leave}
                data-flow-limits=""
              >
                <Info size={13} />
              </button>
            </span>
            <span class="flex items-center gap-2">
              <button type="button" class="cap-weak" aria-pressed={hideShared()} onClick={() => setHideShared((v) => !v)} data-flow-hide-shared="">
                <EyeOff size={13} /> Hide shared · {nf.format(sc()?.shared.length ?? 0)}
              </button>
              <div class="cap-seg" role="radiogroup" aria-label="Code shown">
                <button type="button" role="radio" aria-checked={!full()} onClick={() => setFull(false)} data-flow-excerpts="">
                  Excerpts
                </button>
                <button type="button" role="radio" aria-checked={full()} onClick={() => setFull(true)} data-flow-full="">
                  Full
                </button>
              </div>
            </span>
          </div>
        </header>

        <div ref={scroller} class="min-h-0 flex-1 overflow-y-auto" style={{ "scrollbar-gutter": "stable" }} onScroll={onScroll} data-flow-scroll="">
          <Show when={tree.error}>
            <div class="flex max-w-[640px] flex-col items-start gap-2 px-5 py-6 text-[13px]" data-flow-tree-error="">
              <div class="font-semibold">This call tree could not be read</div>
              <p class="m-0 font-mono text-[12px] text-[var(--plc-on-muted)] [overflow-wrap:anywhere]">{String((tree.error as Error)?.message ?? tree.error)}</p>
              <div class="flex gap-2">
                <button type="button" class="rail-action cursor-pointer" onClick={() => refetch()}>
                  Try again
                </button>
                <Show when={props.back} fallback={<button type="button" class="rail-action cursor-pointer" onClick={() => props.onGrid()}>Back to the grid</button>}>
                  {(b) => (
                    <button type="button" class="rail-action cursor-pointer" onClick={() => b().go()} data-flow-error-back="">
                      Back to {b().name}
                    </button>
                  )}
                </Show>
              </div>
            </div>
          </Show>
          <Show when={!t() && !tree.error}>
            <div class="px-5 py-6 text-[13px] text-[var(--plc-on-subtle)]" data-flow-tree-loading="">
              Reading the call tree…
            </div>
          </Show>
          <Show when={t()}>
            <div class="flex transition-opacity duration-150" classList={{ "flex-col": stacked(), "opacity-50": stale() }}>
              <div
                ref={stairBox}
                class="shrink-0 overflow-auto pl-2 pr-2"
                classList={{ "sticky top-0 self-start border-r border-[var(--plc-divider)]": !stacked(), "max-h-[34vh] border-b border-[var(--plc-divider)] pb-2": stacked() }}
                style={stacked() ? undefined : { height: `${height()}px`, width: `${stairW()}px` }}
                data-flow-stairs-box=""
              >
                <FlowStairs
                  cols={st().cols}
                  members={st().members}
                  items={st().items}
                  tone={tone}
                  shared={shared}
                  col={col}
                  picked={picked()}
                  spy={spy()}
                  target={target}
                  nameW={nameW()}
                  headH={headH()}
                  pickedCol={pickedCol()}
                  lit={lit()}
                  query={query()}
                  search={findEl}
                  onPick={pickRow}
                  onFold={(i) => toggle(setOpenFolds, i)}
                  onPickCol={togglePick}
                  colCard={colCard}
                  rowCard={rowCard}
                />
                <Show when={found() && !found()!.hits.length}>
                  <div class="px-1 py-2 text-[12px] text-[var(--plc-on-subtle)]" data-flow-find-none="">
                    Nothing in this flow matches “{query()}”.
                  </div>
                </Show>
                <div class="h-4" />
              </div>
              <div class="flex min-w-0 flex-1 flex-col px-4 pb-10" classList={{ "flow-code-inline": codeW() < 640 }} data-flow-code="">
                {/* The call chain down to the function at the top: each part goes to its code. */}
                <div
                  ref={crumbOuter}
                  class="flow-crumb"
                  classList={{ "flow-crumb-cut": crumbCut() }}
                  onPointerEnter={(e) => crumbCard.enter(e.currentTarget, 0)}
                  onPointerLeave={crumbCard.leave}
                  data-flow-crumb=""
                >
                  <div ref={crumbInner} class="flow-crumb-in">
                    <For each={crumbs()}>
                      {(i, k) => (
                        <>
                          <Show when={k() > 0}>
                            <span aria-hidden="true">›</span>
                          </Show>
                          <button type="button" onClick={() => jump(i)} data-flow-crumb-part={rows()[i]?.id}>
                            {label(rows()[i])}
                          </button>
                        </>
                      )}
                    </For>
                  </div>
                </div>
                <For each={blockRows()}>
                  {({ i, r, prev }) => {
                    const n = note(r.file);
                    const dim = () => pickedCol() !== null && col(r.file) !== pickedCol();
                    return (
                      <>
                        <Show when={prev !== r.file}>
                          <HopMarker
                            file={r.file}
                            note={n.text}
                            tone={n.tone}
                            indent={r.depth}
                            picked={pickedCol() !== null && col(r.file) === pickedCol()}
                            dim={dim()}
                            onPick={() => togglePick(col(r.file))}
                          />
                        </Show>
                        <CodeBlock
                          row={r}
                          i={i}
                          calls={calls().get(i) ?? []}
                          file={files()[r.file]}
                          full={full() !== flipped().has(i)}
                          folded={hideShared() && shared(r.file) && !unfolded().has(i)}
                          picked={picked() === i}
                          dim={dim()}
                          lit={!!lit()?.has(r.file)}
                          root={i === 0}
                          onToggle={() => toggle(setFlipped, i)}
                          onUnfold={() => toggle(setUnfolded, i)}
                          onCall={jump}
                          onRead={props.onRead}
                        />
                      </>
                    );
                  }}
                </For>
              </div>
            </div>
          </Show>
        </div>
      </div>

      <Show when={railBeside()}>
        <RightPanel>{par(false)}</RightPanel>
      </Show>
      <Show when={!railBeside() && railOpen()}>
        <div class="absolute z-[30]" style={{ left: `${popAt().left}px`, top: `${popAt().top}px` }}>
          {par(true)}
        </div>
      </Show>
      <Show when={crumbCard.card() && crumbs().length > 1}>
        <HoverCard anchor={crumbCard.card()!.el} width={360} title="Call chain" data-flow-crumb-card="">
          <div class="mt-1 flex flex-col font-mono text-[11.5px]">
            <For each={crumbs()}>{(i, k) => <span style={{ "padding-left": `${k() * 10}px` }}>{label(rows()[i])}</span>}</For>
          </div>
        </HoverCard>
      </Show>
      <Show when={infoCard.card()}>
        {(c) => (
          <HoverCard anchor={c().el} width={340} title="What the reader follows" data-flow-limits-card="">
            <div class="mt-1 flex flex-col gap-1 text-[12px] text-[var(--plc-on-muted)]">
              <span>Static calls, {props.map.depth} hops deep from the entry. {fl()?.cut ? `${nf.format(fl()!.cut!)} calls past that are not followed: each one can start the reader there.` : ""}</span>
              <span>Calls through a registry or dynamic dispatch are not followed.</span>
            </div>
          </HoverCard>
        )}
      </Show>
    </div>
  );
}
