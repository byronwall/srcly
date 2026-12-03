import { For, Show, createEffect, createMemo, createSignal, on, onCleanup, onMount } from "solid-js";
import { PanelRight, Search, ZoomIn, ZoomOut } from "lucide-solid";
import { ViewTools } from "../viewToolbar";
import { setCapTrail } from "./trail";
import Neighborhood, { NEIGHBORHOOD_CSS } from "./Neighborhood";
import ScatterPlot from "../scatter/ScatterPlot";
import { QUADRANT_GRID, QUADRANT_COLORS } from "../scatter/scatterStyle";
import { assignQuadrant, type QuadrantId } from "../scatter/quadrants";
import FileList, { TestOutline, type FileItem } from "../../components/rail/FileList";
import { CLICK_HINT, HoverCard, RailPanel, RailSection } from "../../components/rail/Rail";
import {
  BLAST_HUE,
  QUALITY_HUE,
  QUALITY_LEVELS,
  TEST_GAPS,
  testGapPoints,
  OWNER,
  OWNER_HUE,
  OWNER_LEVELS,
  WINDOWS,
  fetchHistory,
  ownership,
  type History,
  layerLevels,
  layerHue,
  layerMix,
  layerScores,
  QUALITY_RULES,
  qualityScores,
  RISK,
  RISK_HUE,
  RISK_LEVELS,
  riskScores,
  scanRisk,
  MIN_HISTORY,
  MIN_SHARED,
  TOGETHER_HUE,
  TOGETHER_LEVELS,
  changesWith,
  fetchTogether,
  type Together,
  BLAST_LEVELS,
  WIDE,
  blastRadius,
  hueFill,
  CHANGE_LEVELS,
  LENSES,
  mapHealth,
  counted,
  CHANGE_STYLE,
  LEVEL_STYLE,
  changeFill,
  changeLevel,
  changedShares,
  edgeIndex,
  fetchEdges,
  unclaimedChanges,
  fetchChanged,
  fileShare,
  UNCLAIMED,
  WEAK_LEVELS,
  isWeak,
  MEASURES,
  fileReach,
  fileSize,
  layout,
  matches,
  sized,
  claimNames,
  fetchDecls,
  testLevel,
  unclaimedGroups,
  weakest,
  type CapGuide,
  type CapMap,
  type CapNode,
  type CapRef,
  type CapEdge,
  type CapEdges,
  type Change,
  type ChangedFiles,
  type Lens,
  type LevelDef,
  type Measure,
  type FileDecls,
  type Scored,
  type TestLevel,
} from "./model";

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");
/** A share as a percent people read: "<1%" for a sliver, never "0%" for a change. */
const pct = (share: number) => (share > 0 && share < 0.01 ? "<1%" : `${Math.round(share * 100)}%`);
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

/** What box areas and their numbers measure (`size` in the URL; LOC by default). One view, so one signal for it and its rail. */
const [measure, setMeasureSignal] = createSignal<Measure>(MEASURES.find((m) => m.id === readParam("size"))?.id ?? "loc");
const setMeasure = (m: Measure) => {
  setMeasureSignal(m);
  writeParam("size", m === "loc" ? null : m);
};
const unit = () => MEASURES.find((m) => m.id === measure())!.unit;

/** The breadcrumb's "All areas": the whole map, nothing zoomed or selected. */
const ALL = "__all";

/** ⌘-click (Ctrl on Windows and Linux) zooms, like a double-click; a bare click only selects. */
const zoomKey = (e: MouseEvent) => e.metaKey || e.ctrlKey;

const folderOfUnclaimed = (id: string) => (id.startsWith(`${UNCLAIMED}:`) ? id.slice(UNCLAIMED.length + 1) : null);

/** The Tests legend's filter for code no capability claims: not a test level, but it has no linked tests. */
const LOOSE = "unclaimed";
const filesWord = (n: number) => (n === 1 ? "file" : "files");
const baseName = (path: string) => path.slice(path.lastIndexOf("/") + 1);

/** "5 capabilities and 4 unclaimed files change": the partners by kind, with the verb that agrees. */
function partnersLine(caps: number, files: number): string {
  const parts = [caps || !files ? `${caps} ${caps === 1 ? "capability" : "capabilities"}` : "", files ? `${files} unclaimed ${filesWord(files)}` : ""].filter(Boolean);
  return `${parts.join(" and ")} ${caps + files === 1 ? "changes" : "change"}`;
}

/** How a node's tests read in one line. `titleOf` names the ancestor an inherited test comes from. */
function testsLine(n: CapNode, titleOf: (id: string) => string = (id) => id): string {
  const level = testLevel(n);
  if (level === "group") return "No code of its own";
  if (level === "untested") return `Untested on purpose: ${n.reason ?? "no reason given"}`;
  if (level === "inherited") return `No test of its own; covered end to end by ${[...new Set(n.tests.inherited_from!.filter((t) => t.resolves).map((t) => titleOf(t.node)))].join(", ")}`;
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
  /** The scan tree (the treemap's data), for the Risk lens; undefined until a scan is loaded. */
  scan?: unknown;
  onOpenAt: (at: string, line?: number) => void;
  /** Read the map again, after the view edited an area file. */
  onMapChanged?: () => void;
}) {
  let canvas: HTMLDivElement | undefined;
  let root: HTMLDivElement | undefined;
  let searchInput: HTMLInputElement | undefined;
  const [size, setSize] = createSignal({ w: 0, h: 0 });
  const [viewWidth, setViewWidth] = createSignal(1600);
  const [zoom, setZoomSignal] = createSignal<string | null>(readParam("capzoom"));
  const [selected, setSelectedSignal] = createSignal<string | null>(readParam("cap"));
  const [query, setQuery] = createSignal("");
  /** A file tile picked on the map: ringed there and marked in the rail's file list. */
  const [fileSel, setFileSel] = createSignal<string | null>(null);
  /** Show only tiles at this color level (a legend chip): a weak-test level or a change level. */
  const [levelOnly, setLevelOnly] = createSignal<string | null>(null);
  const [lens, setLensSignal] = createSignal<Lens>(LENSES.find((l) => l.id === readParam("color"))?.id ?? "weak");
  /** Changed since: `pr` (merge base with the default branch), `week`, or a ref; `caphead` pins the head (default: the working tree). */
  const [since, setSinceSignal] = createSignal(readParam("capbase") ?? "pr");
  const head = readParam("caphead");
  /** Test gaps (`plot=gaps`): the map gives way to a 2x2 of churn against test lines. */
  const [gaps, setGapsSignal] = createSignal(readParam("plot") === "gaps");
  const setGaps = (on: boolean) => {
    setGapsSignal(on);
    writeParam("plot", on ? "gaps" : null);
  };
  const [cut, setCut] = createSignal({ x: TEST_GAPS.x.cutoff, y: TEST_GAPS.y.cutoff });
  const [quadrant, setQuadrant] = createSignal<QuadrantId>("high_x");
  /** The history window in days (`capwin`), for Ownership and Test gaps. */
  const [win, setWinSignal] = createSignal(WINDOWS.includes(Number(readParam("capwin"))) ? Number(readParam("capwin")) : 90);
  const setWin = (d: number) => {
    setWinSignal(d);
    writeParam("capwin", d === 90 ? null : String(d));
  };
  /** The hovered element itself, not a saved rect: the card is placed from it while it is still on screen. */
  /** `file`: a file tile, whose card names the file and what it says it does. */
  const [hover, setHover] = createSignal<{ id: string; el: HTMLElement; file?: string } | null>(null);
  /** Narrow views: the rail is shown over the map on demand (always when something is selected). */
  const [railShown, setRailShown] = createSignal(false);
  let hoverTimer: number | undefined;
  /** A guide picked beside the breadcrumb (`guide=`): the rail walks its sections, the map dims the rest. */
  const [guideId, setGuideSignal] = createSignal<string | null>(readParam("guide"));
  /** The guide section under the pointer in the rail: the map lights only its capabilities. */
  const [sectionAt, setSectionAt] = createSignal<number | null>(null);

  const setLens = (l: Lens) => {
    setLensSignal(l);
    setLevelOnly(null);
    writeParam("color", l === "weak" ? null : l);
  };
  const setSince = (b: string) => {
    setSinceSignal(b);
    writeParam("capbase", b === "pr" ? null : b);
  };
  const setGuide = (id: string | null) => {
    setGuideSignal(id);
    setSectionAt(null);
    writeParam("guide", id);
    // A guide reads from the whole map: start it with nothing zoomed or selected.
    if (id) {
      setZoom(null);
      select(null);
    }
  };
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
    if (id !== selected()) setFileSel(null);
    setSelectedSignal(id);
    writeParam("cap", id);
    setHover(null);
    if (id === null) {
      setRailShown(false);
      setLinksMode(false);
    }
  };

  onMount(() => {
    const ro = new ResizeObserver(() => {
      if (canvas) setSize({ w: canvas.clientWidth, h: canvas.clientHeight });
      if (root) setViewWidth(root.clientWidth);
    });
    if (canvas) ro.observe(canvas);
    if (root) ro.observe(root);
    const bar = lensBar?.closest<HTMLElement>(".plc-view-toolbar");
    const barRo = new ResizeObserver(fitToolbar);
    if (bar) barRo.observe(bar);
    onCleanup(() => barRo.disconnect());
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [contenteditable]");
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchInput?.focus();
      } else if (e.key === "Escape") {
        // A dialog over the view (the code preview) takes its own Escape; the rail keeps its place.
        if (e.defaultPrevented || document.querySelector('[aria-modal="true"]')) return;
        if (linksMode()) setLinksMode(false);
        else if (query()) setQuery("");
        else if (levelOnly()) setLevelOnly(null);
        else if (reachFile()) setFileSel(null);
        else if (selected()) select(null);
        else if (gaps()) setGaps(false);
        else if (focus()) setZoom(byId().get(focus()!)!.parent);
        else return;
        if (typing) (e.target as HTMLElement).blur();
      }
    };
    // Back and Forward restore the URL; follow it, so the rail and zoom match.
    const onPop = () => {
      setSelectedSignal(readParam("cap"));
      setZoomSignal(readParam("capzoom"));
      setLinksModeSignal(readParam("links") === "1");
      setGapsSignal(readParam("plot") === "gaps");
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
    return layout(m, focus(), w, h, LABEL_PX, measure());
  });
  const narrow = () => viewWidth() < NARROW_PX;
  /**
   * The toolbar row is shared with the view switcher and scrolls sideways when full, which hides the
   * legend. Compact (chip names off, short lens labels) whenever the full row does not fit; leave it
   * once the row is as wide as the full controls needed.
   */
  const [compact, setCompact] = createSignal(false);
  let lensBar: HTMLDivElement | undefined;
  let fullNeed = 0;
  const fitToolbar = () => {
    const bar = lensBar?.closest<HTMLElement>(".plc-view-toolbar");
    if (!bar) return;
    if (!compact() && bar.scrollWidth > bar.clientWidth + 1) {
      fullNeed = bar.scrollWidth;
      setCompact(true);
    } else if (compact() && bar.clientWidth >= fullNeed) setCompact(false);
  };
  /** A breadcrumb's target: an area zooms in and shows its detail; a capability is selected where it lives. */
  const goTo = (id: string | null) => {
    if (id === ALL) id = null;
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
  // --- Color by: each lens marks the few tiles that answer its question; the rest stay neutral.
  // Changed data is read once per base and kept, and read as soon as the map is: the switch shows its
  // count before it is picked, and switching lenses or going back to a base never waits or flashes.
  const [changedCache, setChangedCache] = createSignal<Record<string, ChangedFiles>>({});
  createEffect(
    on([() => (props.map?.status === "checked" ? props.map.root : undefined), since], ([rootPath, base]) => {
      if (!rootPath || changedCache()[base]) return;
      const days = /^d(\d+)$/.exec(base)?.[1];
      // A window (last 30 or 90 days) reads the history input: every commit in it, not a diff against one base.
      const read: Promise<ChangedFiles> = days
        ? fetchHistory(rootPath, Number(days)).then((h) =>
            h.status === "ok" ? { status: "ok", base: { ref: base, label: `last ${days} days`, sha: "", subject: `${h.window.commits} ${h.window.commits === 1 ? "commit" : "commits"}` }, head: null, files: h.files } : h
          )
        : fetchChanged(rootPath, base, head);
      void read.then((r) => setChangedCache((c) => ({ ...c, [base]: r })));
    })
  );
  // A new scan of the repo can change the diff: read it again.
  createEffect(on(() => props.map, () => setChangedCache({}), { defer: true }));
  const changedNow = () => changedCache()[since()];
  // Edges from the import graph, read once per map in the background: the first read builds the
  // graph (seconds on a big repo), so nothing waits for it.
  const [edges, setEdges] = createSignal<CapEdges | undefined>();
  createEffect(
    on(
      () => (props.map?.status === "checked" ? props.map : undefined),
      (m) => {
        setEdges(undefined);
        if (m?.root) void fetchEdges(m.root).then((r) => props.map === m && setEdges(r));
      }
    )
  );
  const links = createMemo(() => {
    const e = edges();
    return e?.status === "ok" ? edgeIndex(e.edges) : null;
  });
  /** A capability's links for the inspector: its edges both ways, or why there are none to show. */
  const linksOf = (id: string): Links => {
    const e = edges();
    if (!e) return { state: "reading" };
    if (e.status === "unavailable") return { state: "none", reason: e.reason };
    if (e.na[id]) return { state: "none", reason: e.na[id] };
    return { state: "ok", uses: links()?.uses.get(id) ?? [], usedBy: links()?.usedBy.get(id) ?? [] };
  };
  /** Links mode (`links=1`): the selection's neighborhood replaces the map until Esc or ← Map. */
  const [linksMode, setLinksModeSignal] = createSignal(readParam("links") === "1");
  const setLinksMode = (on: boolean) => {
    setLinksModeSignal(on);
    writeParam("links", on ? "1" : null);
  };
  /** A Files row under Blast counts that file; the links picture is of the whole capability, so it closes. */
  const pickFile = (f: string) => {
    if (linksMode()) setLinksMode(false);
    setFileSel(fileSel() === f ? null : f);
  };
  /** The links picture is of the whole capability, so opening it drops a one-file count. */
  const openLinks = () => {
    if (reachFile()) setFileSel(null);
    setLinksMode(true);
  };
  /**
   * The selection's partners on the map, by the box on screen that holds each one (a deeper capability
   * counts for its parent's box): `into` imports it, `out` is imported by it. Null with no selection.
   */
  const linkMarks = createMemo(() => {
    // Changes with has its own partners on the map; import rings there would answer a different question.
    if (lens() === "together") return null;
    const lay = boxes();
    const sel = selected();
    const l = links();
    if (!lay || !sel || !l || !byId().has(sel)) return null;
    // Outside the import graph there is nothing to mark: the chip and the inspector name the reason instead.
    const e = edges();
    if (e?.status === "ok" && e.na[sel]) return null;
    // Capabilities on screen: tiles, and the boxes a zoomed area draws a leaf or its own files as. An area's
    // box is not one: its own code has a tile of its own, and a ring on the whole area would claim it all.
    const shown = new Set([...lay.tiles.filter((t) => !t.file).map((t) => t.id), ...lay.groups.filter((g) => byId().has(g.id) && (g.own || !byId().get(g.id)!.children.length)).map((g) => g.id)]);
    const place = (id: string) => {
      for (let n = byId().get(id); n; n = n.parent ? byId().get(n.parent) : undefined) if (shown.has(n.id)) return n.id;
      return null;
    };
    const into = new Map<string, number>();
    const out = new Map<string, number>();
    // A picked file under Blast: ring only what imports that file.
    if (reachFile()) {
      const r = reach();
      if (!r) return null;
      // A box that holds several claimants counts each importing file once.
      const files = new Map<string, Set<string>>();
      for (const c of r.caps) {
        const t = place(c.id);
        if (t && t !== sel) files.set(t, new Set([...(files.get(t) ?? []), ...c.files]));
      }
      for (const [t, f] of files) into.set(t, f.size);
      return { into, out, users: r.caps.length, used: null };
    }
    for (const e of l.usedBy.get(sel) ?? []) {
      const t = place(e.from);
      if (t && t !== sel) into.set(t, (into.get(t) ?? 0) + e.imports);
    }
    for (const e of l.uses.get(sel) ?? []) {
      const t = place(e.to);
      if (t && t !== sel) out.set(t, (out.get(t) ?? 0) + e.imports);
    }
    return { into, out, users: (l.usedBy.get(sel) ?? []).length, used: (l.uses.get(sel) ?? []).length };
  });
  /** The selection's box on screen (its tile, or its group of file tiles), for the link chip. */
  const placeOfSelection = createMemo(() => {
    const lay = boxes();
    const sel = selected();
    if (!lay || !sel) return null;
    return lay.tiles.find((t) => !t.file && t.id === sel) ?? lay.groups.find((g) => g.id === sel) ?? null;
  });
  /** A tile inside the selection (itself, or a capability or file under it): never faded by its links. */
  const inSelection = (id: string) => !!selected() && crumb(id).some((c) => c.id === selected());
  /** The main branch by its short name ("main"), once Git has named it. */
  const mainLabel = () => {
    const r = changedCache().pr;
    return r?.status === "ok" ? r.base.label.replace(/^origin\//, "") : "main";
  };
  /** The last good result, kept on screen while a new base is read, so nothing blanks out. */
  let lastOk: Extract<ChangedFiles, { status: "ok" }> | undefined;
  const changedFiles = createMemo(() => {
    const r = changedNow();
    if (r?.status === "ok") lastOk = r;
    return r?.status === "unavailable" ? undefined : lastOk;
  });
  const folderChanges = createMemo(() => {
    const c = changedFiles();
    return c && props.map ? unclaimedChanges(props.map, c.files) : new Map<string, number>();
  });
  const changes = createMemo(() => {
    const c = changedFiles();
    return c && props.map ? changedShares(props.map, c.files) : new Map<string, Change>();
  });
  // --- Scored lenses (Blast radius and later): one score map each, read from its server input.
  const blast = createMemo(() => {
    const e = edges();
    return e?.status === "ok" && props.map ? blastRadius(props.map, e.edges, e.na) : null;
  });
  /** The file the Blast lens counts instead of its capability: one picked on the map or in the Files list. */
  const reachFile = () => {
    const f = fileSel();
    return lens() === "blast" && f && current()?.refs.some((r) => r.path === f && r.role !== "tests") ? f : null;
  };
  const reach = createMemo(() => {
    const e = edges();
    const f = reachFile();
    return f && e?.status === "ok" && props.map ? fileReach(props.map, e.importers, f) : null;
  });
  /** Each of the selection's code files with the number of capabilities that import it; null where the graph does not read it. */
  const fileCounts = createMemo(() => {
    const e = edges();
    const sel = current();
    if (lens() !== "blast" || !sel || e?.status !== "ok" || !props.map) return new Map<string, number | null>();
    return new Map(sel.refs.filter((r) => r.role !== "tests").map((r) => [r.path, fileReach(props.map!, e.importers, r.path)?.caps.length ?? null]));
  });
  /** The capabilities that import the picked file, its own capability marked; the lead of a file's blast radius. */
  const fileLead = (): Lead | null => {
    const f = reachFile();
    const sel = current();
    const e = edges();
    if (!f || !sel || !e || e.status !== "ok") return null;
    const name = baseName(f);
    const back = { label: "Count the whole capability", run: () => setFileSel(null) };
    const r = reach();
    if (!r) return { hue: BLAST_HUE, text: `${name}: n/a, the import graph does not read it`, rows: [], clear: back };
    const k = r.caps.length;
    const whole = blast()?.counts.get(sel.id) ?? 0;
    return {
      hue: BLAST_HUE,
      strong: `${name}: ${k} ${k === 1 ? "capability" : "capabilities"}`,
      text: k === 1 ? "imports it" : "import it",
      rows: r.caps.map((c) => ({
        label: c.id === sel.id ? "This capability" : (byId().get(c.id)?.title ?? c.id),
        value: `${baseName(c.files[0])}${c.files.length > 1 ? ` +${c.files.length - 1}` : ""}`,
        open: c.id === sel.id ? undefined : () => select(c.id),
        title: c.files.join("\n"),
      })),
      note: `This file only. ${r.loose.length ? `Unclaimed code imports it too: ${r.loose.map(baseName).join(", ")}. ` : ""}The whole capability: ${whole} other ${whole === 1 ? "capability imports" : "capabilities import"} its files.`,
      clear: back,
    };
  };
  /** Whether the import graph reads any capability's code (one outside `na` with code of its own). */
  const blastMeasured = () => {
    const e = edges();
    return e?.status === "ok" && (props.map?.nodes ?? []).some((n) => n.loc.direct > 0 && !e.na[n.id]);
  };
  // Commits as the capabilities each touched, read once per map in the background (about 2 s on Visual Notes).
  const [together, setTogether] = createSignal<Together | undefined>();
  let togetherFor: CapMap | undefined;
  createEffect(() => {
    const m = props.map;
    if (m?.status !== "checked" || !m.root || togetherFor === m) return;
    togetherFor = m;
    setTogether(undefined);
    void fetchTogether(m.root).then((r) => props.map === m && setTogether(r));
  });
  /** Changes with… follows the selection: its partners, or null with no selection or no history. */
  const partners = createMemo(() => {
    const t = together();
    const sel = current();
    return t?.status === "ok" && sel ? changesWith(t, sel.id) : null;
  });
  const risk = createMemo(() => {
    const m = props.map;
    return m?.status === "checked" && m.root && props.scan ? riskScores(m, scanRisk(props.scan, m.root)) : null;
  });
  const quality = createMemo(() => (props.map?.status === "checked" ? qualityScores(props.map) : null));
  // History per window, read once per map and window in the background, like the other inputs.
  const [histCache, setHistCache] = createSignal<Record<number, History>>({});
  createEffect(on(() => props.map, () => setHistCache({}), { defer: true }));
  createEffect(
    on([() => (props.map?.status === "checked" ? props.map : undefined), win], ([m, d]) => {
      if (!m?.root || histCache()[d]) return;
      void fetchHistory(m.root, d).then((r) => props.map === m && setHistCache((c) => ({ ...c, [d]: r })));
    })
  );
  const history = () => histCache()[win()];
  const gapPoints = createMemo(() => {
    const h = history();
    if (h?.status !== "ok" || props.map?.status !== "checked") return [];
    return testGapPoints(props.map, h.files).map((p) => {
      const folder = folderOfUnclaimed(p.id);
      return { node: { name: folder !== null ? `Unclaimed: ${folder}/` : byId().get(p.id)!.title, type: "capability", path: p.id }, x: p.x, y: p.y };
    });
  });
  const gapGroups = createMemo(() => {
    const out: Record<QuadrantId, { id: string; x: number; y: number }[]> = { high_both: [], high_x: [], high_y: [], low_both: [] };
    for (const p of gapPoints()) out[assignQuadrant(p.x, p.y, cut().x, cut().y)].push({ id: p.node.path, x: p.x, y: p.y });
    // Furthest from the "settled, tested" corner first: most churn, then fewest test lines.
    for (const k of Object.keys(out) as QuadrantId[]) out[k].sort((a, b) => b.x - a.x || a.y - b.y);
    return out;
  });
  const looseFolders = createMemo(() => new Map((props.map ? unclaimedGroups(props.map) : []).map((g) => [g.folder, g])));
  /** The code no capability claims: its files and LOC; null when everything is claimed. */
  const loose = () => {
    const l = props.map?.loc;
    return l && l.unclaimed_files > 0 ? { files: l.unclaimed_files, loc: l.unclaimed } : null;
  };
  const gapsNote = () => {
    const h = history();
    // The centered panel, not the corner note, which would sit on a quadrant's name.
    if (!h) return { loading: "", unavailable: `Reading the last ${win()} days of history…` };
    if (h.status === "unavailable") return { loading: "", unavailable: `No Git history: ${h.reason}` };
    return { loading: "", unavailable: gapPoints().length ? "" : "No built capability with code of its own to plot" };
  };
  const owners = createMemo(() => {
    const h = history();
    return h?.status === "ok" && props.map?.status === "checked" ? ownership(props.map, h) : null;
  });
  const layers = createMemo(() => (props.map?.status === "checked" && props.map.layers ? layerScores(props.map) : null));
  /** The lenses this map can answer: Layer only with `[layers]` rules in srcly.toml. */
  const lenses = () => LENSES.filter((l) => l.id !== "layer" || layers());
  /** The active scored lens with its hue and levels; null under Weak tests and Changes. */
  const scored = createMemo((): (Scored & { hue: string; levels: LevelDef[] }) | null => {
    if (lens() === "quality" && quality()) return { ...quality()!, hue: QUALITY_HUE, levels: QUALITY_LEVELS };
    if (lens() === "owner" && owners()) return { ...owners()!, hue: OWNER_HUE, levels: OWNER_LEVELS };
    if (lens() === "layer" && layers()) return { ...layers()!, hue: layerHue(props.map!, props.map!.layers![0]?.name ?? ""), levels: layerLevels(props.map!) };
    if (lens() === "blast" && blast()) return { ...blast()!, hue: BLAST_HUE, levels: BLAST_LEVELS };
    if (lens() === "together" && partners() && partners()!.history >= MIN_HISTORY) return { ...partners()!, hue: TOGETHER_HUE, levels: TOGETHER_LEVELS };
    if (lens() === "risk" && risk()) return { ...risk()!, hue: RISK_HUE, levels: RISK_LEVELS };
    return null;
  });
  /** Why the active lens shows no color yet: its input is still read, or there is none (the reason). Null once it has data. */
  const lensWait = (): string | null => {
    if (lens() === "blast") {
      const e = edges();
      if (!e) return "Reading the import graph…";
      if (e.status === "unavailable") return `Blast radius: n/a, ${e.reason}`;
      return blastMeasured() ? null : "Blast radius: n/a, no capability's code is in the import graph";
    }
    if (lens() === "changed") {
      const r = changedNow();
      return changedFiles() ? null : r?.status === "unavailable" ? r.reason : "Reading Git…";
    }
    if (lens() === "layer" && !layers()) return props.map ? "Layer: n/a, srcly.toml has no [layers] rules" : "Reading the map…";
    if (lens() === "owner") {
      const h = history();
      if (!h) return "Reading the history…";
      if (h.status === "unavailable") return `Ownership: n/a, ${h.reason}`;
      if (!h.window.commits) return `Ownership: n/a, no commit in the last ${h.window.days} days`;
    }
    if (lens() === "risk" && !risk()) return "Reading the scan…";
    if (lens() === "risk" && !risk()!.detail.size) return "Risk: n/a, the scan has none of the map's code files";
    if (lens() === "together") {
      const t = together();
      if (t?.status === "unavailable") return `Changes with: n/a, ${t.reason}`;
      if (!current()) return "Select a capability to see what changes with it";
      if (!t) return "Reading the history…";
      const h = partners()!.history;
      if (h < MIN_HISTORY) return `${current()!.title}: too little history (${h} ${h === 1 ? "commit" : "commits"})`;
    }
    return null;
  };
  /** A lens's count for the switch, or why there is none: still reading, or no data (never a 0 that means "unknown"). */
  const lensCount = (id: Lens): number | "reading" | "n/a" | "select" | "few" => {
    if (id === "weak") return weakTotal();
    if (id === "changed") {
      const r = changedNow();
      return !r ? "reading" : r.status === "ok" ? changes().size : "n/a";
    }
    // Zero only when something was measured: a scan with none of the map's files has no count.
    if (id === "risk") return !risk() ? "reading" : risk()!.detail.size ? risk()!.scores.size : "n/a";
    if (id === "quality") return quality()?.scores.size ?? "reading";
    if (id === "owner") {
      const h = history();
      return !h ? "reading" : h.status === "ok" && h.window.commits ? (owners()?.scores.size ?? 0) : "n/a";
    }
    if (id === "layer") return layers()?.mixed.size ?? "n/a";
    if (id === "together") {
      const t = together();
      // It counts partners of the selection: nothing to count before one is picked.
      if (t?.status === "unavailable") return "n/a";
      if (!current()) return "select";
      if (!t) return "reading";
      // Under the history minimum there is no measurement: never "0 partners".
      return partners()!.history < MIN_HISTORY ? "few" : partners()!.scores.size;
    }
    const e = edges();
    // Zero only when something was measured: a map whose code the graph does not read has no count.
    return !e ? "reading" : e.status === "ok" && blastMeasured() ? (blast()?.scores.size ?? 0) : "n/a";
  };
  /** The marked level of a capability under the current lens; null is neutral. */
  const markOf = (n: CapNode): string | null => {
    if (lens() === "weak") return isWeak(testLevel(n)) ? testLevel(n) : null;
    const sc = scored();
    if (sc || lens() !== "changed") return sc?.scores.get(n.id)?.level ?? null;
    const c = changes().get(n.id);
    return c ? changeLevel(c.share) : null;
  };
  const legend = (): LevelDef[] =>
    lens() === "weak"
      ? WEAK_LEVELS.map((l) => ({ ...l, mark: LEVEL_STYLE[l.id].mark }))
      : lens() === "changed"
        ? CHANGE_LEVELS.map((l) => ({ ...l, mark: CHANGE_STYLE[l.id].mark }))
        : (scored()?.levels ?? []);
  const levelCounts = createMemo(() => {
    const out: Record<string, number> = {};
    for (const n of props.map?.nodes ?? []) {
      const m = markOf(n);
      if (m) out[m] = (out[m] ?? 0) + 1;
    }
    return out;
  });
  /** Marked capabilities under an area (and the area itself), for its header. */
  const markedUnder = (id: string): number => {
    const n = byId().get(id);
    if (!n) return 0;
    // Layer colors every capability; its count is the mixed ones, as the switch says.
    const hit = lens() === "layer" ? !!layers()?.mixed.has(id) : !!markOf(n);
    return (hit ? 1 : 0) + n.children.reduce((s, c) => s + markedUnder(c), 0);
  };
  /** The Changes lens's line for a capability: its share and the base, or null under another lens. */
  const lensChange = (id: string): { change: Change | null; since: string } | null => {
    const c = changedFiles();
    if (lens() !== "changed" || !c) return null;
    return { change: changes().get(id) ?? null, since: sinceText(c) };
  };
  const weakTotal = createMemo(() => (props.map?.nodes ?? []).filter((n) => isWeak(testLevel(n))).length);
  /** The active lens's unit for a count ("3 weak", "1 partner"). */
  const markWord = (n: number) => {
    const unit = LENSES.find((l) => l.id === lens())!.unit;
    return n === 1 && unit.endsWith("s") ? unit.slice(0, -1) : unit;
  };
  /** The hue of the active lens, for its counts and lines. */
  const lensHue = () => (lens() === "weak" ? "var(--plc-warning)" : lens() === "changed" ? "var(--plc-chart-6)" : `var(${scored()?.hue ?? BLAST_HUE})`);
  /** The rail's ranking for a scored lens: the same signal the tiles show, strongest first. */
  const rankedScores = createMemo((): Ranked | null => {
    const sc = scored();
    if (!sc) return null;
    const rows = [...sc.scores]
      .map(([id, v]) => ({ n: byId().get(id)!, v }))
      .filter((r) => r.n)
      .sort((a, b) => b.v.value - a.v.value || b.n.loc.direct - a.n.loc.direct);
    const na = Object.keys(sc.na).length;
    if (lens() === "owner") {
      const h = history() as Extract<History, { status: "ok" }>;
      return {
        title: "Most concentrated",
        summary: rows.length
          ? `${rows.length} ${rows.length === 1 ? "capability has" : "capabilities have"} one author behind ${OWNER.most * 100}% or more of the lines changed in the last ${h.window.days} days.`
          : `No capability has one author behind ${OWNER.most * 100}% or more of the lines changed in the last ${h.window.days} days.`,
        note: `${h.window.commits} ${h.window.commits === 1 ? "commit" : "commits"}${h.mailmap ? ", .mailmap applied" : ""}${na ? `; ${na} with no change in the window` : ""}.`,
        hue: sc.hue,
        rows: rows.slice(0, 10).map((r) => ({ n: r.n, value: r.v.flag, strength: r.v.strength })),
      };
    }
    if (lens() === "layer") {
      // Mixed capabilities first: the ones whose code spans layers, by how evenly it spans them.
      const mixed = rows.filter((r) => layers()!.mixed.has(r.n.id)).sort((a, b) => a.v.value - b.v.value || b.n.loc.total - a.n.loc.total);
      return {
        title: "Most mixed",
        summary: mixed.length
          ? `${mixed.length} ${mixed.length === 1 ? "capability has" : "capabilities have"} code in more than one layer, the most even split first.`
          : "Every capability's code sits in one layer.",
        hue: sc.hue,
        rows: mixed.slice(0, 10).map((r) => ({ n: r.n, value: r.v.flag, strength: r.v.strength })),
      };
    }
    if (lens() === "quality") {
      // The check's own Next fixes, in its order: the worst of each rule in turn.
      const fixes = (props.map?.next_fixes ?? []).filter((d) => d.node && byId().has(d.node));
      const most = Math.max(1, ...fixes.map((d) => d.loc));
      return {
        title: "Next fixes",
        summary: rows.length
          ? `${rows.length} ${rows.length === 1 ? "capability has" : "capabilities have"} map-quality warnings. The check's next fixes, the worst of each rule in turn:`
          : "No map-quality warning: no borrowed test, oversized leaf, shared file or long promise.",
        hue: sc.hue,
        rows: fixes.map((d) => ({ n: byId().get(d.node!)!, value: d.loc ? `${d.rule} · ${fmt(d.loc)} LOC` : d.rule, strength: d.loc / most })),
      };
    }
    if (lens() === "risk") {
      const d = risk()!.detail;
      return {
        title: "Riskiest",
        summary: rows.length
          ? `${rows.length} ${rows.length === 1 ? "capability has" : "capabilities have"} a function at CCN ${RISK.elevated.ccn}+ or ${RISK.elevated.perK}+ findings per 1,000 LOC.`
          : `No capability has a function at CCN ${RISK.elevated.ccn}+ or ${RISK.elevated.perK}+ findings per 1,000 LOC.`,
        note: na ? `${na} with files the scan does not have.` : undefined,
        hue: sc.hue,
        rows: rows.slice(0, 10).map((r) => {
          const x = d.get(r.n.id)!;
          return { n: r.n, value: `CCN ${x.ccn ?? "–"} · ${x.perK === null ? "–" : x.perK.toFixed(1)}/k`, strength: r.v.strength };
        }),
      };
    }
    if (lens() === "together") {
      const p = partners()!;
      const t = together() as Extract<Together, { status: "ok" }>;
      return {
        title: `Changes with ${current()!.title}`,
        summary: rows.length || p.loose.length
          ? `${partnersLine(rows.length, p.loose.length)} with it in at least ${MIN_SHARED} and 10% of its ${p.history} commits.`
          : `No capability or unclaimed file changes with it in at least ${MIN_SHARED} and 10% of its ${p.history} commits.`,
        files: p.loose.map((f) => ({ path: f.path, value: `${f.shared} · ${Math.round(f.share * 100)}%`, strength: Math.min(1, f.share / 0.5), title: `Last: ${f.last}` })),
        note: `Last ${t.scanned} first-parent commits${t.dropped ? `; ${t.dropped} that touch more than 20 capabilities are left out` : ""}.`,
        hue: sc.hue,
        rows: rows.slice(0, 10).map((r) => ({ n: r.n, value: `${p.detail.get(r.n.id)!.shared} · ${Math.round(r.v.value * 100)}%`, strength: r.v.strength })),
      };
    }
    return {
      title: "Widest blast radius",
      summary: rows.length
        ? `${rows.length} ${rows.length === 1 ? "capability is" : "capabilities are"} imported by ${WIDE} or more others, parent capabilities that claim files included.`
        : `No capability is imported by ${WIDE} or more others.`,
      note: na ? `${na} with no import graph for their files.` : undefined,
      hue: sc.hue,
      rows: rows.slice(0, 10).map((r) => ({ n: r.n, value: `${r.v.value} use it`, strength: r.v.strength })),
    };
  });
  /** The card and inspector lead for a scored lens: why this capability has its color, or that it has none. */
  const leadOf = (id: string): Lead | null => {
    if (lens() === "owner" && owners()) {
      const o = owners()!;
      const n = byId().get(id);
      if (!n) return null;
      const d = o.detail.get(id);
      const h = history() as Extract<History, { status: "ok" }>;
      const co = h.codeowners ? (d?.owners.length ? `CODEOWNERS: ${d.owners.join(", ")}` : `CODEOWNERS (${h.codeowners.file}) names no owner for its files`) : undefined;
      if (!d) return { hue: OWNER_HUE, text: "No code of its own", rows: [] };
      if (o.na[id]) return { hue: OWNER_HUE, text: `Ownership: n/a, ${o.na[id]}`, rows: [], note: co };
      const top = d.authors[0];
      return {
        hue: OWNER_HUE,
        strong: top.name,
        text: `made ${pct(top.lines / d.lines)} of the ${fmt(Math.round(d.lines))} lines changed in the last ${h.window.days} days`,
        rows: d.authors.slice(0, 3).map((a) => ({ label: a.name, value: `${fmt(Math.round(a.lines))} lines · ${pct(a.lines / d.lines)}` })),
        more: d.authors.length > 3 ? d.authors.length - 3 : 0,
        note: co,
      };
    }
    if (lens() === "layer" && layers()) {
      const n = byId().get(id);
      if (!n) return null;
      const parts = layerMix(props.map!, n);
      if (!parts.length) return { hue: "--plc-on-subtle", text: "No code", rows: [] };
      const v = layers()!.scores.get(id);
      return {
        hue: v?.hue ?? "--plc-on-subtle",
        strong: v ? v.level : undefined,
        text: v ? `is its largest layer (${pct(v.value)} of its code)` : "Most of its code matches no layer rule",
        rows: parts.map((p) => ({ label: p.name ?? "no layer", value: `${fmt(p.loc)} LOC · ${pct(p.loc / n.loc.total)}` })),
        note: "Rolled up over its children. A file goes to the first layer whose glob matches.",
      };
    }
    if (lens() === "quality") {
      const n = byId().get(id);
      if (!n) return null;
      const k = n.quality?.issues ?? 0;
      const found = (props.map?.diagnostics ?? []).filter((d) => d.node === id && QUALITY_RULES.includes(d.rule));
      return {
        hue: QUALITY_HUE,
        strong: k ? `${k}` : undefined,
        text: k ? `map-quality ${k === 1 ? "warning" : "warnings"}: the map is valid, but not yet clear here` : "No map-quality warning",
        rows: found.slice(0, 5).map((d) => ({ label: d.message, value: d.rule })),
        more: found.length > 5 ? found.length - 5 : 0,
        note: found[0]?.suggestion ? `Fix: ${found[0].suggestion}` : undefined,
      };
    }
    if (lens() === "risk") {
      const r = risk();
      const n = byId().get(id);
      if (!r || !n) return null;
      if (n.loc.direct <= 0) return { hue: RISK_HUE, text: "No code of its own", rows: [] };
      if (r.na[id]) return { hue: RISK_HUE, text: `Risk: n/a, ${r.na[id]}`, rows: [] };
      const d = r.detail.get(id)!;
      const level = r.scores.get(id)?.level;
      const rows: Lead["rows"] = [];
      if (d.worst) {
        const w = d.worst;
        rows.push({ label: `${w.name} in ${w.path.slice(w.path.lastIndexOf("/") + 1)}`, value: `CCN ${d.ccn}`, open: () => props.onOpenAt(w.path, w.line) });
      } else rows.push({ label: "Worst function", value: d.ccn === null ? "no functions" : `CCN ${d.ccn}` });
      // Name a partial rate: findings are counted over the code a checker covered.
      const partial = d.perK !== null && d.checkedLoc < d.loc * 0.999 ? `, ${pct(d.checkedLoc / d.loc)} of its code checked` : "";
      rows.push({ label: "Findings", value: d.perK === null ? "not checked yet" : `${d.perK.toFixed(1)} per 1,000 LOC (${Math.round(d.findings)}${partial})` });
      return {
        hue: RISK_HUE,
        strong: level ? (level === "high" ? "High" : "Elevated") : undefined,
        text: level
          ? "risk: its worst function and its findings rate"
          : d.ccn === null || d.perK === null
            ? `Not marked: ${d.ccn === null ? "no function measured" : "no file checked yet"}, and the other input is under the bands`
            : partial
              ? `Not marked on the ${pct(d.checkedLoc / d.loc)} of its code that was checked: under CCN ${RISK.elevated.ccn} and ${RISK.elevated.perK} findings per 1,000 LOC`
              : `Low risk: under CCN ${RISK.elevated.ccn} and ${RISK.elevated.perK} findings per 1,000 LOC`,
        rows,
        note: "File level: the worst function in any file it claims.",
      };
    }
    if (lens() === "together") {
      const p = partners();
      const sel = current();
      if (!p || !sel || p.history < MIN_HISTORY) return null;
      if (id === sel.id) return { hue: TOGETHER_HUE, strong: `${p.history}`, text: `commits changed it; ${partnersLine(p.scores.size, p.loose.length)} with it`, rows: [] };
      const d = p.detail.get(id);
      if (!d) return { hue: TOGETHER_HUE, text: `Never changed in the same commit as ${sel.title}`, rows: [] };
      return {
        hue: TOGETHER_HUE,
        strong: `${d.shared} of ${p.history}`,
        text: `commits that changed ${sel.title} changed this too (${Math.round((d.shared / p.history) * 100)}%)`,
        rows: [],
        note: `Last: ${d.last}`,
      };
    }
    if (lens() !== "blast") return null;
    const e = edges();
    const n = byId().get(id);
    if (!n || !e || e.status !== "ok") return null;
    if (n.loc.direct <= 0) return { hue: BLAST_HUE, text: "No code of its own", rows: [] };
    if (e.na[id]) return { hue: BLAST_HUE, text: `Blast radius: n/a, ${e.na[id]}`, rows: [] };
    const into = links()?.usedBy.get(id) ?? [];
    const count = blast()?.counts.get(id) ?? 0;
    const parents = into.map((x) => byId().get(x.from)).filter((n) => n?.children.length).map((n) => n!.title);
    const split = parents.length ? `Of these ${count}, ${count - parents.length} are leaf capabilities and ${parents.length} ${parents.length === 1 ? "has" : "have"} capabilities inside (${parents.join(", ")}), counted for their own files. ` : "";
    return {
      hue: BLAST_HUE,
      strong: count >= WIDE ? `${count}` : undefined,
      text: count === 0 ? "No other capability imports its code" : `${count >= WIDE ? "" : count + " "}other ${count === 1 ? "capability imports" : "capabilities import"} its code${count < WIDE ? ` (marked from ${WIDE})` : ""}`,
      rows: into.slice(0, 5).map((x) => ({ label: byId().get(x.from)?.title ?? x.from, value: `${x.imports} ${x.imports === 1 ? "import" : "imports"}` })),
      more: into.length > 5 ? into.length - 5 : 0,
      note: `${split}File level: a file's importers count for every capability that claims it, and an import through a re-export counts for the file that defines the name. Select a file to count its importers only, with imports that name it as a re-export.`,
    };
  };
  /** A tile is lit when it matches the search and the legend filter; others fade back. */
  const lit = (id: string): boolean => {
    const n = byId().get(id);
    if (!n) return !query() && !levelOnly();
    if (levelOnly() && markOf(n) !== levelOnly()) return false;
    return matches(n, query());
  };
  /** An unclaimed folder is lit by the unclaimed filter, when its path or a file matches the search. */
  const litFolder = (folder: string): boolean => {
    const q = query().trim().toLowerCase();
    if (levelOnly() !== LOOSE) return false;
    return !q || (looseFolders().get(folder)?.files.some((f) => f.path.toLowerCase().includes(q)) ?? false);
  };
  const filtering = () => !!query().trim() || !!levelOnly();
  const guide = createMemo((): CapGuide | null => props.map?.guides?.find((g) => g.id === guideId()) ?? null);
  /** The capabilities the guide (or the section under the pointer) shows. */
  const guideShown = createMemo(() => {
    const g = guide();
    if (!g) return null;
    const at = sectionAt();
    return new Set((at === null ? g.sections : [g.sections[at]]).flatMap((sec) => sec?.nodes ?? []));
  });
  /** A tile is in the guide when it, or an area above it, is named by a section. */
  const inGuide = (id: string) => !!guideShown() && crumb(id).some((c) => guideShown()!.has(c.id));
  /** One result set for the count, the highlights and Enter: every matching capability, areas included, and the lit unclaimed folders. */
  const results = createMemo((): string[] =>
    filtering() ? [...(props.map?.nodes ?? []).map((n) => n.id).filter(lit), ...[...looseFolders().keys()].filter(litFolder).map((f) => `${UNCLAIMED}:${f}`)] : []
  );
  const errors = () => (props.map?.diagnostics ?? []).filter((d) => d.severity === "error");
  /** The `uses:` targets of a capability that the check found no import behind. */
  const unbackedOf = (id: string) =>
    new Set((props.map?.diagnostics ?? []).filter((d) => d.rule === "unbacked-use" && d.node === id).map((d) => /^uses: (\S+) /.exec(d.message)?.[1] ?? ""));

  const hoverIn = (id: string, el: HTMLElement, now = false, file?: string) => {
    window.clearTimeout(hoverTimer);
    const open = () => {
      // The element can be gone by the time the delay ends (a click re-rendered the rail): no card then.
      const r = el.getBoundingClientRect();
      if (el.isConnected && r.width > 0 && r.height > 0) setHover({ id, el, file });
    };
    if (now || hover()) open();
    else hoverTimer = window.setTimeout(open, HOVER_OPEN_MS);
  };
  const hoverOut = () => {
    window.clearTimeout(hoverTimer);
    hoverTimer = window.setTimeout(() => setHover(null), 120);
  };

  // A lens or a base changes the toolbar's controls: check the fit after they render.
  // Measure the full row again first: both steps run before the next paint, so nothing flickers.
  createEffect(
    on([lens, since, win, () => changedNow()], () =>
      requestAnimationFrame(() => {
        setCompact(false);
        fitToolbar();
      }),
      { defer: true }
    )
  );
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
    // "All areas" always leads: one click from anywhere back to the whole map, nothing zoomed or selected.
    const guides = (props.map?.guides ?? []).map((g) => ({ id: g.id, title: g.title }));
    setCapTrail({ crumbs: [{ id: ALL, title: "All areas" }, ...crumbs], go: goTo, guides, guide: guide()?.id ?? null, pickGuide: setGuide });
  });
  onCleanup(() => setCapTrail(null));

  // With no map there is nothing to search, color or inspect: the canvas holds the start panel alone.
  const noMap = () => props.map?.status === "no-map";
  const railOpen = () => !noMap() && (!narrow() || selected() !== null || railShown());

  return (
    <div ref={root} class="cap-view relative flex h-full min-h-0 w-full" data-view="capabilities" data-cap-status={props.map?.status ?? "loading"} data-cap-guide={guide()?.id}>
      <style>{CSS + NEIGHBORHOOD_CSS}</style>
      <Show when={!noMap()}>
        <ViewTools>
        <label class="cap-search" data-cap-search>
          <Search size={13} aria-hidden="true" />
          <input
            ref={searchInput}
            type="search"
            placeholder="Search"
            aria-label="Find a capability or file"
            value={query()}
            onInput={(e) => setQuery(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              const first = results()[0];
              if (first) select(first);
            }}
          />
          <Show when={query()}>
            <span class="tabular-nums text-[11px] text-[var(--plc-on-subtle)]" data-cap-matches>{results().length}</span>
          </Show>
          <kbd class={query() ? "hidden" : ""}>/</kbd>
        </label>
        <select class="cap-since" aria-label="Size by" title={MEASURES.find((m) => m.id === measure())!.hint} onChange={(e) => setMeasure(e.currentTarget.value as Measure)} data-cap-size>
          <For each={MEASURES}>
            {(m) => (
              <option value={m.id} selected={measure() === m.id}>
                Size: {m.label}
              </option>
            )}
          </For>
        </select>
        <div ref={lensBar} class="cap-seg" role="radiogroup" aria-label="Color by" data-cap-lens={lens()}>
          <For each={lenses()}>
            {(l) => {
              /** The count, or why there is none: still reading, or the lens has no data (never a 0 that means "unknown"). */
              const count = () => lensCount(l.id);
              const says = () => {
                const c = count();
                if (l.id === "weak" && typeof c === "number" && loose()) return `${l.says(c)}. ${fmt(loose()!.files)} unclaimed ${filesWord(loose()!.files)} (${fmt(loose()!.loc)} LOC) have no linked tests`;
                return typeof c === "number" ? l.says(c) : c === "reading" ? `${l.label}: reading` : c === "select" ? `${l.label}: select a capability to count its partners` : c === "few" ? `${l.label}: too little history for the selection` : `${l.label}: no data`;
              };
              return (
                <button type="button" role="radio" aria-checked={lens() === l.id} aria-label={says()} title={says()} data-cap-lens-option={l.id} onClick={() => setLens(l.id)}>
                  {compact() || narrow() ? l.short : l.label}
                  <span class="cap-seg-count" data-cap-lens-count>
                    {(() => {
                      const c = count();
                      // Every width keeps the unit: a bare number reads as "0 tests" (#548). Compact rows shorten the name instead.
                      if (c === "reading") return "…";
                      if (c === "n/a") return "n/a";
                      if (c === "select" || c === "few") return "–";
                      const files = l.id === "together" ? (partners()?.loose.length ?? 0) : 0;
                      return files ? `${counted(c, l.unit)} · ${files} unclaimed` : counted(c, l.unit);
                    })()}
                  </span>
                </button>
              );
            }}
          </For>
        </div>
        <button type="button" class="cap-weak" aria-pressed={gaps()} title={TEST_GAPS.description} onClick={() => setGaps(!gaps())} data-cap-gaps-toggle>
          Test gaps 2x2
        </button>
        <Show when={lens() === "owner" || gaps()}>
          <select class="cap-since" aria-label="History window" onChange={(e) => setWin(Number(e.currentTarget.value))} data-cap-window>
            <For each={WINDOWS}>
              {(d) => (
                <option value={d} selected={win() === d}>
                  last {d} days
                </option>
              )}
            </For>
          </select>
        </Show>
        <Show when={lens() === "changed"}>
          <select class="cap-since" aria-label="Changed since" onChange={(e) => setSince(e.currentTarget.value)} data-cap-since>
            <option value="pr" selected={since() === "pr"}>
              since {mainLabel()}
            </option>
            <option value="commit" selected={since() === "commit"}>
              last commit
            </option>
            <option value="week" selected={since() === "week"}>
              last 7 days
            </option>
            <For each={WINDOWS}>
              {(d) => (
                <option value={`d${d}`} selected={since() === `d${d}`}>
                  last {d} days
                </option>
              )}
            </For>
            <Show when={!["pr", "week", "commit", ...WINDOWS.map((d) => `d${d}`)].includes(since())}>
              <option value={since()} selected>
                since {changedFiles()?.base.sha.slice(0, 7) ?? since()}
              </option>
            </Show>
          </select>
        </Show>
        <Show
          when={!lensWait() && !reachFile()}
          fallback={
            <Show
              when={!lensWait()}
              fallback={
                <span class="cap-lens-note" data-cap-lens-note>
                  {lensWait()}
                </span>
              }
            >
              <button type="button" class="cap-weak" aria-pressed="true" title="Count the whole capability" onClick={() => setFileSel(null)} data-cap-reach-file>
                Importers of {baseName(reachFile()!)} only ×
              </button>
            </Show>
          }
        >
          <div class="flex shrink-0 items-center gap-1" role="group" aria-label="Show one color">
            <For each={legend()}>
              {(l) => (
                <button
                  type="button"
                  class="cap-weak"
                  disabled={!levelCounts()[l.id]}
                  aria-pressed={levelOnly() === l.id}
                  title={l.hint}
                  aria-label={`${l.label}: ${levelCounts()[l.id] ?? 0}`}
                  data-cap-level={l.id}
                  onClick={() => setLevelOnly(levelOnly() === l.id ? null : l.id)}
                >
                  <i style={{ background: l.mark }} aria-hidden="true" />
                  {/* The count first, then what it counts, in every width: a dot and a bare number read as "0 tests". */}
                  <span class="tabular-nums">{levelCounts()[l.id] ?? 0}</span>
                  <span class="opacity-80">{compact() || narrow() ? l.short : l.label.toLowerCase()}</span>
                </button>
              )}
            </For>
            <Show when={lens() === "weak" && loose()}>
              {(l) => (
                <button
                  type="button"
                  class="cap-weak"
                  aria-pressed={levelOnly() === LOOSE}
                  title={`No linked tests: ${fmt(l().loc)} LOC in ${fmt(l().files)} ${filesWord(l().files)} that no capability claims`}
                  aria-label={`Unclaimed code with no linked tests: ${fmt(l().loc)} LOC in ${fmt(l().files)} ${filesWord(l().files)}`}
                  data-cap-level={LOOSE}
                  onClick={() => setLevelOnly(levelOnly() === LOOSE ? null : LOOSE)}
                >
                  <i class="cap-loose-mark" aria-hidden="true" />
                  <span class="tabular-nums">{fmt(l().files)}</span>
                  <span class="opacity-80">unclaimed · {fmt(l().loc)} LOC</span>
                </button>
              )}
            </Show>
          </div>
        </Show>
        <Show when={narrow()}>
          <button type="button" class="cap-weak" aria-pressed={railOpen()} data-cap-rail-toggle onClick={() => (railOpen() ? select(null) : setRailShown(true))}>
            <PanelRight size={13} aria-hidden="true" />
            Overview
            <Show when={errors().length}>
              <span class="tabular-nums text-[var(--plc-error)]">
                {errors().length} {errors().length === 1 ? "error" : "errors"}
              </span>
            </Show>
          </button>
        </Show>
        </ViewTools>
      </Show>

      <div ref={canvas} class="cap-canvas relative min-w-0 flex-1 overflow-hidden" classList={{ "cap-filtering": filtering() }}>
        <Show when={props.map === undefined}>
          {/* Areas-shaped placeholders hold the layout while the map is read (about a second, more on a cold start). */}
          <div class="cap-skeleton" aria-busy="true" aria-label="Reading the capabilities map" data-cap-loading>
            <For each={[0, 1, 2, 3, 4, 5, 6, 7]}>{() => <div />}</For>
            {/* Named, so the placeholders never read as a map that failed to draw. */}
            <p class="cap-loading-note" role="status">
              Reading the capabilities map. The first visit after a change re-checks every claim, which can take several seconds on a large repo.
            </p>
          </div>
        </Show>
        <Show when={props.map?.status === "no-map"}>
          <NoMap map={props.map!} />
        </Show>
        <Show when={props.map?.status === "unavailable"}>
          <div class="max-w-prose p-4 text-sm text-[var(--plc-on-muted)]">The capabilities map could not be read: {props.map?.reason ?? "unknown reason"}.</div>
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
                  const weak = () => (unclaimed || leaf() ? 0 : markedUnder(g.id));
                  // One click selects (the rail shows it, the map stays). Zooming is the magnifier or a double-click.
                  const zoomBox = () => (here() ? setZoom(n()?.parent ?? null) : setZoom(g.id));
                  return (
                    <div
                      class="cap-area"
                      classList={{
                        "cap-area-unclaimed": unclaimed,
                        "cap-link-in": (g.own || !n()?.children.length) && !!linkMarks()?.into.has(g.id),
                        "cap-link-out": (g.own || !n()?.children.length) && !!linkMarks()?.out.has(g.id),
                      }}
                      style={{ left: `${g.x}px`, top: `${g.y}px`, width: `${g.w}px`, height: `${g.h}px` }}
                      data-cap-area={g.id}
                    >
                      <div class="cap-area-head" classList={{ "cap-area-hit": !unclaimed && !!query().trim() && lit(g.id) }}>
                        <button
                          type="button"
                          class="cap-area-title"
                          classList={{ "cap-area-title-selected": selected() === g.id }}
                          aria-label={unclaimed ? "Unclaimed code" : `Select ${n()?.title}`}
                          onClick={(e) => (zoomKey(e) && !unclaimed ? zoomBox() : select(unclaimed ? UNCLAIMED : g.id))}
                          onDblClick={() => !unclaimed && zoomBox()}
                          onPointerEnter={(e) => !unclaimed && hoverIn(g.id, e.currentTarget)}
                          onPointerLeave={hoverOut}
                        >
                          <Show when={g.rank}>
                            <span class="cap-rank" data-cap-rank>{g.rank}</span>
                          </Show>
                          <span class="truncate">{unclaimed ? "Unclaimed code" : n()?.title}</span>
                          <Show when={g.own}>
                            <span class="cap-area-own">own files</span>
                          </Show>
                          <Show when={g.w > 120}>
                            <span class="rail-loc">{fmt(g.value)}</span>
                          </Show>
                          <Show when={unclaimed && lens() === "weak" && g.w > 260}>
                            <span class="cap-area-loose-note">no linked tests</span>
                          </Show>
                          <Show when={weak() > 0 && g.w > 210}>
                            <span class="cap-area-weak" style={{ color: lensHue() }}>
                              {weak()} {markWord(weak())}
                            </span>
                          </Show>
                        </button>
                        <Show when={!unclaimed && g.w > 90}>
                          <button
                            type="button"
                            class="cap-area-mag"
                            classList={{ "cap-area-mag-here": here() }}
                            aria-label={here() ? `Zoom out of ${n()?.title}` : `Zoom into ${n()?.title}`}
                            data-cap-zoom={g.id}
                            onClick={zoomBox}
                          >
                            {here() ? <ZoomOut size={13} /> : <ZoomIn size={13} />}
                          </button>
                        </Show>
                      </div>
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
                  /** A declaration claimed through `only:`: its tile is named for it and opens at it. */
                  const decl = t.decl?.rest ? undefined : t.decl;
                  /** The part of a shared file's share that its named declarations do not cover. */
                  const rest = !!t.decl?.rest;
                  const label = () =>
                    rest ? `rest of ${file!.slice(file!.lastIndexOf("/") + 1)}` : decl ? decl.name : file ? file.slice(file.lastIndexOf("/") + 1) : folder ?? (t.own && t.group === t.id && n()!.children.length ? `Own files · ${n()!.refs.filter((r) => r.role !== "tests").length}` : n()?.title ?? "");
                  /** A file's own LOC, for its change share (its tile is sized by the capability's share of it). */
                  const loc = () => (file ? n()?.refs.find((r) => r.path === file)?.loc ?? t.value : t.value);
                  /** The number a tile shows: a file's whole-file value by the measure, else the tile's size. */
                  const shown = () => {
                    if (decl) return decl.lines;
                    if (rest) return t.value;
                    const r = file ? n()?.refs.find((x) => x.path === file) : undefined;
                    return r ? fileSize(r, measure()) : t.value;
                  };
                  /** This tile's change share under Changes: its own file's, or its capability's. */
                  const changeShare = (): number | null => {
                    if (lens() !== "changed") return null;
                    if (file) {
                      const d = changedFiles()?.files[file];
                      return d ? fileShare(d[0], d[1], loc()) : null;
                    }
                    if (folder) return folderChanges().get(folder) ?? null;
                    return changes().get(t.id)?.share ?? null;
                  };
                  const paint = () => {
                    const c = changeShare();
                    // Unclaimed code stays hatched, unless the Changed lens finds changes in it.
                    if (folder || t.id === UNCLAIMED) return c === null ? { bg: "transparent", hover: "var(--plc-surface-hover)", mark: LEVEL_STYLE.group.mark } : changeFill(c);
                    if (lens() === "weak") return LEVEL_STYLE[level()];
                    // Counting one file: capability counts step back, and only the rings speak.
                    if (reachFile()) return LEVEL_STYLE.solid;
                    const sc = scored();
                    if (sc) {
                      const v = sc.scores.get(t.id);
                      return v ? hueFill(v.hue ?? sc.hue, v.strength) : LEVEL_STYLE.solid;
                    }
                    return c === null ? LEVEL_STYLE.solid : changeFill(c);
                  };
                  const flag = (): string | null => {
                    if (file && lens() === "weak") return null;
                    if (lens() === "weak") return isWeak(level()) ? (level() === "none" ? " · no test" : " · thin") : level() === "untested" ? " · untested" : level() === "inherited" ? " · end to end" : null;
                    if (reachFile()) return null;
                    if (scored()) {
                      const v = file ? undefined : scored()!.scores.get(t.id);
                      return v ? ` · ${v.flag}` : null;
                    }
                    const c = changeShare();
                    return c === null ? null : ` · ${pct(c)}`;
                  };
                  /** ⌘/Ctrl-click or double-click acts: a capability (or an area's own code) zooms in; a file, the deepest level, opens. */
                  const act = () => {
                    if (file) props.onOpenAt(file, decl?.line);
                    else if (!folder && t.id !== UNCLAIMED) setZoom(t.id);
                  };
                  const fits = () => t.w > 46 && t.h > 18;
                  /** A capability tile that is itself a parent: its children show as outlines below its title, and a badge counts them. */
                  const kids = () => (!file && !folder && !t.own ? (n()?.children.length ?? 0) : 0);
                  const nested = () => kids() > 0 && lay().inner.some((b) => b.group === t.id);
                  // A word wider than the tile would break mid-word ("Comma nd"): one line with an ellipsis instead.
                  const oneLine = () => !!file || nested() || Math.max(...label().split(/\s+/).map((w) => w.length)) * 6.6 > t.w - 12;
                  // Title lines that fit above the LOC line (14px each), so nothing is cut through.
                  const showLoc = () => t.h >= 38;
                  const lines = () => Math.max(1, Math.min(4, Math.floor((t.h - 8 - (showLoc() ? 14 : 0)) / 14.5)));
                  return (
                    <button
                      type="button"
                      class="cap-tile"
                      classList={{
                        "cap-tile-unclaimed": !!folder || t.id === UNCLAIMED,
                        "cap-selected": (file ? fileSel() === file : selected() === t.id) && t.id !== UNCLAIMED,
                        "cap-tile-file": !!file,
                        "cap-tile-rest": rest,
                        "cap-lit": filtering() && (folder ? litFolder(folder) : lit(t.id)),
                        "cap-dim": (filtering() && (folder ? !litFolder(folder) : !lit(t.id))) || (!!guide() && (!!folder || t.id === UNCLAIMED || !inGuide(t.id))),
                        "cap-guide-lit": !!guide() && !folder && t.id !== UNCLAIMED && inGuide(t.id),
                        "cap-link-in": !file && !!linkMarks()?.into.has(t.id),
                        "cap-link-out": !file && !!linkMarks()?.out.has(t.id),
                        "cap-link-fade": !!linkMarks() && !inSelection(t.id) && !linkMarks()!.into.has(t.id) && !linkMarks()!.out.has(t.id),
                      }}
                      style={{
                        left: `${t.x}px`,
                        top: `${t.y}px`,
                        width: `${t.w}px`,
                        height: `${t.h}px`,
                        "--cap-bg": paint().bg,
                        "--cap-bg-hover": paint().hover,
                        "--cap-mark": paint().mark,
                      }}
                      aria-label={decl ? `Open ${decl.name} in ${file}, ${fmt(decl.lines)} lines` : file ? `Open ${file}, ${fmt(shown())} ${unit()}` : `${label()}, ${fmt(t.value)} ${unit()}`}
                      data-capability={folder || file ? undefined : t.id}
                      data-cap-file-tile={file}
                      data-cap-decl={decl?.name}
                      title={decl ? `${decl.name} in ${file}` : undefined}
                      data-cap-folder={folder ?? undefined}
                      data-test-level={folder ? undefined : level()}
                      data-change={changeShare() === null ? undefined : changeLevel(changeShare()!)}
                      data-lens-level={file || folder ? undefined : (scored()?.scores.get(t.id)?.level ?? undefined)}
                      onClick={(e) => {
                        if (zoomKey(e)) return act();
                        select(t.id);
                        setFileSel(file ?? null);
                      }}
                      onDblClick={act}
                      onPointerEnter={(e) => !folder && t.id !== UNCLAIMED && hoverIn(t.id, e.currentTarget, false, file)}
                      onPointerLeave={hoverOut}
                      onFocus={(e) => !folder && t.id !== UNCLAIMED && hoverIn(t.id, e.currentTarget, true, file)}
                      onBlur={hoverOut}
                    >
                      <Show when={fits()}>
                        <span class="cap-tile-title" classList={{ "cap-tile-folder": !!folder, "cap-tile-one": oneLine() && !folder }} style={{ "-webkit-line-clamp": oneLine() && !folder ? 1 : lines() }}>
                          <Show when={t.rank}>
                            <span class="cap-rank" data-cap-rank>{t.rank}</span>
                          </Show>
                          {folder ? <For each={label().split("/")}>{(seg, i) => <>{i() ? "/" : ""}<wbr />{seg}</>}</For> : label()}
                        </span>
                        <Show when={showLoc()}>
                          <span class="rail-loc">
                            {fmt(shown())}
                            <Show when={kids() > 0 && t.w > 100}>
                              <span class="cap-kids" data-cap-kids={kids()}>
                                {" "}+{kids()} {kids() === 1 ? "child" : "children"}
                              </span>
                            </Show>
                            <Show when={flag() && t.w > 90}>
                              <span class="cap-tile-flag" style={{ color: paint().mark }}>
                                {flag()}
                              </span>
                            </Show>
                          </span>
                        </Show>
                        <Show when={lens() === "layer" && !file && !folder && n() && layerMix(props.map!, n()!)}>
                          {(parts) => (
                            <span class="cap-layer-bar" aria-hidden="true" data-cap-layer-bar>
                              <For each={parts()}>{(p) => <span style={{ flex: `${p.loc} 0 0`, background: p.name ? `var(${layerHue(props.map!, p.name)})` : "var(--plc-divider)" }} />}</For>
                            </span>
                          )}
                        </Show>
                        <Show when={!file && t.h >= 54 && t.w > 90 && (linkMarks()?.into.get(t.id) || linkMarks()?.out.get(t.id))}>
                          <span class="cap-link-flag" data-cap-link-flag>
                            <Show when={linkMarks()!.into.get(t.id)}>
                              {(v) => <span style={{ color: "var(--plc-chart-2)" }}>uses it · {v()} </span>}
                            </Show>
                            <Show when={linkMarks()!.out.get(t.id)}>{(v) => <span class="text-[var(--plc-on-muted)]">used · {v()}</span>}</Show>
                          </span>
                        </Show>
                      </Show>
                    </button>
                  );
                }}
              </For>
              {/* A parent tile's children, outlined inside it; its own files are one more box. Clicks pass through to the tile. */}
              <For each={lay().inner}>
                {(b) => (
                  <div
                    class="cap-inner"
                    classList={{ "cap-inner-own": b.own }}
                    style={{ left: `${b.x}px`, top: `${b.y}px`, width: `${b.w}px`, height: `${b.h}px` }}
                    data-cap-inner={b.own ? `${b.group}:own` : b.id}
                    aria-hidden="true"
                  >
                    <Show when={b.w > 64 && b.h > 18}>
                      <span class="cap-inner-label">
                        {b.rank ? `${b.rank}. ` : ""}
                        {b.own ? "Own files" : byId().get(b.id)?.title}
                      </span>
                    </Show>
                  </div>
                )}
              </For>
              {/* The selection's link counts and the way into Links mode, just under its box. */}
              <Show when={!linksMode() && placeOfSelection() && edges()?.status === "ok" && current() && (edges() as { na: Record<string, string> }).na[current()!.id]}>
                {(reason) => (
                  <div class="cap-link-chip" style={{ left: `${Math.max(2, Math.min(placeOfSelection()!.x + 2, size().w - 260))}px`, top: `${Math.min(placeOfSelection()!.y + placeOfSelection()!.h + 3, size().h - 32)}px` }} data-cap-link-chip>
                    <span class="pr-2 text-[var(--plc-on-subtle)]">Links: n/a, {reason()}</span>
                  </div>
                )}
              </Show>
              <Show when={!linksMode() && linkMarks() && placeOfSelection()}>
                {(b) => (
                  <div class="cap-link-chip" style={{ left: `${Math.max(2, Math.min(b().x + 2, size().w - 260))}px`, top: `${Math.min(b().y + b().h + 3, size().h - 32)}px` }} data-cap-link-chip>
                    <Show
                      when={linkMarks()!.used !== null}
                      fallback={
                        <span style={{ color: "var(--plc-chart-2)" }}>
                          {linkMarks()!.users} {linkMarks()!.users === 1 ? "capability imports" : "capabilities import"} {baseName(reachFile()!)}
                        </span>
                      }
                    >
                      <span style={{ color: "var(--plc-chart-2)" }}>{linkMarks()!.users} use it</span>
                      <span class="text-[var(--plc-on-subtle)]">·</span>
                      <span>{linkMarks()!.used} it uses</span>
                    </Show>
                    <button type="button" class="cap-link-open" onClick={openLinks} data-cap-show-links>
                      {reachFile() ? "Capability links →" : "Show links →"}
                    </button>
                  </div>
                )}
              </Show>
              {/* A selected leaf is a group of file tiles: ring the whole group, above its tiles. */}
              <Show when={lay().groups.find((g) => g.id === selected() && !byId().get(g.id)?.children.length)}>
                {(g) => <div class="cap-ring" style={{ left: `${g().x}px`, top: `${g().y}px`, width: `${g().w}px`, height: `${g().h}px` }} data-cap-ring={g().id} />}
              </Show>
            </>
          )}
        </Show>
      </div>

      <Show when={railOpen()}>
        {/* With something selected, × clears it (back to the overview); on a narrow view it also closes the panel. */}
        <RailPanel
          over={narrow()}
          close={narrow() || selected() ? { label: selected() ? "Clear the selection" : "Close the panel", onClick: () => (selected() ? select(null) : setRailShown(false)) } : undefined}
          data-cap-rail=""
        >
          <Show when={props.map?.config_errors?.length}>
            <details class="cap-errors" open data-cap-config-errors>
              <summary>
                srcly.toml: {props.map!.config_errors!.length} {props.map!.config_errors!.length === 1 ? "problem" : "problems"}
              </summary>
              <For each={props.map!.config_errors}>{(e) => <p>{e}</p>}</For>
            </details>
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
              <Show when={current()} fallback={gaps() ? <GapsPanel groups={gapGroups()} selected={quadrant()} onQuadrant={setQuadrant} byId={byId()} loose={looseFolders()} days={win()} onSelect={select} onHover={hoverIn} onHoverOut={hoverOut} /> : guide() ? <GuidePanel guide={guide()!} byId={byId()} at={sectionAt()} onAt={setSectionAt} onSelect={select} onOpenAt={props.onOpenAt} onClose={() => setGuide(null)} /> : <Overview
                    map={props.map}
                    byId={byId()}
                    lens={lens()}
                    changes={changes()}
                    changed={changedFiles()}
                    markedUnder={markedUnder}
                    markWord={markWord}
                    hue={lensHue()}
                    ranked={rankedScores()}
                    onSelect={select} onHover={hoverIn} onHoverOut={hoverOut} />}>
                {(n) => <Detail node={n()} root={props.map?.root ?? ""} onMapChanged={props.onMapChanged} byId={byId()} links={linksOf(n().id)} unbacked={unbackedOf(n().id)} lead={fileLead() ?? leadOf(n().id)} fileReach={lens() === "blast" ? fileCounts() : undefined} onPickFile={lens() === "blast" ? pickFile : undefined} ranked={lens() === "together" ? rankedScores() : null} onRankSelect={select} onShowLinks={linksMode() ? undefined : openLinks} current={fileSel()} change={lensChange(n().id)} diff={lens() === "changed" ? changedFiles()?.files : undefined} onSelect={select} onOpenAt={props.onOpenAt} />}
              </Show>
            }
          >
            <Unclaimed
              map={props.map}
              folder={folderOfUnclaimed(selected() ?? "")}
              diff={lens() === "changed" ? changedFiles()?.files : undefined}
              onSelect={select}
              onOpenAt={props.onOpenAt}
            />
          </Show>
        </RailPanel>
      </Show>

      <Show when={linksMode() && current() && links() && linksOf(current()!.id).state === "ok" && size().w > 10}>
        <div class="absolute inset-y-0 left-0" style={{ width: `${size().w}px` }}>
          <Neighborhood
            map={props.map!}
            byId={byId()}
            sel={current()!.id}
            usedBy={links()!.usedBy.get(current()!.id) ?? []}
            uses={links()!.uses.get(current()!.id) ?? []}
            w={size().w}
            h={size().h}
            onSelect={select}
            onExit={() => setLinksMode(false)}
            onHover={hoverIn}
            onHoverOut={hoverOut}
          />
        </div>
      </Show>
      <Show when={gaps() && props.map?.status === "checked" && size().w > 10}>
        {/* Above the map's selected tile and rings, which stay in place underneath. */}
        <div class="absolute inset-y-0 left-0 z-[6] flex bg-[var(--plc-surface)]" style={{ width: `${size().w}px` }} data-cap-gaps>
          <ScatterPlot
            preset={TEST_GAPS}
            points={gapPoints() as never}
            counts={{ high_both: gapGroups().high_both.length, high_x: gapGroups().high_x.length, high_y: gapGroups().high_y.length, low_both: gapGroups().low_both.length }}
            cut={cut()}
            onCutChange={setCut}
            selected={quadrant()}
            onSelect={setQuadrant}
            picked={selected()}
            onPick={(p) => select(p.node.path)}
            onAct={(p) => {
              setGaps(false);
              goTo(p.node.path);
            }}
            unavailable={gapsNote().unavailable}
            loading={gapsNote().loading}
            rootPath=""
            stacks
            hollow={(p) => folderOfUnclaimed(p.node.path) !== null}
            detail={(p) => {
              const folder = folderOfUnclaimed(p.node.path);
              if (folder === null) return byId().get(byId().get(p.node.path)?.parent ?? "")?.title ?? "Area";
              const g = looseFolders().get(folder);
              return `${fmt(g?.loc ?? 0)} LOC that no capability claims`;
            }}
          />
        </div>
      </Show>
      <Show when={hover()?.file && byId().get(hover()!.id)}>
        <FileCard node={byId().get(hover()!.id)!} file={hover()!.file!} el={hover()!.el} />
      </Show>
      <Show when={hover() && !hover()!.file && byId().get(hover()!.id)}>
        <CapCard node={byId().get(hover()!.id)!} el={hover()!.el} crumb={crumb(hover()!.id)} change={lensChange(hover()!.id)} lead={leadOf(hover()!.id)} />
      </Show>
    </div>
  );
}

/**
 * The selected file's declarations, each with who claims it, and an action that assigns the checked
 * ones to a capability: it writes them into that capability's `only:` list in its area file.
 */
function Declarations(props: { root: string; file: string; node: CapNode; byId: Map<string, CapNode>; onSelect: (id: string | null) => void; onChanged?: () => void }) {
  // A signal, not a resource: reading a resource would suspend the boundary around the whole view.
  const [version, setVersion] = createSignal(0);
  const [decls, setDecls] = createSignal<{ ok: true; d: FileDecls } | { ok: false; reason: string } | undefined>();
  createEffect(
    on([() => props.root, () => props.file, version], ([root, file], prev) => {
      let live = true;
      // Another file starts blank; a re-read after an assign keeps the list until the new one arrives.
      if (!prev || prev[1] !== file) setDecls(undefined);
      fetchDecls(root, file).then(
        (d) => live && setDecls({ ok: true, d }),
        (e: Error) => live && setDecls({ ok: false, reason: e.message }),
      );
      onCleanup(() => (live = false));
    }),
  );
  const count = () => {
    const r = decls();
    return r?.ok ? r.d.declarations.length : undefined;
  };
  const [picked, setPicked] = createSignal<string[]>([]);
  const [target, setTarget] = createSignal(props.node.id);
  const [note, setNote] = createSignal<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = createSignal(false);
  // Reset when another file or capability is shown, not when a re-read map hands in the same one again.
  const shown = createMemo(() => `${props.file}\n${props.node.id}`);
  createEffect(
    on(shown, () => {
      setPicked([]);
      setTarget(props.node.id);
      setNote(null);
    }, { defer: true }),
  );
  const title = (id: string) => props.byId.get(id)?.title ?? id;
  const choices = () => [...props.byId.values()].sort((a, b) => a.title.localeCompare(b.title));
  const toggle = (name: string) => setPicked((p) => (p.includes(name) ? p.filter((x) => x !== name) : [...p, name]));
  const assign = async () => {
    setBusy(true);
    try {
      await claimNames(props.root, target(), props.file, picked());
      setNote({ ok: true, text: `Added ${picked().length === 1 ? picked()[0] : `${picked().length} declarations`} to ${title(target())}'s only: list.` });
      setPicked([]);
      setVersion((v) => v + 1);
      props.onChanged?.();
    } catch (e) {
      setNote({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <RailSection title={`Declarations in ${props.file.slice(props.file.lastIndexOf("/") + 1)}`} count={count()} data-cap-decls={props.file}>
      <Show when={decls()} fallback={<p class="text-[12px] text-[var(--plc-on-subtle)]">Reading the file…</p>}>
        {(r) => (
          <Show when={r().ok ? (r() as { d: FileDecls }).d : null} fallback={<p class="text-[12px] text-[var(--plc-on-subtle)]">{(r() as { reason: string }).reason}</p>}>
            {(d) => (
              <div class="flex flex-col gap-2">
                <Show when={d().whole_file.length}>
                  <p class="text-[12px] text-[var(--plc-on-muted)]">Claimed whole by {d().whole_file.map(title).join(", ")}.</p>
                </Show>
                <ul class="cap-decls">
                  <For each={d().declarations}>
                    {(x) => (
                      <li>
                        <label class="cap-decl" data-cap-decl-row={x.name}>
                          <input type="checkbox" checked={picked().includes(x.name)} onChange={() => toggle(x.name)} />
                          <span class="min-w-0 truncate font-mono text-[12px]" title={`${x.detail}, lines ${x.line}–${x.end_line}`}>
                            {x.name}
                          </span>
                          <span class="rail-loc shrink-0">{x.end_line - x.line + 1}</span>
                        </label>
                        <Show when={x.claimed_by.length}>
                          <span class="cap-decl-owners">
                            <For each={x.claimed_by}>
                              {(id) => (
                                <button type="button" class="cap-decl-owner" onClick={() => props.onSelect(id)}>
                                  {title(id)}
                                </button>
                              )}
                            </For>
                          </span>
                        </Show>
                      </li>
                    )}
                  </For>
                </ul>
                <div class="flex items-center gap-2">
                  <select class="cap-since min-w-0 flex-1" aria-label="Assign to capability" onChange={(e) => setTarget(e.currentTarget.value)} data-cap-assign-to>
                    <For each={choices()}>
                      {(c) => (
                        <option value={c.id} selected={target() === c.id}>
                          {c.title}
                        </option>
                      )}
                    </For>
                  </select>
                  <button type="button" class="cap-assign" disabled={!picked().length || busy()} onClick={assign} data-cap-assign>
                    {busy() ? "Writing…" : picked().length > 1 ? `Assign ${picked().length}` : "Assign"}
                  </button>
                </div>
                <Show when={note()}>
                  {(n) => (
                    <p class="text-[12px]" style={{ color: n().ok ? "var(--plc-on-muted)" : "var(--plc-error)" }} role="status" data-cap-assign-note>
                      {n().text}
                    </p>
                  )}
                </Show>
              </div>
            )}
          </Show>
        )}
      </Show>
    </RailSection>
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
function Signals(props: { node: CapNode; compact?: boolean; titleOf?: (id: string) => string }) {
  const n = () => props.node;
  const level = () => testLevel(n());
  const t = () => n().tests;
  return (
    <dl class="rail-signals">
      <dt>Code</dt>
      <dd class="tabular-nums">
        {fmt(n().loc.total)} LOC
        <Show when={measure() !== "loc"}>
          {" "}
          · {fmt(sized(n(), measure(), "total"))} {unit()}
        </Show>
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
            <span style={{ color: isWeak(level()) || level() === "untested" ? LEVEL_STYLE[level()].mark : undefined }} data-cap-tests-line={level()}>
              {testsLine(n(), props.titleOf)}
            </span>
          </span>
          {/* Own lines first; lines a parent's end-to-end test lends are apart, and not in the per-100 ratio. */}
          <Show when={!props.compact && t().unit_lines + t().e2e_lines + (t().inherited_lines ?? 0) > 0}>
            <span class="block text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]" data-cap-test-split>
              Own: {fmt(t().unit_lines)} unit · {fmt(t().e2e_lines)} end-to-end lines
              <Show when={t().inherited_lines}> · inherited: {fmt(t().inherited_lines!)} end-to-end lines</Show>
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

/** How the base reads in a sentence: "since origin/main", "in the last 7 days". */
function sinceText(c: Extract<ChangedFiles, { status: "ok" }>): string {
  if (c.base.ref === "week") return "in the last 7 days";
  if (c.base.ref === "commit") return "in the last commit";
  if (/^d\d+$/.test(c.base.ref)) return `in the ${c.base.label}`;
  return `since ${c.base.ref === "pr" ? c.base.label : c.base.sha.slice(0, 7)}`;
}

/** The Changes lens in a card or the rail: how much of the capability's code changed, or that none did. */
function ChangeLine(props: { node: CapNode; change: Change | null; since: string }) {
  return (
    <p class="cap-change-line" data-cap-change-line>
      <Show
        when={props.change}
        fallback={<span class="text-[var(--plc-on-subtle)]">{props.node.loc.direct > 0 ? `No change to its code ${props.since}` : "No code of its own"}</span>}
      >
        {(c) => (
          <>
            <b style={{ color: "var(--plc-chart-6)" }}>{pct(c().share)}</b> of its code changed {props.since}
            <span class="text-[var(--plc-on-subtle)]">
              {" "}
              · {c().files.length} {c().files.length === 1 ? "file" : "files"}, {fmt(c().lines)} lines
            </span>
          </>
        )}
      </Show>
    </p>
  );
}

/** A scored lens's lead in the card and the inspector: why this capability has its color, then its evidence rows. */
type Lead = { hue: string; strong?: string; text: string; rows: { label: string; value: string; open?: () => void; title?: string }[]; more?: number; note?: string; clear?: { label: string; run: () => void } };

function LensLead(props: { lead: Lead }) {
  return (
    <div class="cap-card-lens" style={{ background: `color-mix(in oklab, var(${props.lead.hue}) 7%, var(--plc-surface))` }} data-cap-lead>
      <p class="cap-change-line">
        <Show when={props.lead.strong}>
          <b style={{ color: `var(${props.lead.hue})` }}>{props.lead.strong}</b>{" "}
        </Show>
        {props.lead.text}
      </p>
      <Show when={props.lead.rows.length}>
        <ul class="cap-card-files">
          <For each={props.lead.rows}>
            {(r) => (
              <li title={r.title}>
                <Show when={r.open} fallback={<span class="min-w-0 truncate">{r.label}</span>}>
                  <button type="button" class="cap-lead-open min-w-0 truncate text-left" onClick={() => r.open!()} data-cap-lead-open>
                    {r.label}
                  </button>
                </Show>
                <span class="shrink-0 tabular-nums text-[11.5px] text-[var(--plc-on-subtle)]">{r.value}</span>
              </li>
            )}
          </For>
          <Show when={props.lead.more}>
            <li class="text-[var(--plc-on-subtle)]">+{props.lead.more} more</li>
          </Show>
        </ul>
      </Show>
      <Show when={props.lead.note}>
        <p class="mt-1 text-[11px] leading-snug text-[var(--plc-on-subtle)]">{props.lead.note}</p>
      </Show>
      <Show when={props.lead.clear}>
        {(c) => (
          <button type="button" class="cap-link mt-1 text-[12px]" onClick={() => c().run()} data-cap-lead-clear>
            {c().label}
          </button>
        )}
      </Show>
    </div>
  );
}

/** A scored lens's ranking in the rail at rest. */
type Ranked = {
  title: string;
  summary: string;
  note?: string;
  hue: string;
  rows: { n: CapNode; value: string; strength: number }[];
  /** Unclaimed files in the same ranking, under the capabilities: no capability to select, so a row opens the file. */
  files?: { path: string; value: string; strength: number; title: string }[];
};

function RankedValue(props: { hue: string; value: string; strength: number }) {
  return (
    <span class="flex shrink-0 flex-col items-end gap-1">
      <span class="text-[11.5px] tabular-nums" style={{ color: `var(${props.hue})` }}>
        {props.value}
      </span>
      <span class="cap-bar" style={{ width: "44px" }} aria-hidden="true">
        <span style={{ width: `${Math.max(4, props.strength * 100)}%`, background: `var(${props.hue})` }} />
      </span>
    </span>
  );
}

function RankedSection(props: { ranked: Ranked; byId: Map<string, CapNode>; onSelect: (id: string) => void; onHover: (id: string, el: HTMLElement) => void; onHoverOut: () => void; onOpenAt?: (at: string) => void }) {
  return (
    <RailSection title={props.ranked.title} data-cap-ranked="">
      <p class="mb-2 text-[12px] leading-snug text-[var(--plc-on-muted)]">
        {props.ranked.summary}
        <Show when={props.ranked.note}> <span class="text-[var(--plc-on-subtle)]">{props.ranked.note}</span></Show>
      </p>
      <ul class="flex flex-col">
        <For each={props.ranked.rows}>
          {(r) => (
            <li>
              <button type="button" class="rail-row" onClick={() => props.onSelect(r.n.id)} onPointerEnter={(e) => props.onHover(r.n.id, e.currentTarget)} onPointerLeave={props.onHoverOut}>
                <span class="min-w-0">
                  <span class="block truncate">{r.n.title}</span>
                  <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">{props.byId.get(r.n.parent ?? "")?.title ?? "Area"}</span>
                </span>
                <RankedValue hue={props.ranked.hue} value={r.value} strength={r.strength} />
              </button>
            </li>
          )}
        </For>
        <For each={props.ranked.files}>
          {(f) => (
            <li>
              <button type="button" class="rail-row" title={`${f.path}\n${f.title}`} onClick={() => props.onOpenAt?.(f.path)} data-cap-ranked-file={f.path}>
                <span class="min-w-0">
                  <span class="block truncate">
                    <span class="text-[var(--plc-on-subtle)]">unclaimed: </span>
                    {f.path.slice(f.path.lastIndexOf("/") + 1)}
                  </span>
                  <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">{f.path.slice(0, f.path.lastIndexOf("/") + 1)}</span>
                </span>
                <RankedValue hue={props.ranked.hue} value={f.value} strength={f.strength} />
              </button>
            </li>
          )}
        </For>
      </ul>
    </RailSection>
  );
}

/**
 * A guide in the rail: its question, intro and sections in the authored order. Each section names the
 * capabilities and code it walks through; pointing at one lights only its capabilities on the map.
 */
function GuidePanel(props: {
  guide: CapGuide;
  byId: Map<string, CapNode>;
  at: number | null;
  onAt: (i: number | null) => void;
  onSelect: (id: string) => void;
  onOpenAt: (at: string, line?: number) => void;
  onClose: () => void;
}) {
  return (
    <div class="flex flex-col gap-3" data-guide-panel={props.guide.id}>
      <div class="flex items-start justify-between gap-3">
        <div class="min-w-0">
          <div class="rail-h">Guide</div>
          <h2 class="cap-guide-title">{props.guide.title}</h2>
        </div>
        <button type="button" class="cap-link shrink-0 text-[12px]" onClick={props.onClose} data-guide-close>
          Whole map
        </button>
      </div>
      <Show when={props.guide.intro}>
        <p class="cap-guide-intro">{props.guide.intro}</p>
      </Show>
      <ol class="cap-guide-sections">
        <For each={props.guide.sections}>
          {(sec, i) => (
            <li class="cap-guide-section" classList={{ "cap-guide-section-at": props.at === i() }} onPointerEnter={() => props.onAt(i())} onPointerLeave={() => props.onAt(null)} data-guide-section={i()}>
              <div class="cap-guide-step">{i() + 1}</div>
              <div class="min-w-0">
                <h3 class="cap-guide-section-title">{sec.title}</h3>
                <p class="cap-guide-text">{sec.text}</p>
                <div class="cap-guide-refs">
                  <For each={sec.capabilities}>
                    {(c) => (
                      <button type="button" class="cap-guide-chip" classList={{ "rail-file-bad": !c.resolves }} disabled={!c.resolves} onClick={() => props.onSelect(c.id)} data-guide-cap={c.id}>
                        {props.byId.get(c.id)?.title ?? c.id}
                      </button>
                    )}
                  </For>
                  <For each={sec.code}>
                    {(r) => (
                      <button
                        type="button"
                        class="cap-guide-code"
                        classList={{ "rail-file-bad": !r.resolves }}
                        disabled={!r.resolves}
                        onClick={() => props.onOpenAt(r.path, r.only?.[0]?.resolved?.line)}
                        title={r.path}
                        data-guide-code={r.path}
                      >
                        {r.only?.length ? r.only.map((a) => a.name).join(", ") : r.path.slice(r.path.lastIndexOf("/") + 1)}
                        <Show when={r.only?.length}>
                          <span class="cap-guide-code-file"> · {r.path.slice(r.path.lastIndexOf("/") + 1)}</span>
                        </Show>
                      </button>
                    )}
                  </For>
                </div>
              </div>
            </li>
          )}
        </For>
      </ol>
      <p class="cap-desc-share">Defined in {props.guide.file}</p>
    </div>
  );
}

/** Test gaps in the rail: the four quadrants as on the plot, then the picked quadrant's capabilities. */
function GapsPanel(props: {
  groups: Record<QuadrantId, { id: string; x: number; y: number }[]>;
  selected: QuadrantId;
  onQuadrant: (id: QuadrantId) => void;
  byId: Map<string, CapNode>;
  /** Unclaimed code by folder: each folder is a point. */
  loose: Map<string, { loc: number; files: unknown[] }>;
  days: number;
  onSelect: (id: string) => void;
  onHover: (id: string, el: HTMLElement) => void;
  onHoverOut: () => void;
}) {
  const info = (id: QuadrantId) => TEST_GAPS.quadrants.find((q) => q.id === id)!;
  const n1 = (v: number) => (v >= 10 ? Math.round(v).toLocaleString("en-US") : v.toFixed(1));
  const [all, setAll] = createSignal(false);
  createEffect(on(() => props.selected, () => setAll(false), { defer: true }));
  /** A row's name and where it sits: a capability and its area, or an unclaimed folder and its size. */
  const named = (id: string) => {
    const folder = folderOfUnclaimed(id);
    if (folder === null) return { name: props.byId.get(id)?.title ?? id, sub: props.byId.get(props.byId.get(id)?.parent ?? "")?.title ?? "Area" };
    const g = props.loose.get(folder);
    return { name: `${folder}/`, sub: `Unclaimed · ${fmt(g?.loc ?? 0)} LOC in ${g?.files.length ?? 0} ${filesWord(g?.files.length ?? 0)}` };
  };
  /** The folders the plot draws: none while history is loading or unavailable, and none for a folder with no code lines. */
  const rings = () => Object.values(props.groups).flat().filter((p) => folderOfUnclaimed(p.id) !== null).length;
  const bare = () => [...props.loose.values()].filter((g) => g.loc <= 0).length;
  const looseTotal = () => [...props.loose.values()].reduce((s, g) => ({ files: s.files + g.files.length, loc: s.loc + g.loc }), { files: 0, loc: 0 });
  return (
    <div class="flex flex-col gap-3" data-cap-gaps-panel>
      <div>
        <h2 class="rail-title">Test gaps</h2>
        <p class="rail-prose">
          {TEST_GAPS.description} Churn is lines changed in the last {props.days} days per 100 LOC; test lines are linked lines per 100 LOC. Drag a dashed line to move a cut-off.
        </p>
        <Show when={props.loose.size}>
          <p class="rail-prose" data-cap-gaps-loose>
            {rings() ? "Rings are unclaimed code" : "Unclaimed code, not plotted now"}: {fmt(looseTotal().loc)} LOC in {fmt(looseTotal().files)} {filesWord(looseTotal().files)}
            {rings() ? `, one per folder (${rings()}), at 0 test lines because no capability links a test to it.` : ". No capability links a test to it."}
            {rings() && bare() ? ` ${bare()} ${bare() === 1 ? "folder has" : "folders have"} no code lines, so ${bare() === 1 ? "it is" : "they are"} not plotted.` : ""}
          </p>
        </Show>
      </div>
      <div class="grid grid-cols-2 gap-1">
        <For each={QUADRANT_GRID}>
          {(id) => (
            <button type="button" class="cap-weak justify-between" aria-pressed={props.selected === id} onClick={() => props.onQuadrant(id)} data-cap-quadrant={id}>
              <span style={{ color: QUADRANT_COLORS[id] }}>{info(id).name}</span>
              <span class="tabular-nums">{props.groups[id].length}</span>
            </button>
          )}
        </For>
      </div>
      <RailSection title={info(props.selected).name} count={props.groups[props.selected].length}>
        <p class="mb-2 text-[12px] leading-snug text-[var(--plc-on-muted)]">{info(props.selected).description}</p>
        <ul class="flex flex-col" data-cap-gaps-list>
          <For each={props.groups[props.selected].slice(0, all() ? undefined : 25)}>
            {(p) => (
              <li>
                <button type="button" class="rail-row" onClick={() => props.onSelect(p.id)} onPointerEnter={(e) => props.onHover(p.id, e.currentTarget)} onPointerLeave={props.onHoverOut} data-cap-gaps-row={p.id}>
                  <span class="min-w-0">
                    <span class="block truncate">{named(p.id).name}</span>
                    <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">{named(p.id).sub}</span>
                  </span>
                  <span class="shrink-0 text-right text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]">
                    churn {n1(p.x)} · tests {n1(p.y)}
                  </span>
                </button>
              </li>
            )}
          </For>
        </ul>
        <Show when={!all() && props.groups[props.selected].length > 25}>
          <button type="button" class="cap-link mt-1 text-[12px]" onClick={() => setAll(true)}>
            Show all {props.groups[props.selected].length}
          </button>
        </Show>
      </RailSection>
    </div>
  );
}

/** A file tile: the file, what it says it does, and the capability it serves. */
function FileCard(props: { node: CapNode; file: string; el: HTMLElement }) {
  const ref = () => props.node.refs.find((r) => r.path === props.file && r.role !== "tests");
  return (
    <HoverCard anchor={props.el} crumb={props.node.title} title={props.file.slice(props.file.lastIndexOf("/") + 1)} foot="Click to select · double-click to open" width={340} data-cap-file-card={props.file}>
      <div class="cap-card-path">{props.file}</div>
      <Show when={ref()?.description}>
        {(d) => <p class="cap-card-promise">{d()}</p>}
      </Show>
      <Show when={!ref()?.description && ref()?.summary}>
        {(s) => (
          <p class="cap-card-promise" data-cap-file-card-summary>
            <span class="rail-file-gen" classList={{ "rail-file-gen-stale": s().stale }}>
              {s().stale ? "generated · may be stale" : "generated"}
            </span>{" "}
            {s().text}
          </p>
        )}
      </Show>
      <Show when={ref()?.loc !== undefined}>
        <div class="rail-loc">{fmt(ref()!.loc!)} LOC</div>
      </Show>
    </HoverCard>
  );
}

function CapCard(props: { node: CapNode; el: HTMLElement; crumb: CapNode[]; change: { change: Change | null; since: string } | null; lead: Lead | null }) {
  return (
    <HoverCard
      anchor={props.el}
      crumb={props.crumb.slice(0, -1).map((c) => c.title).join(" › ") || "Product area"}
      title={props.node.title}
      foot={CLICK_HINT}
      data-cap-card={props.node.id}
    >
        {/* The active lens leads: the card first says why this tile has its color. */}
        <Show when={props.change}>
          {(c) => (
            <div class="cap-card-lens">
              <ChangeLine node={props.node} change={c().change} since={c().since} />
              <Show when={c().change?.files.length}>
                <ul class="cap-card-files">
                  <For each={c().change!.files.slice(0, 4)}>
                    {(f) => (
                      <li>
                        <span class="min-w-0 truncate">{f.path.slice(f.path.lastIndexOf("/") + 1)}</span>
                        <span class="rail-file-badge">
                          +{f.added} −{f.deleted}
                        </span>
                      </li>
                    )}
                  </For>
                  <Show when={c().change!.files.length > 4}>
                    <li class="text-[var(--plc-on-subtle)]">+{c().change!.files.length - 4} more</li>
                  </Show>
                </ul>
              </Show>
            </div>
          )}
        </Show>
        <Show when={props.lead}>{(l) => <LensLead lead={l()} />}</Show>
        <p class="cap-card-promise">{props.node.promise}</p>
        <Show when={props.node.how}>{(how) => <p class="cap-how">{how()}</p>}</Show>
        <Signals node={props.node} compact titleOf={(id) => props.crumb.find((c) => c.id === id)?.title ?? id} />
    </HoverCard>
  );
}

const SCHEMA_URL = "https://github.com/byronwall/srcly/blob/main/docs/capabilities.md";
const RECIPE_URL = "https://github.com/byronwall/srcly/blob/main/skills/srcly-capabilities/SKILL.md";

/** A repo with no area files: how big the mapping job is, and where to start. */
function NoMap(props: { map: CapMap }) {
  const link = "font-semibold text-[var(--plc-accent)] transition-colors duration-150 hover:text-[var(--plc-accent-hover)]";
  return (
    <div class="max-w-prose p-6" data-cap-nomap>
      <h2 class="rail-title">No capability map yet</h2>
      <p class="rail-prose">
        A capability map names what this product does and points each promise at its code and tests. It lives in{" "}
        <code>docs/capabilities/*.yaml</code>.
      </p>
      <Show when={props.map.loc}>
        {(loc) => (
          <p class="rail-prose" data-cap-nomap-loc>
            Code to map: <span class="font-semibold tabular-nums">{loc().eligible.toLocaleString()} LOC</span> in{" "}
            <span class="tabular-nums">
              {loc().eligible_files.toLocaleString()} {loc().eligible_files === 1 ? "file" : "files"}
            </span>
            .
          </p>
        )}
      </Show>
      <ul class="rail-prose list-disc pl-5">
        <li>
          <a class={link} href={SCHEMA_URL} target="_blank" rel="noreferrer">
            Schema and rules
          </a>{" "}
          for area files.
        </li>
        <li>
          <a class={link} href={RECIPE_URL} target="_blank" rel="noreferrer">
            Drafting recipe
          </a>{" "}
          for an agent to write the first map from Srcly's facts.
        </li>
        <li>
          Check a draft with <code>uvx srcly capabilities check .</code>
        </li>
      </ul>
    </div>
  );
}

function Overview(props: {
  map: CapMap | undefined;
  byId: Map<string, CapNode>;
  lens: Lens;
  changes: Map<string, Change>;
  changed: Extract<ChangedFiles, { status: "ok" }> | undefined;
  markedUnder: (id: string) => number;
  markWord: (n: number) => string;
  hue: string;
  ranked: Ranked | null;
  onSelect: (id: string) => void;
  onHover: (id: string, el: HTMLElement) => void;
  onHoverOut: () => void;
}) {
  const areas = () => (props.map?.roots ?? []).map((id) => props.byId.get(id)!).sort((a, b) => sized(b, measure(), "total") - sized(a, measure(), "total"));
  /** The claimed share by the measure in use: a map can claim most of the lines and less of the complexity. */
  const share = () => {
    const t = props.map?.measures?.[measure()];
    return measure() === "loc" || !t ? null : t.eligible ? Math.round((1000 * t.claimed) / t.eligible) / 10 : null;
  };
  const loc = () => props.map?.loc;
  /** The weakest capabilities, with unclaimed code ranked among the ones with no test by its size (null stands for it). */
  const weak = (): (CapNode | null)[] => {
    if (!props.map) return [];
    const rows: (CapNode | null)[] = weakest(props.map).slice(0, 7);
    const l = loc();
    if (!l?.unclaimed_files) return rows;
    const at = rows.findIndex((n) => testLevel(n!) !== "none" || n!.loc.direct <= l.unclaimed);
    rows.splice(at < 0 ? rows.length : at, 0, null);
    return rows;
  };
  return (
    <Show when={props.map?.status === "checked"}>
      <div class="flex flex-col gap-4" data-cap-overview>
        <Show when={loc()}>
          {(l) => (
            <p class="rail-lede">
              <b>{props.map!.nodes.length} capabilities</b> in {areas().length} areas claim <b>{l().claimed_pct}%</b> of the code
              {share() !== null ? <> and <b>{share()}%</b> of its {MEASURES.find((m) => m.id === measure())!.label.toLowerCase()}</> : ""}.{" "}
              <span class="text-[var(--plc-on-muted)]">
                {fmt(measure() === "loc" ? l().unclaimed : (props.map!.measures?.[measure()]?.unclaimed ?? 0))} {unit()} is unclaimed.
              </span>
            </p>
          )}
        </Show>
        <Show when={props.lens === "changed" && props.changed}>
          {(c) => <ChangedSection map={props.map!} byId={props.byId} changes={props.changes} changed={c()} onSelect={props.onSelect} onHover={props.onHover} onHoverOut={props.onHoverOut} />}
        </Show>
        <Show when={props.ranked}>
          {(r) => <RankedSection ranked={r()} byId={props.byId} onSelect={props.onSelect} onHover={props.onHover} onHoverOut={props.onHoverOut} />}
        </Show>
        <Show when={props.lens === "weak" && weak().length}>
          <RailSection title="Weakest tests">
            <ul class="flex flex-col" data-cap-weakest>
              <For each={weak()}>
                {(n) => !n ? (
                  <li>
                    <button type="button" class="rail-row" onClick={() => props.onSelect(UNCLAIMED)} data-cap-weakest-unclaimed>
                      <span class="min-w-0">
                        <span class="block truncate">Unclaimed code</span>
                        <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">
                          {fmt(loc()!.unclaimed)} LOC in {fmt(loc()!.unclaimed_files)} {filesWord(loc()!.unclaimed_files)}
                        </span>
                      </span>
                      <span class="shrink-0 text-[11.5px]" style={{ color: LEVEL_STYLE.none.mark }}>
                        no linked tests
                      </span>
                    </button>
                  </li>
                ) : (
                  <li>
                    <button
                      type="button"
                      class="rail-row"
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
          </RailSection>
        </Show>
        <MapHealth map={props.map!} byId={props.byId} onSelect={props.onSelect} onHover={props.onHover} onHoverOut={props.onHoverOut} />
        <RailSection title="Areas">
          <ul class="flex flex-col">
            <For each={areas()}>
              {(a) => (
                <li>
                  <button type="button" class="rail-row cap-row-area" onClick={() => props.onSelect(a.id)}>
                    <span class="min-w-0">
                      <span class="flex items-baseline gap-2">
                        <span class="font-medium">{a.title}</span>
                        <Show when={props.markedUnder(a.id) > 0}>
                          <span class="text-[11px] tabular-nums" style={{ color: props.hue }}>
                            {props.markedUnder(a.id)} {props.markWord(props.markedUnder(a.id))}
                          </span>
                        </Show>
                      </span>
                      <span class="block text-[12px] leading-snug text-[var(--plc-on-muted)]">{a.promise}</span>
                    </span>
                    <span class="rail-loc shrink-0">{fmt(sized(a, measure(), "total"))}</span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </RailSection>
      </div>
    </Show>
  );
}

/**
 * Map health: where the map itself is unclear. Not lenses: they answer questions about the map
 * while you edit it, so they sit in the rail and leave the switch to questions about the code.
 */
function MapHealth(props: { map: CapMap; byId: Map<string, CapNode>; onSelect: (id: string) => void; onHover: (id: string, el: HTMLElement) => void; onHoverOut: () => void }) {
  const health = createMemo(() => mapHealth(props.map));
  const [allDoors, setAllDoors] = createSignal(false);
  const [allShared, setAllShared] = createSignal(false);
  const row = (n: CapNode, value: string, sub?: string) => (
    <li>
      <button type="button" class="rail-row" onClick={() => props.onSelect(n.id)} onPointerEnter={(e) => props.onHover(n.id, e.currentTarget)} onPointerLeave={props.onHoverOut}>
        <span class="min-w-0">
          <span class="block truncate">{n.title}</span>
          <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">{sub ?? props.byId.get(n.parent ?? "")?.title ?? "Area"}</span>
        </span>
        <span class="shrink-0 text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]">{value}</span>
      </button>
    </li>
  );
  const more = (count: number, all: boolean, set: (v: boolean) => void) => (
    <Show when={count > 5}>
      <button type="button" class="cap-link mt-1 text-[12px]" onClick={() => set(!all)}>
        {all ? "Show fewer" : `Show all ${count}`}
      </button>
    </Show>
  );
  return (
    <Show when={health().noFrontDoor.length || health().shared.length}>
      <RailSection title="Map health" data-cap-health="">
        <Show when={health().noFrontDoor.length}>
          <p class="mb-1 text-[12px] leading-snug text-[var(--plc-on-muted)]" data-cap-no-entry>
            <b class="font-medium text-[var(--plc-on-surface)]">{health().noFrontDoor.length} with no front door:</b> they claim code but no <code class="font-mono text-[11.5px]">entry</code> resolves, so there is nowhere to start reading. Largest first.
          </p>
          <ul class="flex flex-col">
            <For each={allDoors() ? health().noFrontDoor : health().noFrontDoor.slice(0, 5)}>{(n) => row(n, `${fmt(n.loc.direct)} LOC`)}</For>
          </ul>
          {more(health().noFrontDoor.length, allDoors(), setAllDoors)}
        </Show>
        <Show when={health().shared.length}>
          <p class="mb-1 mt-3 text-[12px] leading-snug text-[var(--plc-on-muted)]" data-cap-shared>
            <b class="font-medium text-[var(--plc-on-surface)]">{health().shared.length} share code</b> with another capability: the boundary between them is unclear. Highest share first.
          </p>
          <ul class="flex flex-col">
            <For each={allShared() ? health().shared : health().shared.slice(0, 5)}>
              {(x) => row(x.n, `${pct(x.share)} · ${x.files.length} ${x.files.length === 1 ? "file" : "files"}`, `with ${[...new Set(x.files.flatMap((f) => f.others))].map((id) => props.byId.get(id)?.title ?? id).join(", ")}`)}
            </For>
          </ul>
          {more(health().shared.length, allShared(), setAllShared)}
        </Show>
      </RailSection>
    </Show>
  );
}

/** The names an `only:` list narrows a file to; each opens the file at its line. */
/** Changes lens, at rest: what changed since the base, most changed first, and what the map does not cover. */
function ChangedSection(props: {
  map: CapMap;
  byId: Map<string, CapNode>;
  changes: Map<string, Change>;
  changed: Extract<ChangedFiles, { status: "ok" }>;
  onSelect: (id: string) => void;
  onHover: (id: string, el: HTMLElement) => void;
  onHoverOut: () => void;
}) {
  const ranked = () =>
    [...props.changes]
      .map(([id, c]) => ({ n: props.byId.get(id)!, c }))
      .filter((x) => x.n)
      .sort((a, b) => b.c.share - a.c.share || b.c.lines - a.c.lines);
  const claimed = createMemo(() => new Set(props.map.nodes.flatMap((n) => n.refs.map((r) => r.path))));
  const files = () => Object.keys(props.changed.files);
  const outside = () => files().filter((p) => !claimed().has(p)).length;
  const since = () => sinceText(props.changed);
  return (
    <RailSection title="Most changed" data-cap-changed>
      <p class="mb-2 text-[12px] leading-snug text-[var(--plc-on-muted)]" data-cap-changed-summary>
        <Show
          when={ranked().length}
          fallback={
            <>
              No mapped code changed {since()}.
              {files().length ? ` ${fmt(files().length)} other ${files().length === 1 ? "file" : "files"} changed.` : ""}
            </>
          }
        >
          {ranked().length} {ranked().length === 1 ? "capability" : "capabilities"} changed {since()}, in {fmt(files().length)} {files().length === 1 ? "file" : "files"}
          {outside() ? `; ${fmt(outside())} ${outside() === 1 ? "file is" : "files are"} outside the map` : ""}.
        </Show>{" "}
        <span class="cap-base-line">
          <span class="font-mono">{props.changed.base.sha.slice(0, 7)}</span> {props.changed.base.subject}
        </span>
      </p>
      <ul class="flex flex-col">
        <For each={ranked().slice(0, 10)}>
          {({ n, c }) => (
            <li>
              <button type="button" class="rail-row" onClick={() => props.onSelect(n.id)} onPointerEnter={(e) => props.onHover(n.id, e.currentTarget)} onPointerLeave={props.onHoverOut}>
                <span class="min-w-0">
                  <span class="block truncate">{n.title}</span>
                  <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">{props.byId.get(n.parent ?? "")?.title ?? "Area"}</span>
                </span>
                <span class="flex shrink-0 flex-col items-end gap-1">
                  <span class="text-[11.5px] tabular-nums" style={{ color: "var(--plc-chart-6)" }}>
                    {pct(c.share)} · {fmt(c.lines)} lines
                  </span>
                  <span class="cap-bar" style={{ width: "44px" }} aria-hidden="true">
                    <span style={{ width: `${Math.max(4, c.share * 100)}%`, background: CHANGE_STYLE[changeLevel(c.share)].mark }} />
                  </span>
                </span>
              </button>
            </li>
          )}
        </For>
      </ul>
    </RailSection>
  );
}

function Anchors(props: { r: CapRef; onOpenAt: (at: string, line?: number) => void }) {
  return (
    <span class="cap-anchors">
      <For each={props.r.only ?? []}>
        {(a) => (
          <button type="button" class="cap-anchor" classList={{ "rail-file-bad": !a.resolved }} disabled={!a.resolved} onClick={() => props.onOpenAt(props.r.path, a.resolved?.line)}>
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
    description: r.role === "tests" ? undefined : (r.description ?? r.summary?.text),
    generated: r.role === "tests" || r.description || !r.summary ? undefined : r.summary.stale ? "stale" : "current",
    below: only ? <Anchors r={r} onOpenAt={onOpenAt} /> : outline?.length ? <TestOutline rows={outline} onOpen={(line) => onOpenAt(r.path, line)} /> : undefined,
  };
}

/** A capability's edges for the inspector, or why there are none to show (never an empty list that reads as "uses nothing"). */
type Links = { state: "reading" } | { state: "none"; reason: string } | { state: "ok"; uses: CapEdge[]; usedBy: CapEdge[] };

/** Uses or Used by: the other capabilities, most imports first, each with its `uses:` label when the map has one. */
function LinkSection(props: { title: string; dir: "uses" | "usedBy"; node: CapNode; list: CapEdge[]; byId: Map<string, CapNode>; onSelect: (id: string) => void }) {
  const [all, setAll] = createSignal(false);
  const rows = () => props.list.map((e) => {
    const other = props.byId.get(props.dir === "uses" ? e.to : e.from);
    const label = props.dir === "uses" ? props.node.uses?.[e.to] : other?.uses?.[props.node.id];
    return { e, other, label };
  }).filter((r) => r.other);
  const shown = () => (all() ? rows() : rows().slice(0, 6));
  return (
    <RailSection title={props.title} count={rows().length} data-cap-links={props.dir}>
      <ul class="flex flex-col">
        <For each={shown()}>
          {(r) => (
            <li>
              <button type="button" class="rail-row" onClick={() => props.onSelect(r.other!.id)} data-cap-link={r.other!.id} title={r.e.files.map(([a, b]) => `${a} → ${b}`).join("\n")}>
                <span class="min-w-0">
                  <span class="flex items-center gap-2">
                    <i class="cap-link-dot" classList={{ "cap-link-dot-uses": props.dir === "uses" }} aria-hidden="true" />
                    <span class="truncate">{r.other!.title}</span>
                  </span>
                  <span class="block truncate pl-[14px] text-[11.5px] text-[var(--plc-on-subtle)]">{r.label ?? props.byId.get(r.other!.parent ?? "")?.title ?? "Area"}</span>
                </span>
                <span class="shrink-0 text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]">
                  {r.e.imports} {r.e.imports === 1 ? "import" : "imports"}
                </span>
              </button>
            </li>
          )}
        </For>
      </ul>
      <Show when={rows().length > 6}>
        <button type="button" class="cap-link mt-1 text-[12px]" onClick={() => setAll(!all())}>
          {all() ? "Show fewer" : `Show all ${rows().length}`}
        </button>
      </Show>
    </RailSection>
  );
}

function Detail(props: {
  node: CapNode;
  root: string;
  onMapChanged?: () => void;
  links: Links;
  /** Opens Links mode for this capability; absent while it is open. */
  onShowLinks?: () => void;
  /** Labels the check found no import behind (`unbacked-use`), by target ID. */
  unbacked: Set<string>;
  lead: Lead | null;
  /** Under Blast: each code file's importing capabilities, and the pick that counts one file. */
  fileReach?: Map<string, number | null>;
  onPickFile?: (file: string) => void;
  /** A lens that ranks around the selection (Changes with): its list, under the lead. */
  ranked?: Ranked | null;
  onRankSelect?: (id: string) => void;
  current: string | null;
  byId: Map<string, CapNode>;
  change: { change: Change | null; since: string } | null;
  diff: Record<string, [number, number]> | undefined;
  onSelect: (id: string | null) => void;
  onOpenAt: (at: string, line?: number) => void;
}) {
  const item = (r: CapRef): FileItem => {
    const d = props.diff?.[r.path];
    const k = r.role === "tests" ? undefined : props.fileReach?.get(r.path);
    return { ...refItem(r, props.onOpenAt), badge: d ? `+${d[0]} −${d[1]}` : undefined, note: k === undefined ? undefined : k === null ? "importers n/a" : `used by ${k}` };
  };
  const code = () => props.node.refs.filter((r) => r.role !== "tests").map(item);
  const tests = () => props.node.refs.filter((r) => r.role === "tests").map(item);
  /** Direct edges out of this capability, when known: labels on them show in Uses; the rest (an area's) under Labeled flows. */
  const directUses = () => (props.links.state === "ok" ? props.links.uses : []);
  const kids = () => props.node.children.map((c) => props.byId.get(c)!).sort((a, b) => sized(b, measure(), "total") - sized(a, measure(), "total"));
  return (
    <div class="flex flex-col gap-3" data-cap-detail={props.node.id}>
      <div>
        <h2 class="rail-title">
          {props.node.title}
          <Show when={props.node.state !== "built"}>
            <span class="ml-2 text-xs font-normal text-[var(--plc-on-muted)]" data-cap-state={props.node.state}>
              {props.node.state}
            </span>
          </Show>
        </h2>
        <p class="rail-prose">{props.node.promise}</p>
        <Show when={props.node.how}>
          {(how) => (
            <p class="rail-prose cap-how" data-cap-how>
              {how()}
            </p>
          )}
        </Show>
      </div>
      <Signals node={props.node} titleOf={(id) => props.byId.get(id)?.title ?? id} />
      <Show when={props.change}>{(c) => <ChangeLine node={props.node} change={c().change} since={c().since} />}</Show>
      <Show when={props.lead}>{(l) => <LensLead lead={l()} />}</Show>
      <Show when={props.ranked}>
        {(r) => <RankedSection ranked={r()} byId={props.byId} onSelect={(id) => props.onRankSelect?.(id)} onHover={() => {}} onHoverOut={() => {}} onOpenAt={props.onOpenAt} />}
      </Show>
      <Show when={props.node.loc.direct > 0}>
        <Show
          when={props.links.state === "ok" && props.links}
          fallback={
            <p class="text-[12px] text-[var(--plc-on-subtle)]" data-cap-links-note>
              {props.links.state === "reading" ? "Reading the import graph…" : props.links.state === "none" ? `Uses and Used by: n/a, ${props.links.reason}` : ""}
            </p>
          }
        >
          {(l) => (
            <Show when={l().uses.length || l().usedBy.length} fallback={<p class="text-[12px] text-[var(--plc-on-subtle)]" data-cap-links-note>No import to or from another capability.</p>}>
              <Show when={props.onShowLinks}>
                <button type="button" class="cap-link self-start text-[12px]" onClick={() => props.onShowLinks!()} data-cap-show-links-rail>
                  Show links as a picture →
                </button>
              </Show>
              {/* A picked file's importers lead the panel: the whole capability's list would count something else. */}
              <Show when={l().usedBy.length && !props.lead?.clear}>
                <LinkSection title="Used by" dir="usedBy" node={props.node} list={l().usedBy} byId={props.byId} onSelect={props.onSelect} />
              </Show>
              <Show when={l().uses.length}>
                <LinkSection title="Uses" dir="uses" node={props.node} list={l().uses} byId={props.byId} onSelect={props.onSelect} />
              </Show>
            </Show>
          )}
        </Show>
      </Show>
      <Show when={Object.keys(props.node.uses ?? {}).filter((id) => !directUses().some((e) => e.to === id)).length}>
        {/* A label on an area is backed by its capabilities' imports, not a direct edge: list it with its sentence. */}
        <RailSection title="Labeled flows" data-cap-labeled="">
          <ul class="flex flex-col">
            <For each={Object.entries(props.node.uses ?? {}).filter(([id]) => !directUses().some((e) => e.to === id))}>
              {([id, label]) => (
                <li>
                  <button type="button" class="rail-row" onClick={() => props.onSelect(id)}>
                    <span class="min-w-0">
                      <span class="block truncate">{props.byId.get(id)?.title ?? id}</span>
                      <span class="block text-[11.5px] text-[var(--plc-on-subtle)]">{label}</span>
                    </span>
                    <span class="shrink-0 text-[11.5px]" style={{ color: props.unbacked.has(id) ? "var(--plc-warning)" : "var(--plc-on-subtle)" }} data-cap-label-state={props.unbacked.has(id) ? "unbacked" : "backed"}>
                      {props.unbacked.has(id) ? "no import behind it" : "through its capabilities"}
                    </span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </RailSection>
      </Show>
      <Show when={kids().length}>
        <RailSection title="Inside">
          <ul class="flex flex-col">
            <For each={kids()}>
              {(k) => (
                <li>
                  <button type="button" class="rail-row" onClick={() => props.onSelect(k.id)}>
                    <span class="flex min-w-0 items-center gap-2">
                      <i class="rail-dot" style={{ background: isWeak(testLevel(k)) ? LEVEL_STYLE[testLevel(k)].mark : "transparent" }} aria-hidden="true" />
                      <span class="truncate">{k.title}</span>
                    </span>
                    <span class="rail-loc shrink-0">{fmt(sized(k, measure(), "total"))}</span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </RailSection>
      </Show>
      <Show when={code().length}>
        <RailSection title="Files" count={code().length}>
          <FileList files={code()} current={props.current} onOpen={props.onOpenAt} onSelect={props.onPickFile} />
          <Show when={props.node.descriptions?.files}>
            <p class="cap-desc-share" data-cap-desc-share>
              Descriptions: {props.node.descriptions!.described} of {props.node.descriptions!.files} files
              <Show when={props.node.descriptions!.summarized}>
                {" "}· {props.node.descriptions!.summarized} generated
                <Show when={props.node.descriptions!.stale}> ({props.node.descriptions!.stale} may be stale)</Show>
              </Show>
            </p>
          </Show>
        </RailSection>
      </Show>
      <Show when={props.current && props.root && props.node.refs.some((r) => r.path === props.current && r.role !== "tests" && r.loc !== undefined) ? props.current : null}>
        {(file) => <Declarations root={props.root} file={file()} node={props.node} byId={props.byId} onSelect={props.onSelect} onChanged={props.onMapChanged} />}
      </Show>
      <Show when={tests().length}>
        <RailSection title="Tests" count={tests().length}>
          <FileList files={tests()} current={props.current} onOpen={props.onOpenAt} />
        </RailSection>
      </Show>
      <Show when={props.node.tests.inherited_from?.length}>
        <RailSection title="Tests from a parent" count={props.node.tests.inherited_from!.length} data-cap-inherited="">
          <p class="mb-1 text-[12px] leading-snug text-[var(--plc-on-muted)]">End-to-end tests a parent links with <code class="font-mono text-[11.5px]">scope: subtree</code>. They prove this capability too.</p>
          <ul class="flex flex-col">
            <For each={props.node.tests.inherited_from}>
              {(t) => (
                <li>
                  <button type="button" class="rail-row" classList={{ "rail-file-bad": !t.resolves }} disabled={!t.resolves} onClick={() => props.onOpenAt(t.path)} data-cap-inherited-test={t.path}>
                    <span class="min-w-0">
                      <span class="block truncate">{t.path.slice(t.path.lastIndexOf("/") + 1)}</span>
                      <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]">from {props.byId.get(t.node)?.title ?? t.node}</span>
                    </span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </RailSection>
      </Show>
      <Show when={props.node.docs.length}>
        <RailSection title="Guides">
          <ul class="flex flex-col gap-1">
            <For each={props.node.docs}>
              {(d) => (
                <li>
                  <button type="button" class="rail-file-path" onClick={() => props.onOpenAt(d)}>
                    <span class="rail-file-name">{d}</span>
                  </button>
                </li>
              )}
            </For>
          </ul>
        </RailSection>
      </Show>
      <button type="button" class="cap-source" onClick={() => props.onOpenAt(props.node.file)}>
        Defined in {props.node.file}
      </button>
    </div>
  );
}

function Unclaimed(props: {
  diff: Record<string, [number, number]> | undefined;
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
        <h2 class="rail-title">{props.folder ? <span class="rail-title-path">{props.folder}/</span> : "Unclaimed code"}</h2>
        <p class="rail-prose">
          <Show
            when={group()}
            fallback={
              <>
                {fmt(props.map?.loc?.unclaimed ?? 0)} LOC in {fmt(props.map?.loc?.unclaimed_files ?? 0)} files that no capability claims, so none links tests to them. Existing
                unclaimed code is allowed; a new file here fails <code class="font-mono text-[12px]">srcly capabilities check</code>.
              </>
            }
          >
            {(g) => (
              <>
                {fmt(g().loc)} LOC in {g().files.length} {g().files.length === 1 ? "file" : "files"} that no capability claims, so none links tests to them.
              </>
            )}
          </Show>
        </p>
      </div>
      <Show
        when={group()}
        fallback={
          <RailSection title="Folders" count={groups().length}>
            <ul class="flex flex-col">
              <For each={groups()}>
                {(g) => (
                  <li>
                    <button type="button" class="rail-row" onClick={() => props.onSelect(`${UNCLAIMED}:${g.folder}`)} data-cap-unclaimed-folder={g.folder}>
                      <span class="min-w-0 truncate font-mono text-[12px]">{g.folder}/</span>
                      <span class="flex shrink-0 items-baseline gap-2">
                        <span class="text-[11px] tabular-nums text-[var(--plc-on-subtle)]">
                          {g.files.length} {g.files.length === 1 ? "file" : "files"}
                        </span>
                        <span class="rail-loc w-[3.25rem] text-right">{fmt(g.loc)}</span>
                      </span>
                    </button>
                  </li>
                )}
              </For>
            </ul>
          </RailSection>
        }
      >
        {(g) => (
          <section>
            <FileList
              files={g().files.map((f) => {
                const d = props.diff?.[f.path];
                return d ? { ...f, badge: `+${d[0]} −${d[1]}` } : f;
              })}
              base={g().folder}
              hideBase
              limit={8}
              onOpen={props.onOpenAt}
            />
          </section>
        )}
      </Show>
    </div>
  );
}

const CSS = `
.cap-view { --cap-gap: 2px; font-size: 13px; }
/* Tailwind 4 gives buttons the arrow cursor; everything that does something here shows the hand. */
.cap-view button:not(:disabled) { cursor: pointer; }
.cap-canvas { background: var(--plc-surface-muted); }
.cap-area { position: absolute; box-sizing: border-box; background: color-mix(in oklab, var(--plc-on-surface) 9%, var(--plc-surface)); border-radius: 3px; overflow: hidden; }
.cap-area-unclaimed { background: repeating-linear-gradient(135deg, var(--plc-surface) 0 7px, color-mix(in oklab, var(--plc-on-surface) 5%, var(--plc-surface)) 7px 8px); }
.cap-area-head { display: flex; align-items: center; width: 100%; height: 22px; }
.cap-area-title { display: flex; flex: 1; min-width: 0; align-items: baseline; gap: 6px; height: 100%; padding: 3px 4px 0 7px; text-align: left; font-size: 12.5px; font-weight: 600; letter-spacing: -0.005em; color: var(--plc-on-surface); transition: color 140ms ease; }
.cap-area-title .cap-area-weak { margin-left: auto; }
.cap-area-title-selected { color: var(--plc-accent); }
.cap-area-own { flex: none; font-size: 11px; font-weight: 400; color: var(--plc-on-subtle); }
.cap-area-unclaimed .cap-area-title { color: var(--plc-on-muted); font-weight: 500; }
.cap-weak i.cap-loose-mark { background: repeating-linear-gradient(135deg, var(--plc-surface) 0 2px, var(--plc-on-subtle) 2px 3px); }
.cap-area-loose-note { font-size: 11px; color: var(--plc-error); white-space: nowrap; }
.cap-area-hit { box-shadow: inset 0 -2px 0 var(--plc-accent); }
/* The magnifier is the zoom control: always faintly there (double-click is the shortcut), clear on hover. */
.cap-area-mag { flex: none; display: grid; place-items: center; width: 22px; height: 22px; margin-right: 1px; border-radius: 4px; color: var(--plc-on-subtle); opacity: 0.5; cursor: zoom-in; transition: opacity 140ms ease, color 140ms ease, background-color 140ms ease; }
.cap-area-mag-here { opacity: 1; cursor: zoom-out; }
.cap-area-head:hover .cap-area-mag { opacity: 1; }
@media (hover: hover) { .cap-area-mag:hover { color: var(--plc-accent); background: color-mix(in oklab, var(--plc-on-surface) 7%, transparent); } }
@media (hover: none) { .cap-area-mag { opacity: 1; } }
.cap-ring { position: absolute; box-sizing: border-box; pointer-events: none; z-index: 3; border-radius: 3px; box-shadow: inset 0 0 0 2px var(--plc-accent); }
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
  .cap-area-title:hover { color: var(--plc-accent); }
}
.cap-tile:active { transform: scale(0.99); }
.cap-tile:focus-visible, .cap-area-title:focus-visible, .cap-area-mag:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: -2px; }
.cap-selected { box-shadow: inset 0 0 0 2px var(--plc-accent); z-index: 2; }
.cap-dim { opacity: 0.22; filter: saturate(0.2); }
.cap-guide-lit { box-shadow: inset 0 0 0 2px var(--plc-accent); }
.cap-guide-title { margin-top: 2px; font-size: 17px; font-weight: 600; line-height: 1.3; color: var(--plc-on-surface); }
.cap-guide-intro { font-size: 13px; line-height: 1.5; color: var(--plc-on-muted); white-space: pre-line; }
.cap-guide-sections { display: flex; flex-direction: column; gap: 2px; }
.cap-guide-section { display: grid; grid-template-columns: 22px minmax(0, 1fr); gap: 8px; margin: 0 -8px; padding: 8px; border-radius: 6px; transition: background-color 120ms ease; }
.cap-guide-section-at { background: var(--plc-surface-hover); }
.cap-guide-step { display: flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 999px; background: var(--plc-surface-selected); color: var(--plc-accent); font-size: 11.5px; font-weight: 600; font-variant-numeric: tabular-nums; }
.cap-guide-section-title { font-size: 13.5px; font-weight: 600; line-height: 20px; color: var(--plc-on-surface); }
.cap-guide-text { margin-top: 2px; font-size: 12.5px; line-height: 1.5; color: var(--plc-on-muted); white-space: pre-line; }
.cap-guide-refs { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.cap-guide-chip, .cap-guide-code { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--plc-border); font-size: 11.5px; line-height: 18px; color: var(--plc-accent); transition: background-color 120ms ease; }
.cap-guide-code { font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; border-radius: 4px; }
.cap-guide-code-file { color: var(--plc-on-subtle); }
.cap-guide-chip:not(:disabled):hover, .cap-guide-code:not(:disabled):hover { background: var(--plc-surface-hover); }
.cap-filtering .cap-lit { box-shadow: inset 0 0 0 1.5px var(--plc-accent); }
.cap-row-area { align-items: flex-start; padding-block: 6px; }
.cap-bar { position: relative; display: inline-block; height: 4px; border-radius: 2px; background: color-mix(in oklab, var(--plc-on-surface) 9%, var(--plc-surface)); overflow: hidden; flex: none; }
.cap-bar > span { position: absolute; inset: 0 auto 0 0; border-radius: 2px; }
@media (hover: hover) { .cap-anchor:not(:disabled):hover { color: var(--plc-accent); } }
.cap-anchor:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; border-radius: 2px; }
.cap-anchor.rail-file-bad { color: var(--plc-error); }
.cap-anchors { display: flex; flex-wrap: wrap; gap: 0 10px; padding: 0 0 2px 0; font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; }
.cap-anchor { color: var(--plc-on-muted); }
.cap-source { align-self: flex-start; font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; color: var(--plc-on-subtle); transition: color 120ms ease; }
@media (hover: hover) { .cap-source:hover, .cap-link-quiet:hover, .cap-link:hover { color: var(--plc-accent-hover); } }
.cap-link { color: var(--plc-accent); }
.cap-errors { border-radius: 4px; background: color-mix(in oklab, var(--plc-error) 8%, var(--plc-surface)); padding: 6px 10px; font-size: 12px; }
.cap-errors summary { cursor: pointer; font-weight: 600; color: var(--plc-error); }
.cap-errors p { margin: 4px 0 0; overflow-wrap: anywhere; }
.cap-crumb { height: 24px; padding: 0 6px; border-radius: 4px; color: var(--plc-on-muted); }
.cap-crumb-here { color: var(--plc-on-surface); font-weight: 600; }
@media (hover: hover) { .cap-crumb:hover { background: var(--plc-surface-hover); } }
.cap-search { display: flex; align-items: center; gap: 6px; height: 26px; flex: 0 1 220px; min-width: 120px; padding: 0 8px; border: 1px solid var(--plc-border); border-radius: 6px; background: var(--plc-surface); color: var(--plc-on-subtle); cursor: text; }
.cap-search:focus-within { border-color: var(--plc-border-focus); box-shadow: 0 0 0 3px color-mix(in oklab, var(--plc-border-focus) 18%, transparent); }
.cap-search input { flex: 1; min-width: 0; height: 100%; border: 0; outline: 0; background: transparent; font-size: 12.5px; color: var(--plc-on-surface); }
.cap-search kbd { font-family: inherit; font-size: 10.5px; padding: 0 5px; border: 1px solid var(--plc-border); border-radius: 4px; color: var(--plc-on-subtle); }
.cap-weak { display: inline-flex; flex-shrink: 0; white-space: nowrap; align-items: center; gap: 5px; height: 26px; padding: 0 8px; border-radius: 6px; font-size: 12px; color: var(--plc-on-muted); transition: background-color 120ms ease; }
.cap-weak i { width: 7px; height: 7px; border-radius: 2px; }
.cap-weak:disabled { opacity: 0.45; cursor: not-allowed; }
.cap-weak[aria-pressed="true"] { background: var(--plc-surface-selected); color: var(--plc-on-surface); }
@media (hover: hover) { .cap-weak:hover { background: var(--plc-surface-hover); } }
/* Pressed: one step past hover, and it snaps in. Compact buttons also shrink a little. */
.cap-area-title:active, .cap-source:active { color: var(--plc-accent-pressed); }
.cap-area-mag:active, .cap-weak:active, .cap-seg button[aria-checked="false"]:active { background: var(--plc-surface-pressed); }
.cap-area-mag:active, .cap-weak:active { transform: scale(0.94); }
.cap-card-promise { margin: 6px 0 10px; font-size: 13px; line-height: 1.5; }
.cap-card-path { margin-top: 2px; font-family: var(--plc-font-mono, ui-monospace, monospace); font-size: 11px; color: var(--plc-on-subtle); overflow-wrap: anywhere; }
.cap-desc-share { margin-top: 6px; font-size: 11.5px; color: var(--plc-on-subtle); }
.cap-card-promise + .cap-how { margin: -4px 0 10px; font-size: 12px; line-height: 1.5; color: var(--plc-on-muted); white-space: pre-line; }
.rail-prose.cap-how { font-size: 13px; color: var(--plc-on-muted); white-space: pre-line; }
.cap-loading-note { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); max-width: 44ch; margin: 0; padding: 10px 14px; border-radius: 6px; background: var(--plc-surface); border: 1px solid var(--plc-border); font-size: 13px; line-height: 1.5; color: var(--plc-on-muted); text-align: center; }
.cap-change-line { margin: 0; font-size: 12.5px; line-height: 1.45; }
.cap-card-lens { margin: 6px 0 2px; padding: 6px 8px; border-radius: 6px; background: color-mix(in oklab, var(--plc-chart-6) 7%, var(--plc-surface)); }
.cap-card-files { display: flex; flex-direction: column; gap: 1px; margin: 4px 0 0; padding: 0; list-style: none; font-size: 12px; }
.cap-card-files li { display: flex; justify-content: space-between; gap: 10px; }
.cap-seg-count { margin-left: 5px; font-size: 11px; font-variant-numeric: tabular-nums; color: var(--plc-on-subtle); }
.cap-seg button { display: inline-flex; align-items: center; }
.cap-skeleton { position: absolute; inset: 2px; display: grid; grid-template-columns: 3fr 2fr 2fr 1fr; grid-template-rows: 2fr 1fr 1fr; gap: 2px; }
.cap-skeleton > div { border-radius: 3px; background: color-mix(in oklab, var(--plc-on-surface) 7%, var(--plc-surface)); animation: cap-pulse 1.4s ease-in-out infinite; }
.cap-skeleton > div:first-child { grid-row: span 2; }
@keyframes cap-pulse { 50% { opacity: 0.55; } }
@media (prefers-reduced-motion: reduce) { .cap-skeleton > div { animation: none; } }
.cap-seg { display: inline-flex; flex: none; height: 26px; padding: 2px; gap: 2px; border-radius: 6px; background: color-mix(in oklab, var(--plc-on-surface) 6%, var(--plc-surface)); }
.cap-seg button { padding: 0 8px; border-radius: 4px; font-size: 12px; color: var(--plc-on-muted); transition: background-color 120ms ease, color 120ms ease; }
.cap-seg button[aria-checked="true"] { background: var(--plc-surface); color: var(--plc-on-surface); box-shadow: 0 0 0 1px var(--plc-border); }
@media (hover: hover) { .cap-seg button[aria-checked="false"]:hover { color: var(--plc-on-surface); } }
.cap-seg button:focus-visible, .cap-since:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; }
.cap-since { flex: none; height: 26px; padding: 0 6px; border: 1px solid var(--plc-border); border-radius: 6px; background: var(--plc-surface); font-size: 12px; color: var(--plc-on-surface); }
/* The inspector's declaration list: a checkbox row per declaration, its owners under it. */
.cap-decls { display: flex; flex-direction: column; max-height: 280px; overflow-y: auto; }
.cap-decl { display: flex; align-items: center; gap: 8px; padding: 3px 2px; border-radius: 4px; cursor: pointer; }
@media (hover: hover) { .cap-decl:hover { background: var(--plc-surface-hover); } }
.cap-decl-owners { display: flex; flex-wrap: wrap; gap: 4px; padding: 0 0 4px 24px; }
.cap-decl-owner { font-size: 11px; color: var(--plc-on-muted); text-decoration: underline; text-decoration-color: var(--plc-border); text-underline-offset: 2px; }
.cap-assign { flex: none; height: 26px; padding: 0 10px; border-radius: 6px; font-size: 12px; font-weight: 500; color: var(--plc-on-accent, white); background: var(--plc-accent); }
.cap-assign:disabled { opacity: 0.45; cursor: default; }
/* A parent tile's children: quiet outlines under the tile's own text, never a click target. */
.cap-inner { position: absolute; box-sizing: border-box; pointer-events: none; border: 1px solid color-mix(in oklab, var(--plc-on-surface) 18%, transparent); border-radius: 2px; overflow: hidden; }
.cap-inner-own { border-style: dashed; }
.cap-inner-label { display: block; padding: 1px 4px; font-size: 10.5px; line-height: 14px; color: var(--plc-on-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* What a shared file's named declarations leave of a capability's share: quiet, so the declarations read first. */
.cap-tile-rest { --cap-bg: transparent !important; background-image: repeating-linear-gradient(135deg, transparent 0 5px, color-mix(in oklab, var(--plc-on-surface) 6%, transparent) 5px 6px); }
.cap-tile-rest .cap-tile-title { color: var(--plc-on-subtle); }
.cap-kids { color: var(--plc-on-subtle); font-family: var(--plc-font-sans, inherit); }
/* The place of a capability in its parent's authored order (order:), before its title. */
.cap-rank { display: inline-block; min-width: 15px; margin-right: 4px; padding: 0 3px; border-radius: 3px; font-size: 10.5px; line-height: 15px; text-align: center; font-variant-numeric: tabular-nums; color: var(--plc-on-muted); background: color-mix(in oklab, var(--plc-on-surface) 8%, transparent); vertical-align: 1px; }
.cap-lens-note { min-width: 0; font-size: 12px; color: var(--plc-on-subtle); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cap-area-changed { color: var(--plc-chart-6); }
/* The selection's partners on the map: a cyan ring imports it, a dashed ring is imported by it; the rest fades. The lens fill stays. */
.cap-link-in { box-shadow: inset 0 0 0 2px var(--plc-chart-2); }
.cap-link-out { box-shadow: inset 0 0 0 1.5px var(--plc-on-muted); }
.cap-link-in.cap-link-out { box-shadow: inset 0 0 0 2px var(--plc-chart-2), inset 0 0 0 3.5px var(--plc-on-muted); }
.cap-link-fade { opacity: 0.38; }
.cap-layer-bar { position: absolute; left: 3px; right: 3px; bottom: 3px; height: 4px; display: flex; gap: 1px; border-radius: 2px; overflow: hidden; pointer-events: none; }
.cap-link-flag { display: block; font-size: 11px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cap-link-chip { position: absolute; z-index: 5; display: flex; align-items: center; gap: 6px; height: 28px; padding: 0 3px 0 9px; font-size: 12px; white-space: nowrap; border-radius: 6px; background: var(--plc-surface); box-shadow: var(--plc-menu-shadow); }
.cap-link-open { height: 22px; padding: 0 8px; border-radius: 4px; background: var(--plc-accent); color: var(--plc-on-accent, white); font-weight: 500; transition: background-color 120ms ease; }
@media (hover: hover) { .cap-link-open:hover { background: var(--plc-accent-hover); } }
.cap-link-open:active { background: var(--plc-accent-pressed); transform: scale(0.97); }
.cap-link-open:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; }
.cap-lead-open { color: var(--plc-accent); border-radius: 2px; transition: color 120ms ease; }
@media (hover: hover) { .cap-lead-open:hover { color: var(--plc-accent-hover); text-decoration: underline; } }
.cap-lead-open:active { color: var(--plc-accent-pressed); }
.cap-lead-open:focus-visible { outline: 2px solid var(--plc-border-focus); outline-offset: 1px; }
.cap-link-dot { flex: none; width: 6px; height: 6px; border-radius: 50%; background: var(--plc-chart-2); }
.cap-link-dot-uses { background: transparent; box-shadow: inset 0 0 0 1.5px var(--plc-on-muted); }
.cap-base-line { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; margin-top: 2px; font-size: 11px; color: var(--plc-on-subtle); overflow-wrap: anywhere; }
@media (prefers-reduced-motion: reduce) { .cap-tile { transition: none; } }
`;
