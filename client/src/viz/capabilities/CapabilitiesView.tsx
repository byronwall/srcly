import { For, Show, createEffect, createMemo, createSignal, on, onCleanup, onMount, type JSX } from "solid-js";
import { Portal } from "solid-js/web";
import { PanelRight, Search, X, ZoomIn, ZoomOut } from "lucide-solid";
import { ViewTools } from "../viewToolbar";
import { setCapTrail } from "./trail";
import FileList, { TestOutline, type FileItem } from "./FileList";
import {
  LEVEL_STYLE,
  UNCLAIMED,
  WEAK_LEVELS,
  isWeak,
  layout,
  matches,
  testLevel,
  unclaimedGroups,
  weakest,
  type CapMap,
  type CapNode,
  type CapRef,
  type TestLevel,
} from "./model";

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");
const LABEL_PX = 22;
/** Below this view width the rail leaves the layout and opens over the map. */
const NARROW_PX = 980;
const HOVER_OPEN_MS = 420;
/** The scale end of the small test bars: 50 linked test lines per 100 LOC fills one. */
const BAR_FULL = 50;

function readParam(name: string): string | null {
  return new URLSearchParams(window.location.search).get(name);
}

/** Keep the selection and zoom in the URL (replace: a view setting, not a place). */
function writeParam(name: string, value: string | null) {
  const params = new URLSearchParams(window.location.search);
  if (value) params.set(name, value);
  else params.delete(name);
  window.history.replaceState(window.history.state, "", `${window.location.pathname}?${params}${window.location.hash}`);
}

const folderOfUnclaimed = (id: string) => (id.startsWith(`${UNCLAIMED}:`) ? id.slice(UNCLAIMED.length + 1) : null);

/** How a node's tests read in one line. */
function testsLine(n: CapNode): string {
  const level = testLevel(n);
  if (level === "group") return "No code of its own";
  if (level === "none") return n.tests.linked ? "Its linked tests do not resolve" : "No linked test";
  return `${n.tests.lines_per_100_loc} test lines per 100 LOC`;
}

/**
 * The snapshot view of a repo's capabilities map. Each product area is a box of its capabilities,
 * sized by allocated LOC. Only weak tests get color, so they stand out at a glance. Hover a
 * capability for its promise; click it for its files and tests in the rail. An area's label zooms in.
 */
export default function CapabilitiesView(props: {
  map: CapMap | undefined;
  onOpenAt: (at: string, line?: number) => void;
}) {
  let canvas: HTMLDivElement | undefined;
  let root: HTMLDivElement | undefined;
  let searchInput: HTMLInputElement | undefined;
  const [size, setSize] = createSignal({ w: 0, h: 0 });
  const [viewWidth, setViewWidth] = createSignal(1600);
  const [zoom, setZoomSignal] = createSignal<string | null>(readParam("capzoom"));
  const [selected, setSelectedSignal] = createSignal<string | null>(readParam("cap"));
  const [query, setQuery] = createSignal("");
  const [weakOnly, setWeakOnly] = createSignal<"thin" | "none" | null>(null);
  /** The hovered element itself, not a saved rect: the card is placed from it while it is still on screen. */
  const [hover, setHover] = createSignal<{ id: string; el: HTMLElement } | null>(null);
  /** Narrow views: the rail is shown over the map on demand (always when something is selected). */
  const [railShown, setRailShown] = createSignal(false);
  let hoverTimer: number | undefined;

  const setZoom = (id: string | null) => {
    setZoomSignal(id);
    writeParam("capzoom", id);
  };
  const select = (id: string | null) => {
    // The map always shows what the rail does: a pick outside the zoomed area zooms to where it lives.
    const z = focus();
    if (id && z) {
      if (id === UNCLAIMED || folderOfUnclaimed(id) !== null) setZoom(null);
      else if (byId().has(id) && !crumb(id).some((c) => c.id === z)) setZoom(byId().get(id)!.parent);
    }
    setSelectedSignal(id);
    writeParam("cap", id);
    setHover(null);
    if (id === null) setRailShown(false);
  };

  onMount(() => {
    const ro = new ResizeObserver(() => {
      if (canvas) setSize({ w: canvas.clientWidth, h: canvas.clientHeight });
      if (root) setViewWidth(root.clientWidth);
    });
    if (canvas) ro.observe(canvas);
    if (root) ro.observe(root);
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [contenteditable]");
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchInput?.focus();
      } else if (e.key === "Escape") {
        // A dialog over the view (the code preview) takes its own Escape; the rail keeps its place.
        if (e.defaultPrevented || document.querySelector('[aria-modal="true"]')) return;
        if (query()) setQuery("");
        else if (weakOnly()) setWeakOnly(null);
        else if (selected()) select(null);
        else if (focus()) setZoom(byId().get(focus()!)!.parent);
        else return;
        if (typing) (e.target as HTMLElement).blur();
      }
    };
    // Back and Forward restore the URL; follow it, so the rail and zoom match.
    const onPop = () => {
      setSelectedSignal(readParam("cap"));
      setZoomSignal(readParam("capzoom"));
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("popstate", onPop);
    onCleanup(() => {
      ro.disconnect();
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("keydown", onKey);
      window.clearTimeout(hoverTimer);
    });
  });

  const byId = createMemo(() => new Map((props.map?.nodes ?? []).map((n) => [n.id, n])));
  /** The zoomed node: an area shows its capabilities, a capability its files. */
  const focus = () => {
    const z = zoom();
    return z && byId().has(z) ? z : null;
  };
  const boxes = createMemo(() => {
    const m = props.map;
    const { w, h } = size();
    if (!m || m.status !== "checked" || w < 10 || h < 10) return null;
    return layout(m, focus(), w, h, LABEL_PX);
  });
  const narrow = () => viewWidth() < NARROW_PX;
  /** A breadcrumb's target: an area zooms in and shows its detail; a capability is selected where it lives. */
  const goTo = (id: string | null) => {
    if (id === UNCLAIMED || folderOfUnclaimed(id ?? "") !== null) return select(id);
    const n = id ? byId().get(id) : undefined;
    if (!n) {
      select(null);
      setZoom(null);
      return;
    }
    setZoom(n.children.length ? n.id : n.parent);
    select(n.id);
  };
  const current = (): CapNode | null => {
    const id = selected();
    return (id && byId().get(id)) || null;
  };
  const crumb = (id: string | null): CapNode[] => {
    const out: CapNode[] = [];
    for (let n = id ? byId().get(id) : undefined; n; n = n.parent ? byId().get(n.parent) : undefined) out.unshift(n);
    return out;
  };
  const weakCounts = createMemo(() => {
    const out = { thin: 0, none: 0 };
    for (const n of props.map?.nodes ?? []) {
      const l = testLevel(n);
      if (l === "thin" || l === "none") out[l]++;
    }
    return out;
  });
  /** Weak descendants (and the node itself) under an area, for its header. */
  const weakUnder = (id: string): number => {
    const n = byId().get(id);
    if (!n) return 0;
    return (isWeak(testLevel(n)) ? 1 : 0) + n.children.reduce((s, c) => s + weakUnder(c), 0);
  };
  /** A tile is lit when it matches the search and the weak-tests filter; others fade back. */
  const lit = (id: string): boolean => {
    const n = byId().get(id);
    if (!n) return !query() && !weakOnly();
    if (weakOnly() && testLevel(n) !== weakOnly()) return false;
    return matches(n, query());
  };
  const filtering = () => !!query().trim() || !!weakOnly();
  /** One result set for the count, the highlights and Enter: every matching capability, areas included. */
  const results = createMemo(() => (filtering() ? (props.map?.nodes ?? []).filter((n) => lit(n.id)) : []));
  const errors = () => (props.map?.diagnostics ?? []).filter((d) => d.severity === "error");

  const hoverIn = (id: string, el: HTMLElement, now = false) => {
    window.clearTimeout(hoverTimer);
    const open = () => {
      // The element can be gone by the time the delay ends (a click re-rendered the rail): no card then.
      const r = el.getBoundingClientRect();
      if (el.isConnected && r.width > 0 && r.height > 0) setHover({ id, el });
    };
    if (now || hover()) open();
    else hoverTimer = window.setTimeout(open, HOVER_OPEN_MS);
  };
  const hoverOut = () => {
    window.clearTimeout(hoverTimer);
    hoverTimer = window.setTimeout(() => setHover(null), 120);
  };

  // A new layout replaces the tiles a card could be anchored to.
  createEffect(on(boxes, () => setHover(null), { defer: true }));
  // The app's breadcrumb shows the area chain down to the selection (or the zoomed area).
  createEffect(() => {
    const sel = selected();
    const folder = folderOfUnclaimed(sel ?? "");
    const crumbs =
      sel === UNCLAIMED || folder !== null
        ? [{ id: UNCLAIMED, title: "Unclaimed code" }, ...(folder ? [{ id: sel!, title: folder }] : [])]
        : crumb(sel && byId().has(sel) ? sel : focus()).map((n) => ({ id: n.id, title: n.title }));
    setCapTrail({ crumbs, go: goTo });
  });
  onCleanup(() => setCapTrail(null));

  const railOpen = () => !narrow() || selected() !== null || railShown();

  return (
    <div ref={root} class="cap-view relative flex h-full min-h-0 w-full" data-view="capabilities" data-cap-status={props.map?.status ?? "loading"}>
      <style>{CSS}</style>
      <ViewTools>
        <label class="cap-search" data-cap-search>
          <Search size={13} aria-hidden="true" />
          <input
            ref={searchInput}
            type="search"
            placeholder="Find a capability or file"
            aria-label="Find a capability or file"
            value={query()}
            onInput={(e) => setQuery(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              const first = results()[0];
              if (first) select(first.id);
            }}
          />
          <Show when={query()}>
            <span class="tabular-nums text-[11px] text-[var(--plc-on-subtle)]" data-cap-matches>{results().length}</span>
          </Show>
          <kbd class={query() ? "hidden" : ""}>/</kbd>
        </label>
        <div class="flex shrink-0 items-center gap-1" role="group" aria-label="Show weak tests">
          <For each={WEAK_LEVELS}>
            {(l) => (
              <button
                type="button"
                class="cap-weak"
                disabled={weakCounts()[l.id] === 0}
                aria-pressed={weakOnly() === l.id}
                data-cap-weak={l.id}
                onClick={() => setWeakOnly(weakOnly() === l.id ? null : l.id)}
              >
                <i style={{ background: LEVEL_STYLE[l.id].mark }} aria-hidden="true" />
                {l.label}
                <span class="tabular-nums opacity-70">{weakCounts()[l.id]}</span>
              </button>
            )}
          </For>
        </div>
        <Show when={narrow()}>
          <button type="button" class="cap-weak" aria-pressed={railOpen()} data-cap-rail-toggle onClick={() => (railOpen() ? select(null) : setRailShown(true))}>
            <PanelRight size={13} aria-hidden="true" />
            Overview
            <Show when={errors().length}>
              <span class="tabular-nums text-[var(--plc-error)]">{errors().length}</span>
            </Show>
          </button>
        </Show>
      </ViewTools>

      <div ref={canvas} class="cap-canvas relative min-w-0 flex-1 overflow-hidden" classList={{ "cap-filtering": filtering() }}>
        <Show when={props.map === undefined}>
          <div class="p-4 text-sm text-[var(--plc-on-subtle)]">Reading the capabilities map…</div>
        </Show>
        <Show when={props.map && props.map.status !== "checked"}>
          <div class="max-w-prose p-4 text-sm text-[var(--plc-on-muted)]">
            {props.map?.status === "no-map"
              ? "This repo has no docs/capabilities/*.yaml files, so there is no capabilities map to show."
              : `The capabilities map could not be read: ${props.map?.reason ?? "unknown reason"}.`}
          </div>
        </Show>
        <Show when={boxes()}>
          {(lay) => (
            <>
              <For each={lay().groups}>
                {(g) => {
                  const n = () => byId().get(g.id);
                  const unclaimed = g.id === UNCLAIMED;
                  const leaf = () => !unclaimed && (n()?.children.length ?? 0) === 0;
                  const here = () => g.id === focus();
                  // A leaf's own tiles carry its test color, so only an area counts its weak capabilities.
                  const weak = () => (unclaimed || leaf() ? 0 : weakUnder(g.id));
                  const head = () => {
                    if (unclaimed) return select(UNCLAIMED);
                    if (here()) return setZoom(n()?.parent ?? null);
                    setZoom(g.id);
                    if (leaf()) select(g.id);
                  };
                  return (
                    <div
                      class="cap-area"
                      classList={{ "cap-area-unclaimed": unclaimed }}
                      style={{ left: `${g.x}px`, top: `${g.y}px`, width: `${g.w}px`, height: `${g.h}px` }}
                      data-cap-area={g.id}
                    >
                      <button
                        type="button"
                        class="cap-area-head"
                        classList={{ "cap-area-hit": !unclaimed && !!query().trim() && lit(g.id), "cap-area-zoom": !unclaimed }}
                        aria-label={unclaimed ? "Unclaimed code" : here() ? `Zoom out of ${n()?.title}` : `Zoom into ${n()?.title}`}
                        onClick={head}
                        onPointerEnter={(e) => !unclaimed && hoverIn(g.id, e.currentTarget)}
                        onPointerLeave={hoverOut}
                      >
                        <span class="truncate">{unclaimed ? "Unclaimed code" : n()?.title}</span>
                        <Show when={g.w > 120}>
                          <span class="cap-loc">{fmt(g.value)}</span>
                        </Show>
                        <span class="cap-area-end">
                          <Show when={weak() > 0 && g.w > 210}>
                            <span class="cap-area-weak">{weak()} weak</span>
                          </Show>
                          <Show when={!unclaimed && g.w > 90}>
                            <span class="cap-area-mag" classList={{ "cap-area-mag-here": here() }} aria-hidden="true">
                              {here() ? <ZoomOut size={13} /> : <ZoomIn size={13} />}
                            </span>
                          </Show>
                        </span>
                      </button>
                    </div>
                  );
                }}
              </For>
              <For each={lay().tiles}>
                {(t) => {
                  const folder = folderOfUnclaimed(t.id);
                  const n = () => byId().get(t.id);
                  const level = (): TestLevel => (n() ? testLevel(n()!) : "group");
                  const file = t.file;
                  const label = () =>
                    file ? file.slice(file.lastIndexOf("/") + 1) : folder ?? (t.own && t.group === t.id && n()!.children.length ? "Own code" : n()?.title ?? "");
                  /** A file's own LOC (its tile is sized by the capability's share of it). */
                  const loc = () => (file ? n()?.refs.find((r) => r.path === file)?.loc ?? t.value : t.value);
                  const fits = () => t.w > 46 && t.h > 18;
                  // A word wider than the tile would break mid-word ("Comma nd"): one line with an ellipsis instead.
                  const oneLine = () => !!file || Math.max(...label().split(/\s+/).map((w) => w.length)) * 6.6 > t.w - 12;
                  // Title lines that fit above the LOC line (14px each), so nothing is cut through.
                  const showLoc = () => t.h >= 38;
                  const lines = () => Math.max(1, Math.min(4, Math.floor((t.h - 8 - (showLoc() ? 14 : 0)) / 14.5)));
                  return (
                    <button
                      type="button"
                      class="cap-tile"
                      classList={{
                        "cap-tile-unclaimed": !!folder || t.id === UNCLAIMED,
                        "cap-selected": !file && selected() === t.id && t.id !== UNCLAIMED,
                        "cap-tile-file": !!file,
                        "cap-lit": !folder && filtering() && lit(t.id),
                        "cap-dim": filtering() && (!!folder || !lit(t.id)),
                      }}
                      style={{
                        left: `${t.x}px`,
                        top: `${t.y}px`,
                        width: `${t.w}px`,
                        height: `${t.h}px`,
                        "--cap-bg": folder || t.id === UNCLAIMED ? "transparent" : LEVEL_STYLE[level()].bg,
                        "--cap-bg-hover": folder || t.id === UNCLAIMED ? "var(--plc-surface-hover)" : LEVEL_STYLE[level()].hover,
                        "--cap-mark": LEVEL_STYLE[level()].mark,
                      }}
                      aria-label={file ? `Open ${file}, ${fmt(loc())} LOC` : `${label()}, ${fmt(t.value)} LOC`}
                      data-capability={folder || file ? undefined : t.id}
                      data-cap-file-tile={file}
                      data-cap-folder={folder ?? undefined}
                      data-test-level={folder ? undefined : level()}
                      onClick={() => {
                        select(t.id);
                        if (file) props.onOpenAt(file);
                      }}
                      onPointerEnter={(e) => !folder && !file && t.id !== UNCLAIMED && hoverIn(t.id, e.currentTarget)}
                      onPointerLeave={hoverOut}
                      onFocus={(e) => !folder && !file && t.id !== UNCLAIMED && hoverIn(t.id, e.currentTarget, true)}
                      onBlur={hoverOut}
                    >
                      <Show when={fits()}>
                        <span class="cap-tile-title" classList={{ "cap-tile-folder": !!folder, "cap-tile-one": oneLine() && !folder }} style={{ "-webkit-line-clamp": oneLine() && !folder ? 1 : lines() }}>
                          {folder ? <For each={label().split("/")}>{(seg, i) => <>{i() ? "/" : ""}<wbr />{seg}</>}</For> : label()}
                        </span>
                        <Show when={showLoc()}>
                          <span class="cap-loc">
                            {fmt(loc())}
                            <Show when={!file && isWeak(level()) && t.w > 90}>
                              <span class="cap-tile-flag" style={{ color: LEVEL_STYLE[level()].mark }}>
                                {level() === "none" ? " · no test" : " · thin"}
                              </span>
                            </Show>
                          </span>
                        </Show>
                      </Show>
                    </button>
                  );
                }}
              </For>
              {/* A selected leaf is a group of file tiles: ring the whole group, above its tiles. */}
              <Show when={lay().groups.find((g) => g.id === selected() && !byId().get(g.id)?.children.length)}>
                {(g) => <div class="cap-ring" style={{ left: `${g().x}px`, top: `${g().y}px`, width: `${g().w}px`, height: `${g().h}px` }} data-cap-ring={g().id} />}
              </Show>
            </>
          )}
        </Show>
      </div>

      <Show when={railOpen()}>
        <aside class="cap-rail" classList={{ "cap-rail-over": narrow() }} data-cap-rail>
          <Show when={narrow()}>
            <button type="button" class="cap-rail-close" aria-label="Close the panel" onClick={() => (selected() ? select(null) : setRailShown(false))}>
              <X size={14} />
            </button>
          </Show>
          <Show when={errors().length}>
            <details class="cap-errors" data-cap-errors>
              <summary>
                {errors().length} capabilities check {errors().length === 1 ? "error" : "errors"}
              </summary>
              <For each={errors().slice(0, 8)}>
                {(d) => (
                  <p>
                    <Show when={d.node}>
                      <button type="button" class="cap-link" onClick={() => d.node && select(d.node)}>
                        {d.node}
                      </button>
                      {": "}
                    </Show>
                    {d.message}
                  </p>
                )}
              </For>
            </details>
          </Show>
          <Show
            when={props.map?.status === "checked" && (selected() === UNCLAIMED || folderOfUnclaimed(selected() ?? "") !== null)}
            fallback={
              <Show when={current()} fallback={<Overview map={props.map} byId={byId()} weakUnder={weakUnder} onSelect={select} onZoom={setZoom} onHover={hoverIn} onHoverOut={hoverOut} />}>
                {(n) => <Detail node={n()} byId={byId()} onSelect={select} onOpenAt={props.onOpenAt} />}
              </Show>
            }
          >
            <Unclaimed map={props.map} folder={folderOfUnclaimed(selected() ?? "")} onSelect={select} onOpenAt={props.onOpenAt} />
          </Show>
        </aside>
      </Show>

      <Show when={hover() && byId().get(hover()!.id)}>
        <HoverCard node={byId().get(hover()!.id)!} el={hover()!.el} crumb={crumb(hover()!.id)} />
      </Show>
    </div>
  );
}

/** A thin bar of linked test lines per 100 LOC, on a fixed scale. */
function TestBar(props: { node: CapNode; width?: number }) {
  const level = () => testLevel(props.node);
  const ratio = () => props.node.tests.lines_per_100_loc ?? 0;
  return (
    <span class="cap-bar" style={{ width: `${props.width ?? 56}px` }} aria-hidden="true">
      <span style={{ width: `${Math.min(100, (ratio() / BAR_FULL) * 100)}%`, background: LEVEL_STYLE[level()].mark }} />
    </span>
  );
}

/** The signal rows of a capability: code size and how much test code it links. */
function Signals(props: { node: CapNode; compact?: boolean }) {
  const n = () => props.node;
  const t = () => n().tests;
  return (
    <dl class="cap-signals">
      <dt>Code</dt>
      <dd class="tabular-nums">
        {fmt(n().loc.total)} LOC
        <span class="text-[var(--plc-on-subtle)]">
          {" "}
          · {n().loc.files} {n().loc.files === 1 ? "file" : "files"}
          {n().loc.shared_files ? ` · ${n().loc.shared_files} shared` : ""}
          {n().children.length ? ` · ${n().children.length} inside` : ""}
        </span>
      </dd>
      <dt>Tests</dt>
      <dd>
        <Show when={testLevel(n()) !== "group"} fallback={<span class="text-[var(--plc-on-subtle)]">No code of its own</span>}>
          <span class="flex items-center gap-2">
            <TestBar node={n()} />
            <span style={{ color: isWeak(testLevel(n())) ? LEVEL_STYLE[testLevel(n())].mark : undefined }}>{testsLine(n())}</span>
          </span>
          <Show when={!props.compact && t().unit_lines + t().e2e_lines > 0}>
            <span class="block text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]">
              {fmt(t().unit_lines)} unit · {fmt(t().e2e_lines)} end-to-end lines
            </span>
          </Show>
        </Show>
      </dd>
      <Show when={!props.compact && n().tasks.length}>
        <dt>Tasks</dt>
        <dd class="font-mono text-[11.5px]">{n().tasks.join(", ")}</dd>
      </Show>
    </dl>
  );
}

function HoverCard(props: { node: CapNode; el: HTMLElement; crumb: CapNode[] }) {
  const W = 380;
  let card: HTMLDivElement | undefined;
  const [cardH, setCardH] = createSignal(220);
  onMount(() => card && setCardH(card.offsetHeight));
  const pos = (): JSX.CSSProperties => {
    const r = props.el.getBoundingClientRect();
    const right = r.right + 10 + W < window.innerWidth;
    const left = right ? r.right + 10 : Math.max(8, r.left - 10 - W);
    const top = Math.max(8, Math.min(r.top, window.innerHeight - cardH() - 8));
    return { left: `${left}px`, top: `${top}px`, width: `${W}px` };
  };
  return (
    <Portal>
      <div ref={card} class="cap-card" style={pos()} role="tooltip" data-cap-card={props.node.id}>
        <div class="cap-card-crumb">{props.crumb.slice(0, -1).map((c) => c.title).join(" › ") || "Product area"}</div>
        <div class="cap-card-title">{props.node.title}</div>
        <p class="cap-card-promise">{props.node.promise}</p>
        <Signals node={props.node} compact />
        <div class="cap-card-foot">{props.node.children.length ? "Click the label to zoom in" : "Click for files and tests"}</div>
      </div>
    </Portal>
  );
}

function Overview(props: {
  map: CapMap | undefined;
  byId: Map<string, CapNode>;
  weakUnder: (id: string) => number;
  onSelect: (id: string) => void;
  onZoom: (id: string) => void;
  onHover: (id: string, el: HTMLElement) => void;
  onHoverOut: () => void;
}) {
  const areas = () => (props.map?.roots ?? []).map((id) => props.byId.get(id)!).sort((a, b) => b.loc.total - a.loc.total);
  const weak = () => (props.map ? weakest(props.map).slice(0, 7) : []);
  const loc = () => props.map?.loc;
  return (
    <Show when={props.map?.status === "checked"}>
      <div class="flex flex-col gap-4" data-cap-overview>
        <Show when={loc()}>
          {(l) => (
            <p class="cap-lede">
              <b>{props.map!.nodes.length} capabilities</b> in {areas().length} areas claim <b>{l().claimed_pct}%</b> of the code.{" "}
              <span class="text-[var(--plc-on-muted)]">{fmt(l().unclaimed)} LOC is unclaimed.</span>
            </p>
          )}
        </Show>
        <Show when={weak().length}>
          <section>
            <h3 class="cap-h">Weakest tests</h3>
            <ul class="flex flex-col" data-cap-weakest>
              <For each={weak()}>
                {(n) => (
                  <li>
                    <button
                      type="button"
                      class="cap-row"
                      onClick={() => props.onSelect(n.id)}
                      onPointerEnter={(e) => props.onHover(n.id, e.currentTarget)}
                      onPointerLeave={props.onHoverOut}
                    >
                      <span class="min-w-0">
                        <span class="block truncate">{n.title}</span>
                        <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">{props.byId.get(n.parent ?? "")?.title ?? "Area"}</span>
                      </span>
                      <span class="flex shrink-0 flex-col items-end gap-1">
                        <span class="text-[11.5px] tabular-nums" style={{ color: LEVEL_STYLE[testLevel(n)].mark }}>
                          {testLevel(n) === "none" ? "no test" : `${n.tests.lines_per_100_loc} / 100`}
                        </span>
                        <TestBar node={n} width={44} />
                      </span>
                    </button>
                  </li>
                )}
              </For>
            </ul>
          </section>
        </Show>
        <section>
          <h3 class="cap-h">Areas</h3>
          <ul class="flex flex-col">
            <For each={areas()}>
              {(a) => (
                <li>
                  <button type="button" class="cap-row cap-row-area" onClick={() => (a.children.length ? props.onZoom(a.id) : props.onSelect(a.id))}>
                    <span class="min-w-0">
                      <span class="flex items-baseline gap-2">
                        <span class="font-medium">{a.title}</span>
                        <Show when={props.weakUnder(a.id) > 0}>
                          <span class="text-[11px] tabular-nums text-[var(--plc-warning)]">{props.weakUnder(a.id)} weak</span>
                        </Show>
                      </span>
                      <span class="block text-[12px] leading-snug text-[var(--plc-on-muted)]">{a.promise}</span>
                    </span>
                    <span class="cap-loc shrink-0">{fmt(a.loc.total)}</span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </section>
      </div>
    </Show>
  );
}

/** The names an `only:` list narrows a file to; each opens the file at its line. */
function Anchors(props: { r: CapRef; onOpenAt: (at: string, line?: number) => void }) {
  return (
    <span class="cap-anchors">
      <For each={props.r.only ?? []}>
        {(a) => (
          <button type="button" class="cap-anchor" classList={{ "cap-file-bad": !a.resolved }} disabled={!a.resolved} onClick={() => props.onOpenAt(props.r.path, a.resolved?.line)}>
            {a.name}
          </button>
        )}
      </For>
    </span>
  );
}

/** A reference as a file-list row: the folder is named by the list, the file opens at its first `only:` name. */
function refItem(r: CapRef, onOpenAt: (at: string, line?: number) => void): FileItem {
  const only = r.only?.length ? r.only : null;
  const outline = r.role === "tests" && !only ? r.outline : undefined;
  return {
    path: r.path,
    loc: r.role === "tests" ? undefined : r.loc,
    start: r.role === "entry",
    bad: !r.resolves,
    line: only?.[0]?.resolved?.line,
    below: only ? <Anchors r={r} onOpenAt={onOpenAt} /> : outline?.length ? <TestOutline rows={outline} onOpen={(line) => onOpenAt(r.path, line)} /> : undefined,
  };
}

function Detail(props: {
  node: CapNode;
  byId: Map<string, CapNode>;
  onSelect: (id: string | null) => void;
  onOpenAt: (at: string, line?: number) => void;
}) {
  const code = () => props.node.refs.filter((r) => r.role !== "tests").map((r) => refItem(r, props.onOpenAt));
  const tests = () => props.node.refs.filter((r) => r.role === "tests").map((r) => refItem(r, props.onOpenAt));
  const kids = () => props.node.children.map((c) => props.byId.get(c)!).sort((a, b) => b.loc.total - a.loc.total);
  return (
    <div class="flex flex-col gap-3" data-cap-detail={props.node.id}>
      <div>
        <h2 class="cap-title">
          {props.node.title}
          <Show when={props.node.state === "planned"}>
            <span class="ml-2 text-xs font-normal text-[var(--plc-on-muted)]">planned</span>
          </Show>
        </h2>
        <p class="cap-promise">{props.node.promise}</p>
      </div>
      <Signals node={props.node} />
      <Show when={kids().length}>
        <section>
          <h3 class="cap-h">Inside</h3>
          <ul class="flex flex-col">
            <For each={kids()}>
              {(k) => (
                <li>
                  <button type="button" class="cap-row" onClick={() => props.onSelect(k.id)}>
                    <span class="flex min-w-0 items-center gap-2">
                      <i class="cap-dot" style={{ background: isWeak(testLevel(k)) ? LEVEL_STYLE[testLevel(k)].mark : "transparent" }} aria-hidden="true" />
                      <span class="truncate">{k.title}</span>
                    </span>
                    <span class="cap-loc shrink-0">{fmt(k.loc.total)}</span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </section>
      </Show>
      <Show when={code().length}>
        <section>
          <h3 class="cap-h">
            Files <span class="cap-h-count">{code().length}</span>
          </h3>
          <FileList files={code()} onOpen={props.onOpenAt} />
        </section>
      </Show>
      <Show when={tests().length}>
        <section>
          <h3 class="cap-h">
            Tests <span class="cap-h-count">{tests().length}</span>
          </h3>
          <FileList files={tests()} onOpen={props.onOpenAt} />
        </section>
      </Show>
      <Show when={props.node.docs.length}>
        <section>
          <h3 class="cap-h">Guides</h3>
          <ul class="flex flex-col gap-1">
            <For each={props.node.docs}>
              {(d) => (
                <li>
                  <button type="button" class="cap-file-path" onClick={() => props.onOpenAt(d)}>
                    <span class="cap-file-name">{d}</span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </section>
      </Show>
      <button type="button" class="cap-source" onClick={() => props.onOpenAt(props.node.file)}>
        Defined in {props.node.file}
      </button>
    </div>
  );
}

function Unclaimed(props: {
  map: CapMap | undefined;
  folder: string | null;
  onSelect: (id: string | null) => void;
  onOpenAt: (at: string, line?: number) => void;
}) {
  const groups = () => (props.map ? unclaimedGroups(props.map) : []);
  const group = () => groups().find((g) => g.folder === props.folder);
  return (
    <div class="flex flex-col gap-3" data-cap-detail={props.folder ? `unclaimed:${props.folder}` : "unclaimed"}>
      <div>
        <h2 class="cap-title">{props.folder ? <span class="cap-title-path">{props.folder}/</span> : "Unclaimed code"}</h2>
        <p class="cap-promise">
          <Show
            when={group()}
            fallback={
              <>
                {fmt(props.map?.loc?.unclaimed ?? 0)} LOC in {fmt(props.map?.loc?.unclaimed_files ?? 0)} files that no capability claims. Existing
                unclaimed code is allowed; a new file here fails <code class="font-mono text-[12px]">srcly capabilities check</code>.
              </>
            }
          >
            {(g) => (
              <>
                {fmt(g().loc)} LOC in {g().files.length} {g().files.length === 1 ? "file" : "files"} that no capability claims.
              </>
            )}
          </Show>
        </p>
      </div>
      <Show
        when={group()}
        fallback={
          <section>
            <h3 class="cap-h">
              Folders <span class="cap-h-count">{groups().length}</span>
            </h3>
            <ul class="flex flex-col">
              <For each={groups()}>
                {(g) => (
                  <li>
                    <button type="button" class="cap-row" onClick={() => props.onSelect(`${UNCLAIMED}:${g.folder}`)} data-cap-unclaimed-folder={g.folder}>
                      <span class="min-w-0 truncate font-mono text-[12px]">{g.folder}/</span>
                      <span class="flex shrink-0 items-baseline gap-2">
                        <span class="text-[11px] tabular-nums text-[var(--plc-on-subtle)]">
                          {g.files.length} {g.files.length === 1 ? "file" : "files"}
                        </span>
                        <span class="cap-loc w-[3.25rem] text-right">{fmt(g.loc)}</span>
                      </span>
                    </button>
                  </li>
                )}
              </For>
            </ul>
          </section>
        }
      >
        {(g) => (
          <section>
            <FileList files={g().files} base={g().folder} hideBase limit={8} onOpen={props.onOpenAt} />
          </section>
        )}
      </Show>
    </div>
  );
}

const CSS = `
.cap-view { --cap-gap: 2px; font-size: 13px; }
.cap-canvas { background: var(--plc-surface-muted); }
.cap-area { position: absolute; box-sizing: border-box; background: color-mix(in oklab, var(--plc-on-surface) 9%, var(--plc-surface)); border-radius: 3px; overflow: hidden; }
.cap-area-unclaimed { background: repeating-linear-gradient(135deg, var(--plc-surface) 0 7px, color-mix(in oklab, var(--plc-on-surface) 5%, var(--plc-surface)) 7px 8px); }
.cap-area-head { display: flex; align-items: baseline; gap: 6px; width: 100%; height: 22px; padding: 3px 7px 0; text-align: left; font-size: 12.5px; font-weight: 600; letter-spacing: -0.005em; color: var(--plc-on-surface); transition: color 140ms ease; }
.cap-area-unclaimed .cap-area-head { color: var(--plc-on-muted); font-weight: 500; }
.cap-area-hit { box-shadow: inset 0 -2px 0 var(--plc-accent); }
.cap-area-end { margin-left: auto; display: inline-flex; align-items: center; gap: 6px; align-self: center; flex: none; }
.cap-area-weak { font-size: 10.5px; font-weight: 500; color: var(--plc-warning); font-variant-numeric: tabular-nums; white-space: nowrap; }
.cap-area-mag { display: grid; place-items: center; color: var(--plc-on-subtle); opacity: 0; transition: opacity 140ms ease, color 140ms ease; }
.cap-area-mag-here { opacity: 1; }
.cap-area-zoom { cursor: zoom-in; }
.cap-area-zoom:has(.cap-area-mag-here) { cursor: zoom-out; }
.cap-area-zoom:hover .cap-area-mag, .cap-area-zoom:focus-visible .cap-area-mag { opacity: 1; color: var(--plc-accent); }
.cap-ring { position: absolute; box-sizing: border-box; pointer-events: none; z-index: 3; border-radius: 3px; box-shadow: inset 0 0 0 2px var(--plc-accent); }
.cap-loc { font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 10.5px; font-weight: 400; color: var(--plc-on-subtle); font-variant-numeric: tabular-nums; }
.cap-tile { position: absolute; box-sizing: border-box; display: flex; flex-direction: column; justify-content: flex-start; gap: 1px; overflow: hidden; padding: 4px 6px; text-align: left; border-radius: 2px; background: var(--cap-bg); color: var(--plc-on-surface); transition: background-color 140ms ease, opacity 160ms ease, filter 160ms ease, box-shadow 140ms ease; }
.cap-tile-title { display: -webkit-box; -webkit-box-orient: vertical; overflow: hidden; font-size: 11.5px; line-height: 14.5px; overflow-wrap: normal; hyphens: manual; flex: none; }
.cap-tile-one { display: block; white-space: nowrap; text-overflow: ellipsis; }
.cap-tile-file .cap-tile-title { font-size: 11px; color: var(--plc-on-muted); }
.cap-tile-folder { font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 10.5px; overflow-wrap: normal; hyphens: none; }
.cap-tile-flag { font-family: inherit; white-space: nowrap; }
.cap-tile-unclaimed { color: var(--plc-on-muted); }
.cap-tile-unclaimed .cap-tile-title { color: var(--plc-on-muted); }
@media (hover: hover) {
  .cap-tile:hover { background: var(--cap-bg-hover); }
  .cap-area-head:hover { color: var(--plc-accent); }
  .cap-row:hover { background: var(--plc-surface-hover); }
}
.cap-tile:active { transform: scale(0.99); }
.cap-tile:focus-visible, .cap-area-head:focus-visible, .cap-row:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: -2px; }
.cap-selected { box-shadow: inset 0 0 0 2px var(--plc-accent); z-index: 2; }
.cap-dim { opacity: 0.22; filter: saturate(0.2); }
.cap-filtering .cap-lit { box-shadow: inset 0 0 0 1.5px var(--plc-accent); }
.cap-rail { display: flex; flex-direction: column; gap: 12px; width: 360px; flex: none; overflow-y: auto; padding: 14px 16px 24px; border-left: 1px solid var(--plc-border); background: var(--plc-surface); }
.cap-rail-over { position: absolute; right: 0; top: 0; bottom: 0; z-index: 20; width: min(360px, 92%); box-shadow: var(--plc-menu-shadow); }
.cap-rail-close { position: absolute; right: 8px; top: 8px; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 4px; color: var(--plc-on-muted); }
.cap-rail-close:hover { background: var(--plc-surface-hover); }
.cap-lede { margin: 0; font-size: 13px; line-height: 1.5; }
.cap-h { margin: 0 0 4px; font-size: 10.5px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; color: var(--plc-on-muted); }
.cap-row { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 10px; padding: 5px 6px; margin: 0 -6px; width: calc(100% + 12px); border-radius: 4px; text-align: left; transition: background-color 120ms ease; }
.cap-row-area { align-items: flex-start; padding-block: 6px; }
.cap-dot { display: inline-block; width: 6px; height: 6px; border-radius: 999px; flex: none; }
.cap-title { margin: 0; font-size: 17px; font-weight: 600; line-height: 1.3; letter-spacing: -0.01em; text-wrap: balance; }
.cap-promise { margin: 6px 0 0; font-size: 14px; line-height: 1.55; color: var(--plc-on-surface); max-width: 60ch; }
.cap-signals { display: grid; grid-template-columns: 52px 1fr; gap: 5px 10px; margin: 0; font-size: 12.5px; }
.cap-signals dt { color: var(--plc-on-muted); font-size: 11.5px; padding-top: 1px; }
.cap-signals dd { margin: 0; min-width: 0; }
.cap-bar { position: relative; display: inline-block; height: 4px; border-radius: 2px; background: color-mix(in oklab, var(--plc-on-surface) 9%, var(--plc-surface)); overflow: hidden; flex: none; }
.cap-bar > span { position: absolute; inset: 0 auto 0 0; border-radius: 2px; }
.cap-h-count { font-weight: 400; letter-spacing: 0; color: var(--plc-on-subtle); }
.cap-title-path { font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.cap-files { display: flex; flex-direction: column; gap: 6px; }
.cap-files-base { font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; color: var(--plc-on-subtle); overflow-wrap: anywhere; margin-bottom: -2px; }
.cap-fgroup-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.cap-fgroup-dir { min-width: 0; font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; color: var(--plc-on-muted); overflow-wrap: anywhere; }
.cap-fgroup-files { display: flex; flex-direction: column; }
.cap-fgroup-nested { padding-left: 10px; border-left: 1px solid var(--plc-border); margin: 2px 0 0 3px; }
.cap-file { display: flex; flex-direction: column; min-width: 0; }
.cap-file-row { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; min-height: 21px; }
.cap-file-path { display: inline-flex; align-items: baseline; gap: 6px; min-width: 0; text-align: left; font-size: 12.5px; line-height: 1.4; padding: 1px 0; }
.cap-file-path:disabled { cursor: default; }
.cap-file-name { color: var(--plc-accent); overflow-wrap: normal; }
.cap-file-start { flex: none; font-size: 11px; color: var(--plc-on-subtle); }
@media (hover: hover) { .cap-file-path:not(:disabled):hover .cap-file-name, .cap-anchor:not(:disabled):hover, .cap-test-title:hover, .cap-more:hover, .cap-suite-count:hover { color: var(--plc-accent-hover); } }
.cap-file-path:focus-visible, .cap-test-title:focus-visible, .cap-more:focus-visible, .cap-suite-toggle:focus-visible, .cap-suite-count:focus-visible, .cap-anchor:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; border-radius: 2px; }
.cap-file-bad .cap-file-name, .cap-anchor.cap-file-bad { color: var(--plc-error); }
.cap-anchors { display: flex; flex-wrap: wrap; gap: 0 10px; padding: 0 0 2px 0; font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; }
.cap-anchor { color: var(--plc-on-muted); }
.cap-more { display: inline-flex; align-items: center; gap: 3px; padding: 2px 0; font-size: 11.5px; color: var(--plc-on-subtle); }
.cap-outline { display: flex; flex-direction: column; padding: 0 0 3px 0; }
.cap-outline-cases { padding-left: 15px; }
.cap-suite { display: flex; align-items: baseline; gap: 3px; min-width: 0; }
.cap-suite-toggle { flex: none; display: grid; place-items: center; width: 12px; height: 12px; align-self: center; color: var(--plc-on-subtle); transition: transform 140ms ease; }
.cap-suite-toggle[aria-expanded="true"] { transform: rotate(90deg); }
.cap-suite-count { flex: none; font-size: 11px; color: var(--plc-on-subtle); font-variant-numeric: tabular-nums; white-space: nowrap; }
.cap-test-title { min-width: 0; text-align: left; font-size: 12px; line-height: 1.4; color: var(--plc-on-muted); padding: 1px 0; }
.cap-suite-title { color: var(--plc-on-surface); }
.cap-outline > li > .cap-test-title { padding-left: 15px; }
.cap-test-dynamic { font-style: italic; color: var(--plc-on-subtle); }
.cap-source { align-self: flex-start; font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; color: var(--plc-on-subtle); }
.cap-source:hover, .cap-link-quiet:hover { color: var(--plc-accent); }
.cap-link { color: var(--plc-accent); }
.cap-errors { border-radius: 4px; background: color-mix(in oklab, var(--plc-error) 8%, var(--plc-surface)); padding: 6px 10px; font-size: 12px; }
.cap-errors summary { cursor: pointer; font-weight: 600; color: var(--plc-error); }
.cap-errors p { margin: 4px 0 0; overflow-wrap: anywhere; }
.cap-crumb { height: 24px; padding: 0 6px; border-radius: 4px; color: var(--plc-on-muted); }
.cap-crumb-here { color: var(--plc-on-surface); font-weight: 600; }
@media (hover: hover) { .cap-crumb:hover { background: var(--plc-surface-hover); } }
.cap-search { display: flex; align-items: center; gap: 6px; height: 26px; width: 230px; flex: none; padding: 0 8px; border: 1px solid var(--plc-border); border-radius: 6px; background: var(--plc-surface); color: var(--plc-on-subtle); cursor: text; }
.cap-search:focus-within { border-color: var(--plc-border-focus); box-shadow: 0 0 0 3px color-mix(in oklab, var(--plc-border-focus) 18%, transparent); }
.cap-search input { flex: 1; min-width: 0; height: 100%; border: 0; outline: 0; background: transparent; font-size: 12.5px; color: var(--plc-on-surface); }
.cap-search kbd { font-family: inherit; font-size: 10.5px; padding: 0 5px; border: 1px solid var(--plc-border); border-radius: 4px; color: var(--plc-on-subtle); }
.cap-weak { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 8px; border-radius: 6px; font-size: 12px; color: var(--plc-on-muted); transition: background-color 120ms ease; }
.cap-weak i { width: 7px; height: 7px; border-radius: 2px; }
.cap-weak:disabled { opacity: 0.45; cursor: not-allowed; }
.cap-weak[aria-pressed="true"] { background: var(--plc-surface-selected); color: var(--plc-on-surface); }
@media (hover: hover) { .cap-weak:hover { background: var(--plc-surface-hover); } }
.cap-card { position: fixed; z-index: 1000; pointer-events: none; padding: 12px 14px; border-radius: 8px; border: 1px solid var(--plc-border); background: var(--plc-surface); box-shadow: var(--plc-menu-shadow); font-size: 12.5px; animation: cap-card-in 140ms ease-out; }
.cap-card-crumb { font-size: 11px; color: var(--plc-on-subtle); }
.cap-card-title { margin-top: 1px; font-size: 14px; font-weight: 600; }
.cap-card-promise { margin: 6px 0 10px; font-size: 13px; line-height: 1.5; }
.cap-card-foot { margin-top: 10px; font-size: 11px; color: var(--plc-on-subtle); }
@keyframes cap-card-in { from { opacity: 0; transform: translateY(2px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .cap-card { animation: none; } .cap-tile, .cap-row { transition: none; } }
`;
