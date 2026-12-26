import { For, Show, createEffect, createMemo, createResource, createSignal, on, onCleanup, onMount } from "solid-js";
import { RightPanel } from "../rightPanel";
import { isOutageError, phase, recoveries, suspect } from "../../services/connection";
import { ViewTools } from "../viewToolbar";
import { go, location, replace } from "../../navigation/store";
import { segmentedKeyDown } from "../../components/ui/segmentedKeys";
import JourneyCanvas from "./JourneyCanvas";
import JourneyControls from "./JourneyControls";
import { reading } from "./viewport";
import JourneyStates from "./JourneyStates";
import JourneyStatePanel from "./JourneyStatePanel";
import JourneyRail from "./JourneyRail";
import JourneyStrip from "./JourneyStrip";
import JourneyScorecard from "./JourneyScorecard";
import JourneyBuild from "./JourneyBuild";
import JourneyProposals from "./JourneyProposals";
import { Lightbox } from "./shots";
import JourneyPicker, { type PickerItem } from "./JourneyPicker";
import { ChevronLeft, ChevronRight, Columns3 } from "lucide-solid";
import JourneyScenarioNav from "./JourneyScenarioNav";
import { fetchJourneyList, fetchJourneyMap, journeyEventsUrl, litPath, stampJourneyMap, type JourneyMap, type Problem } from "./model";
import "../../components/ui/toolbar.css";
import "./journeys.css";

const MODES = ["steps", "graph", "build", "states", "controls"] as const;
type Mode = (typeof MODES)[number] | "proposals";
const MODE_LABEL = { steps: "Scenarios", graph: "Graph", build: "Build", states: "States", controls: "Controls" } as const;
const MODE_TITLE = { graph: "The surface graph, with the open path lit", build: "What the proposal needs built, ranked by value for its cost", states: "Every state of the whole window, and what its panes disagree on", controls: "What each gesture does to each object, pane by pane" } as const;
// How long before a failed re-read, or a stream the browser gave up on, is tried again.
const RETRY_MS = 2000;
// The picker's entry that opens the Proposals page instead of picking one.
const PROPOSALS_PAGE = "__proposals";
const RAIL_KEY = "srcly.journeys.railWidth";
const RAIL_MIN = 300;
const RAIL_MAX = 720;

// Journeys (`?view=journeys`): user flow maps from docs/journeys/*.yaml and map-shaped YAML under docs/, or any
// map file by path (`jmap`), read with one proposal (`jprop`: today, a proposal file beside the map, or all).
// A map with a viewport block has a fourth, the states of the whole window (`jmode=states`).
// Three views: the scenarios (a scorecard, or an open scenario's paths as step lanes, `jstep`), the graph
// (`jmode=graph`, with the open path lit), and what the proposal needs built (`jmode=build`). The Proposals page
// (`jmode=proposals`) compares every proposal. Scenario (`jscen`), path (`jpath`) and one selection, a surface
// (`jsurf`), a move (`jedge`) or a group (`jgroup`), live in the URL too. The open map reloads when its file, its
// lock, a proposal or a linked file changes. Not srcly's Flows view (static call-graph flows).

const lastGood = new Map<string, JourneyMap>();

export default function JourneysView(props: { rootPath: string; onOpenAt: (at: string, line?: number) => void }) {
  const [list, { refetch: refetchList }] = createResource(() => props.rootPath || null, fetchJourneyList);
  const file = createMemo(() => location().jmap ?? list()?.maps.find((m) => !m.error)?.file ?? null);
  const prop = createMemo(() => location().jprop ?? null);
  // A proposal switch refetches; the resource keeps showing the last map until the new one lands, so nothing blanks.
  const [loaded, { mutate, refetch: refetchMap }] = createResource(
    () => (props.rootPath && file() ? { path: props.rootPath, file: file()!, prop: prop() } : null),
    (k) => fetchJourneyMap(k.path, k.file, k.prop),
  );
  // While the server is away the last map read stays on screen (the header says it is out of date), even if the
  // view was mounted again and its own read failed.
  const mapKey = () => `${props.rootPath}\n${file()}\n${prop() ?? ""}`;
  const map = (): JourneyMap | undefined => {
    if (!loaded.error) {
      const m = loaded.latest;
      if (m) lastGood.set(mapKey(), m);
      return m;
    }
    return isOutageError(loaded.error) ? lastGood.get(mapKey()) : undefined;
  };

  const scenario = createMemo(() => map()?.scenarios.find((s) => s.id === location().jscen) ?? null);
  const scenarioNo = createMemo(() => {
    const i = map()?.scenarios.findIndex((s) => s.id === location().jscen) ?? -1;
    return i >= 0 ? i + 1 : null;
  });
  const path = createMemo(() => {
    const s = scenario();
    if (!s) return null;
    return s.paths.find((p) => p.id === location().jpath) ?? s.paths[0] ?? null;
  });
  const hasScenarios = () => (map()?.scenarios.length ?? 0) > 0;
  const mode = (): Mode => {
    const m = location().jmode;
    if (m === "graph" || m === "build" || m === "proposals") return m;
    if ((m === "states" || m === "controls") && map()?.viewport) return m;
    return hasScenarios() ? "steps" : "graph";
  };
  // States and Controls only on a map with a viewport block, and last, so the other three never move.
  const modes = () => (map()?.viewport ? MODES : MODES.slice(0, 3));
  const step = createMemo(() => {
    const p = path();
    if (!p) return 1;
    const n = Number(location().jstep);
    return Number.isFinite(n) && n >= 1 ? Math.min(n, p.steps.length + 1) : 1;
  });
  const lit = createMemo(() => (map() ? litPath(map()!, path()) : litPath({ transitions: [], surfaces: [] } as unknown as JourneyMap, null)));
  const stale = createMemo(() => new Set(map()?.freshness.stale_surfaces ?? []));
  // A step hovered in the rail lights its screen (and the move into it) on the graph, without selecting anything.
  const [hoverStep, setHoverStep] = createSignal<number | null>(null);

  const [stamping, setStamping] = createSignal(false);
  const stamp = async () => {
    const m = map();
    if (!m) return;
    setStamping(true);
    try {
      mutate(await stampJourneyMap(props.rootPath, m.file));
    } finally {
      setStamping(false);
    }
  };

  // Live reload: while a map is open in a visible tab, the server streams its version, and a map whose own
  // `version` differs is read again. The stream sends the version on each connect, so a change made while it was
  // closed or cut off shows on reconnect. While the server is lost the connection monitor looks for it instead.
  let latest: { file: string; version: string } | null = null;
  let asked = "";
  let busy = false;
  let retryRead: number | undefined;
  const reload = async () => {
    window.clearTimeout(retryRead);
    const m = map(), want = latest, p = prop();
    if (busy || !m || !want || m.file !== want.file || m.version === want.version) return;
    // Once for each version: a map that still differs after its read waits for the next one.
    const key = `${want.file}\n${p ?? ""}\n${want.version}`;
    if (key === asked) return;
    busy = true;
    try {
      const next = await fetchJourneyMap(props.rootPath, want.file, p);
      asked = key;
      if (map()?.file === next.file && prop() === p) mutate(next);
    } catch {
      // A map being rewritten may not parse for a moment.
      retryRead = window.setTimeout(() => void reload(), RETRY_MS);
    } finally {
      busy = false;
    }
    if (latest !== want || prop() !== p) void reload();
  };
  // A map read for another reason (a proposal switch) can be older than the last version too.
  createEffect(on(map, () => void reload()));
  onCleanup(() => window.clearTimeout(retryRead));

  const [visible, setVisible] = createSignal(!document.hidden);
  const onVisibility = () => setVisible(!document.hidden);
  onMount(() => document.addEventListener("visibilitychange", onVisibility));
  onCleanup(() => document.removeEventListener("visibilitychange", onVisibility));
  const openFile = createMemo(() => (map()?.file === file() ? file() : null));
  const away = createMemo(() => phase() === "lost");
  // A refreshed scan result notifies `rootPath` with the same folder: that must not reopen the stream.
  const root = createMemo(() => props.rootPath);
  const [reopen, setReopen] = createSignal(0);
  createEffect(() => {
    const open = openFile();
    reopen();
    if (!open || !visible() || away()) return;
    const source = new EventSource(journeyEventsUrl(root(), open));
    let again: number | undefined;
    source.onmessage = (e: MessageEvent<string>) => {
      latest = { file: open, version: e.data };
      void reload();
    };
    // `EventSource` bypasses the fetch wrapper, so an idle view hears of a lost server only here.
    source.onerror = () => {
      // Still connecting: the connection dropped, and the browser retries. Closed: an error status, and it gave up.
      if (source.readyState !== EventSource.CLOSED) return suspect("network");
      suspect("status");
      again = window.setTimeout(() => setReopen((n) => n + 1), RETRY_MS);
    };
    onCleanup(() => {
      source.close();
      window.clearTimeout(again);
    });
  });
  // Back after an outage: read again whatever failed.
  createEffect(
    on(
      recoveries,
      () => {
        if (list.error) refetchList();
        if (loaded.error) refetchMap();
      },
      { defer: true },
    ),
  );

  // Back follows screens, not selections: opening or closing a scenario, switching view, map or proposal, and the
  // Proposals page add a history entry (`go`); picking a path, a step, a surface, a move or a group only rewrites
  // the URL (`replace`), so a refresh keeps it.
  const NONE = { jsurf: undefined, jedge: undefined, jgroup: undefined, jstate: undefined, jfind: undefined };
  const openScenario = (id: string | null, at?: { path?: string; step?: number }) => {
    const patch = { jscen: id ?? undefined, jpath: at?.path, jstep: at?.step ? String(at.step) : undefined, ...NONE };
    if ((id ?? undefined) === location().jscen) replace(patch);
    else go(patch);
  };
  const selectSurface = (id: string | null) => replace({ ...NONE, jsurf: id ?? undefined });
  const selectEdge = (id: string | null) => replace({ ...NONE, jedge: id ?? undefined });
  const selectGroup = (id: string | null) => replace({ ...NONE, jgroup: id ?? undefined });
  const selectState = (id: string | null) => replace({ ...NONE, jstate: id ?? undefined });
  const selectFinding = (id: string | null) => replace({ ...NONE, jfind: id ?? undefined });
  /** The two views of a dense app's whole window; they share the rail and its selection. */
  const dense = () => mode() === "states" || mode() === "controls";
  const openProblem = (p: Problem) => {
    if (p.proposal && p.proposal !== map()?.proposal && map()?.proposals.some((r) => r.id === p.proposal)) {
      // A proposal's own problem lives in that proposal's paths: read the map with it first.
      go({ jprop: p.proposal, jscen: p.scenario, jpath: p.path, jstep: p.step ? String(p.step) : undefined, ...NONE });
      return;
    }
    if (p.scenario) openScenario(p.scenario, { path: p.path, step: p.step ?? undefined });
    else if (p.where && map()?.surfaces.some((s) => s.id === p.where)) selectSurface(p.where);
  };
  // Esc steps out one level: a selection first, then the open scenario, then the Proposals page. Never while
  // typing, and the screenshot lightbox (a capturing listener) takes its own Esc first.
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target as HTMLElement | null;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    const l = location();
    // The code viewer over the view (a cite opened from a step) takes its own Esc; the step stays as it was.
    if (l.code) return;
    if (l.jsurf || l.jedge || l.jgroup || (dense() && (l.jstate || l.jfind))) replace(NONE);
    else if (l.jscen && !dense()) openScenario(null);
    else if (l.jmode === "proposals") go({ jmode: undefined });
    else return;
    e.preventDefault();
  };
  onMount(() => window.addEventListener("keydown", onKey));
  onCleanup(() => window.removeEventListener("keydown", onKey));

  // Inside a scenario, over the lanes or the graph: ←/→ walk the path, ↑/↓ switch path, j and k open the next and
  // previous scenario in map order on a path of the same kind (srcly's [ toggles the file sidebar everywhere). They leave text fields, menus, the segmented
  // controls and the rail grip alone, and the lightbox keeps its own keys.
  // In the lanes a new step clears a screen opened beside the old one; on the graph the rail keeps its selection.
  const walkPath = (id: string, n: number) => replace({ jpath: id, jstep: String(n), ...(mode() === "steps" ? NONE : {}) });
  const clampStep = (p: { steps: unknown[] }, n: number) => Math.max(1, Math.min(n, p.steps.length + 1));
  // Another scenario opens on a path of the same kind as the open one, when it has one.
  const showScenario = (id: string) => {
    const next = map()?.scenarios.find((s) => s.id === id);
    if (!next) return;
    const same = next.paths.find((p) => p.kind === path()?.kind);
    openScenario(next.id, { path: same && same.id !== next.paths[0]?.id ? same.id : undefined });
  };
  const stepScenario = (d: 1 | -1) => {
    const next = (map()?.scenarios ?? [])[(scenarioNo() ?? 0) - 1 + d];
    if (next) showScenario(next.id);
  };
  const onWalkKey = (e: KeyboardEvent) => {
    if (e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
    // Over the whole window, j and k step through the findings in the rail's order.
    if (dense() && (e.key === "j" || e.key === "k") && !location().code && !document.querySelector("[data-journey-lightbox]") && !(e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable], [role=dialog]"))) {
      const all = reading(map()!).changes.flatMap((c) => c.findings);
      const i = all.indexOf(location().jfind ?? "");
      const next = i < 0 ? all[e.key === "j" ? 0 : all.length - 1] : all[i + (e.key === "j" ? 1 : -1)];
      if (next) selectFinding(next);
      return e.preventDefault();
    }
    if (mode() !== "steps" && mode() !== "graph") return;
    const s = scenario();
    const p = path();
    if (!s || !p) return;
    const t = e.target instanceof Element ? e.target : null;
    if (t?.closest("input, textarea, select, [contenteditable], [role=listbox], [role=menu], [role=dialog], .jr-lightbox")) return;
    if (document.querySelector("[data-journey-lightbox]") || location().code) return;
    // The segmented controls and the rail grip use the arrows themselves; letters still work from them.
    const arrowsTaken = !!t?.closest("[role=radiogroup], [role=tablist], [role=separator]");
    if (arrowsTaken && e.key.startsWith("Arrow")) return;
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      const n = clampStep(p, step() + (e.key === "ArrowRight" ? 1 : -1));
      if (n !== step()) walkPath(p.id, n);
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && s.paths.length > 1) {
      const i = s.paths.findIndex((x) => x.id === p.id);
      const q = s.paths[(i + (e.key === "ArrowDown" ? 1 : -1) + s.paths.length) % s.paths.length];
      walkPath(q.id, clampStep(q, step()));
    } else if (e.key === "j" || e.key === "k") stepScenario(e.key === "j" ? 1 : -1);
    else return;
    e.preventDefault();
  };
  onMount(() => window.addEventListener("keydown", onWalkKey));
  onCleanup(() => window.removeEventListener("keydown", onWalkKey));

  const maps = () => list()?.maps ?? [];
  // A map opened by path that is not in docs/journeys still gets a tab, so the toolbar names what is shown.
  const tabs = createMemo(() => {
    const f = file();
    const ms = maps().map((m) => ({ file: m.file, title: m.title, folder: m.folder ?? f?.slice(0, f.lastIndexOf("/")) ?? "" }));
    if (f && !ms.some((m) => m.file === f)) ms.push({ file: f, title: map()?.title ?? f.split("/").pop()!, folder: f.slice(0, f.lastIndexOf("/")) });
    // Grouped by folder in the order srcly found them (docs/journeys first), so the picker's sections hold together.
    const order = [...new Set(ms.map((m) => m.folder))];
    return ms.sort((a, b) => order.indexOf(a.folder) - order.indexOf(b.folder));
  });
  // States and Controls show one selection two ways, so moving between them keeps it.
  const setMode = (m: Mode) => go({ jmode: m === "steps" ? undefined : m, ...(dense() && (m === "states" || m === "controls") ? {} : NONE) });
  const proposals = createMemo(() => (map()?.proposals ?? []).filter((r) => r.id !== "all"));
  const selected = () => map()?.proposal ?? "today";
  const FRESH_WORD = { fresh: "Fresh", "needs-review": "Needs review", unstamped: "Not stamped", "no-files": "Not linked" } as const;
  // Every map srcly found, as picker rows: its folder, scenarios and screens, and whether it is still true to the code.
  const mapItems = createMemo((): PickerItem[] => {
    const byFile = new Map(maps().map((m) => [m.file, m]));
    return tabs().map((t) => {
      const m = byFile.get(t.file);
      const item: PickerItem = {
        id: t.file,
        title: t.title,
        sub: m?.error ? `Does not load: ${m.error}` : [t.file.split("/").pop(), m?.proposals ? `${m.proposals} proposal${m.proposals === 1 ? "" : "s"}` : null].filter(Boolean).join(" · "),
        disabled: !!m?.error,
        group: t.folder,
        columns: ["Scenarios", "Screens", "Code"],
        search: t.file,
        facts: (
          <>
            <span class="jr-pick-fact tabular-nums">{m?.scenarios ?? "–"}</span>
            <span class="jr-pick-fact tabular-nums">{m?.surfaces ?? "–"}</span>
            <span class={`jr-pick-fact jr-pick-fresh-${m?.freshness?.status ?? "none"}`}>{m?.freshness ? FRESH_WORD[m.freshness.status] : "–"}</span>
          </>
        ),
      };
      return item;
    });
  });
  // Today, each proposal, all of them, and the page that compares them: each row says what it lifts and costs.
  const propItems = createMemo((): PickerItem[] => {
    const m = map();
    if (!m) return [];
    const cols = ["Lifts", "Points", "A unit"];
    const facts = (r: (typeof m.proposals)[number]) => (
      <>
        <span class="jr-pick-fact tabular-nums">{r.covered ? `${r.lifted} of ${r.covered}` : "–"}</span>
        <span class="jr-pick-fact tabular-nums">{r.points ? `+${Math.round(r.points)}` : "–"}</span>
        <span class="jr-pick-fact tabular-nums">{r.value != null ? r.value.toFixed(1) : r.unsized.length ? "size?" : "–"}</span>
      </>
    );
    const scen = m.scenarios.length;
    const items: PickerItem[] = [
      {
        id: "today",
        title: "Today",
        sub: `The app as it is: ${scen} scenario${scen === 1 ? "" : "s"} on today's paths only`,
        group: "Today",
      },
    ];
    proposals().forEach((r) =>
      items.push({
        id: r.id,
        title: r.title,
        tag: r.inline ? "inline in the map" : null,
        sub: r.summary ?? (r.surfaces.length ? `Adds ${r.surfaces.map((x) => x.title).join(", ")}` : `${r.moves} new moves`),
        group: "Proposals",
        columns: cols,
        facts: facts(r),
        search: [r.closes.join(" "), r.surfaces.map((x) => x.title).join(" ")].join(" "),
      }),
    );
    const all = m.proposals.find((r) => r.id === "all");
    if (all)
      items.push({
        id: "all",
        title: "All proposals",
        sub: "Every proposal together: each scenario walks the best proposal's path",
        group: "Together",
        columns: cols,
        facts: facts(all),
      });
    if (proposals().length)
      items.push({
        id: PROPOSALS_PAGE,
        title: "Compare proposals",
        sub: "Every proposal side by side: what it closes, the scenarios it lifts, what it costs",
        action: <Columns3 size={13} aria-hidden="true" />,
      });
    return items;
  });
  const propTitle = () => (mode() === "proposals" ? "Comparing proposals" : selected() === "today" ? "Today" : selected() === "all" ? "All proposals" : proposals().find((r) => r.id === selected())?.title ?? selected());
  const pickProposal = (id: string) => {
    if (id === PROPOSALS_PAGE) return go({ jmode: "proposals", jscen: undefined, jpath: undefined, jstep: undefined, ...NONE });
    // The default (All, or Today on a map without proposals) stays out of the URL.
    const dflt = proposals().length ? "all" : "today";
    // From the Proposals page, a pick reads the map with it: back to the view the page was opened over.
    go({ jprop: id === dflt ? undefined : id, ...(mode() === "proposals" ? { jmode: undefined } : {}), ...NONE });
  };

  // The rail's width is the reader's: dragged by its left edge, kept for the next visit. Journeys only.
  const [railW, setRailW] = createSignal(
    (() => {
      const n = Number(typeof localStorage !== "undefined" ? localStorage.getItem(RAIL_KEY) : NaN);
      return Number.isFinite(n) && n >= RAIL_MIN && n <= RAIL_MAX ? n : 360;
    })(),
  );
  const [resizing, setResizing] = createSignal(false);
  const startResize = (e: PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const x0 = e.clientX;
    const w0 = railW();
    const el = e.currentTarget as HTMLElement;
    el.setPointerCapture(e.pointerId);
    setResizing(true);
    const move = (ev: PointerEvent) => setRailW(Math.round(Math.max(RAIL_MIN, Math.min(RAIL_MAX, w0 + x0 - ev.clientX))));
    const up = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      setResizing(false);
      try {
        localStorage.setItem(RAIL_KEY, String(railW()));
      } catch {
        /* a convenience */
      }
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  };
  const nudgeRail = (e: KeyboardEvent) => {
    const d = e.key === "ArrowLeft" ? 16 : e.key === "ArrowRight" ? -16 : 0;
    if (!d) return;
    e.preventDefault();
    setRailW((w) => Math.max(RAIL_MIN, Math.min(RAIL_MAX, w + d)));
    localStorage.setItem(RAIL_KEY, String(railW()));
  };

  const laneView = () => mode() === "steps" && !!scenario() && !!path();
  // The screen open beside a step in the lanes: only a surface the map has.
  const inspected = () => {
    const id = location().jsurf ?? null;
    return id && map()?.surfaces.some((s) => s.id === id) ? id : null;
  };
  const railProps = (m: JourneyMap) => ({
    map: m,
    rootPath: props.rootPath,
    scenario: scenario(),
    scenarioNo: scenarioNo(),
    path: path(),
    step: step(),
    surface: location().jsurf ?? null,
    edge: laneView() ? null : location().jedge ?? null,
    group: laneView() ? null : location().jgroup ?? null,
    lit: lit(),
    onScenario: (id: string | null) => openScenario(id),
    onPath: (id: string) => replace({ jpath: id }),
    showSteps: mode() === "graph",
    showScenarios: mode() === "graph" || mode() === "build",
    onProblem: openProblem,
    onStep: (sc: string, pa: string, n: number) => openScenario(sc, { path: pa, step: n }),
    onPickStep: (n: number) => replace({ jstep: String(n) }),
    onHoverStep: setHoverStep,
    onSurface: (id: string | null) => selectSurface(id),
    onEdge: (id: string | null) => selectEdge(id),
    onGroup: (id: string | null) => selectGroup(id),
    onOpen: (f: string) => props.onOpenAt(f),
    onStamp: stamp,
    stamping: stamping(),
  });

  return (
    <div class="jr-view" data-view="journeys" data-journey-map={map()?.file} data-journey-proposal={map()?.proposal}>
      <ViewTools>
        <div>
          {/* One fixed-width picker, so a long map title never widens or wraps the toolbar. */}
          <Show when={tabs().length > 1}>
            <JourneyPicker
              kicker="Map"
              label="Map"
              current={file()}
              currentTitle={tabs().find((t) => t.file === file())?.title ?? file() ?? ""}
              items={mapItems()}
              onPick={(f) => f !== file() && go({ jmap: f, jprop: undefined, jscen: undefined, jpath: undefined, jstep: undefined, ...NONE })}
              width={240}
              panelWidth={560}
              filterPlaceholder="Filter maps by title or file"
              data={{ "data-journey-picker": "" }}
            />
          </Show>
          {/* Which proposal the map is read with: always drawn at one width, so it never moves the row. */}
          <JourneyPicker
            kicker="Read with"
            label="Proposal"
            current={mode() === "proposals" ? PROPOSALS_PAGE : selected()}
            currentTitle={propTitle()}
            items={propItems()}
            onPick={(id) => (id !== selected() || mode() === "proposals") && pickProposal(id)}
            width={250}
            panelWidth={600}
            disabled={!map()}
            filterPlaceholder="Filter proposals by title, gap or screen"
            footer={
              <span>
                {proposals().length ? "Each proposal is a file in " : "No proposals yet: write one in "}
                <code>{map()?.proposal_folder ?? "<map>"}/</code>
                {proposals().length ? "." : "<name>.yaml."}
              </span>
            }
            data={{ "data-journey-proposal-picker": "" }}
          />
          {/* Scenarios, graph or build: always drawn, so opening a scenario moves nothing in the toolbar. */}
          <div
            class="cap-seg"
            role="radiogroup"
            aria-label="Show"
            onKeyDown={(e) => mode() !== "proposals" && segmentedKeyDown(e, modes(), mode() as (typeof MODES)[number], setMode)}
            data-journey-mode={mode()}
          >
            <For each={modes()}>
              {(m) => (
                <button
                  type="button"
                  role="radio"
                  aria-checked={mode() === m}
                  tabIndex={mode() === m || (mode() === "proposals" && m === "steps") ? 0 : -1}
                  disabled={m === "steps" && !hasScenarios()}
                  title={
                    m === "steps"
                      ? hasScenarios()
                        ? "Every scenario's odds, or the open scenario's paths as step lanes (←/→ walk, ↑/↓ switch path)"
                        : "This map has no scenarios yet"
                      : MODE_TITLE[m]
                  }
                  onClick={() => setMode(m)}
                  data-journey-mode-option={m}
                >
                  {MODE_LABEL[m]}
                </button>
              )}
            </For>
          </div>
          <Show when={map()}>
            {(m) => (
              <span class={`jr-fresh-chip jr-fresh-${m().freshness.status}`} data-journey-status={m().freshness.status} title={`${{ "needs-review": "Linked files changed since the map was stamped: review the surfaces, then mark it reviewed", fresh: "Every linked file matches the stamp", unstamped: "Not stamped yet: review the map, then mark it reviewed", "no-files": "No surface names the files that draw it, so srcly cannot tell when the map goes stale" }[m().freshness.status]} (${m().freshness.lock})`}>
                {m().freshness.status === "needs-review"
                  ? `${(m().freshness.counts.changed ?? 0) + (m().freshness.counts.missing ?? 0)} changed`
                  : m().freshness.status === "fresh"
                    ? "Fresh"
                    : m().freshness.status === "unstamped"
                      ? "Not stamped"
                      : "Not linked"}
              </span>
            )}
          </Show>
        </div>
      </ViewTools>
      <Show
        when={map()}
        fallback={
          <div class="jr-empty-wrap">
            <Show when={loaded.error} fallback={
              <Show when={list() && !file()} fallback={<p class="jr-empty">Loading the map…</p>}>
                <div class="jr-empty">
                  <p><b>No user flow maps yet.</b></p>
                  <p>
                    Write one as <code>{list()?.folder}/&lt;name&gt;.yaml</code>: surfaces, the moves between them, and scenarios walked step by step
                    (schema v0 in <code>docs/intent/user-flow-maps/shape-brief.md</code>). A map elsewhere in the repo opens with <code>&amp;jmap=&lt;path&gt;</code>.
                  </p>
                </div>
              </Show>
            }>
              <p class="jr-empty">
                {isOutageError(loaded.error)
                  ? "This map could not be read: the Srcly server isn't answering. It loads again when the server is back."
                  : `This map could not be read: ${String(loaded.error?.message ?? loaded.error)}`}
              </p>
            </Show>
          </div>
        }
      >
        {(m) => (
          <div class="jr-body" classList={{ "jr-resizing": resizing() }} style={{ "--jr-rail-w": `${railW()}px` }}>
            <Show when={mode() === "steps" && scenario() && path()}>
              <JourneyStrip
                map={m()}
                rootPath={props.rootPath}
                scenario={scenario()!}
                number={scenarioNo()}
                total={m().scenarios.length}
                onScenarioStep={stepScenario}
                onScenarioPick={showScenario}
                path={path()!}
                step={step()}
                lit={lit()}
                onPick={walkPath}
                surface={inspected()}
                inspect={
                  <Show when={inspected()}>
                    <JourneyRail {...railProps(m())} />
                  </Show>
                }
                onSurface={(id) => selectSurface(id)}
                onOpenCite={(f, line) => props.onOpenAt(f, line)}
                onClose={() => openScenario(null)}
              />
            </Show>
            <Show when={mode() === "steps" && !scenario()}>
              <JourneyScorecard map={m()} onScenario={(id) => openScenario(id)} onSurface={(id) => selectSurface(id)} />
            </Show>
            <Show when={mode() === "graph"}>
              <JourneyCanvas
                map={m()}
                lit={lit()}
                pathKind={path()?.kind ?? null}
                scenario={scenario()}
                scenarioNo={scenarioNo()}
                path={path()}
                selected={location().jsurf ?? null}
                selectedEdge={location().jedge ?? null}
                selectedGroup={location().jgroup ?? null}
                focus={path() ? path()!.steps[(hoverStep() ?? step()) - 1]?.at ?? null : null}
                focusEdge={path() ? lit().into.get(hoverStep() ?? step())?.edge ?? null : null}
                hovering={hoverStep() != null}
                stale={stale()}
                onSelect={(sel) => (sel?.kind === "edge" ? selectEdge(sel.id) : sel?.kind === "group" ? selectGroup(sel.id) : selectSurface(sel?.id ?? null))}
                overlay={
                  <Show when={scenario() && path()}>
                    <JourneyScenarioNav scenario={scenario()!} number={scenarioNo()} total={m().scenarios.length} scenarios={m().scenarios} onScenarioPick={showScenario} onClose={() => openScenario(null)} onScenarioStep={stepScenario} detail={path()!.name}>
                      {/* Walk the lit path here too: the step's screen and the move into it light on the graph. */}
                      <span class="jr-scen-stepper">
                        <button type="button" class="jr-tool jr-tool-icon" disabled={step() <= 1} onClick={() => walkPath(path()!.id, step() - 1)} title="Previous step (←)" data-journey-graph-prev>
                          <ChevronLeft size={13} />
                        </button>
                        <span class="jr-muted tabular-nums jr-scen-of" style={{ "min-width": "13ch" }} data-journey-graph-step={step()}>
                          {step() > path()!.steps.length ? "at the end" : `step ${step()} of ${path()!.steps.length}`}
                        </span>
                        <button type="button" class="jr-tool jr-tool-icon" disabled={step() > path()!.steps.length} onClick={() => walkPath(path()!.id, step() + 1)} title="Next step (→)" data-journey-graph-next>
                          <ChevronRight size={13} />
                        </button>
                      </span>
                    </JourneyScenarioNav>
                  </Show>
                }
              />
            </Show>
            <Show when={mode() === "states"}>
              <JourneyStates map={m()} rootPath={props.rootPath} state={location().jstate ?? null} finding={location().jfind ?? null} onState={selectState} />
            </Show>
            <Show when={mode() === "controls"}>
              <JourneyControls map={m()} state={location().jstate ?? null} finding={location().jfind ?? null} onState={selectState} onFinding={selectFinding} />
            </Show>
            <Show when={mode() === "build"}>
              <JourneyBuild
                map={m()}
                selected={location().jsurf ?? null}
                scenario={scenario()}
                scenarioNo={scenarioNo()}
                onSurface={(id) => selectSurface(id)}
                onScenario={(id, at) => go({ jmode: undefined, jscen: id, jpath: at?.path, jstep: at?.step ? String(at.step) : undefined, ...NONE })}
                onProposal={pickProposal}
              />
            </Show>
            <Show when={mode() === "proposals"}>
              <JourneyProposals
                map={m()}
                onPick={(id) => go({ jprop: id === (proposals().length ? "all" : "today") ? undefined : id, jmode: undefined, ...NONE })}
                onBuild={(id, surface) => go({ jprop: id === (proposals().length ? "all" : "today") ? undefined : id, jmode: "build", ...NONE, jsurf: surface })}
                onScenario={(prop, id, pa) => go({ jprop: prop === "all" ? undefined : prop, jmode: undefined, jscen: id, jpath: pa, jstep: undefined, ...NONE })}
              />
            </Show>
            {/* An open scenario's lanes take the full width: the step's detail sits under its card and a screen opens
                beside it, so the rail stays for the scorecard, the graph and Build. */}
            <Show when={!laneView()}>
              <RightPanel>
              {/* The grip and the rail run the full height beside the view; the host only carries their width. */}
              <div class="jr-rail-host contents" classList={{ "jr-resizing": resizing() }} style={{ "--jr-rail-w": `${railW()}px` }}>
              <div
                class="jr-rail-grip"
                role="separator"
                aria-orientation="vertical"
                aria-label="Rail width"
                aria-valuenow={railW()}
                aria-valuemin={RAIL_MIN}
                aria-valuemax={RAIL_MAX}
                tabIndex={0}
                title="Drag to resize the rail"
                onPointerDown={startResize}
                onKeyDown={nudgeRail}
                onDblClick={() => (setRailW(360), localStorage.removeItem(RAIL_KEY))}
                data-journey-rail-grip
              />
              <Show when={dense()} fallback={<JourneyRail {...railProps(m())} />}>
                <JourneyStatePanel map={m()} rootPath={props.rootPath} state={location().jstate ?? null} finding={location().jfind ?? null} onState={selectState} onFinding={selectFinding} onOpenCite={(f, line) => props.onOpenAt(f, line)} board={mode() === "controls"} />
              </Show>
              </div>
              </RightPanel>
            </Show>
            <Lightbox />
          </div>
        )}
      </Show>
    </div>
  );
}
