import {
  createEffect,
  createMemo,
  createResource,
  createSignal,
  onCleanup,
  onMount,
  Show,
  Suspense,
} from "solid-js";
import type { JSX } from "solid-js";
import * as d3 from "d3";
import { PendingView, Recoverable } from "./feedback/Connection";
import { EmptyState } from "./feedback/States";
import { retryableLazy } from "../utils/retryableLazy";
import { filterData } from "../utils/dataProcessing";
import { useMetricsStore } from "../utils/metricsStore";
import { addScopeBodyDummyNodes } from "../viz/treemap/utils/tree";
import { resolveNodeByPath } from "../viz/treemap/utils/path";
import TreemapCanvas, {
  type ActivationModifiers,
} from "../viz/treemap/components/TreemapCanvas";
import type { TreemapTile } from "../viz/treemap/utils/hitTest";
import TreemapHeader from "../viz/treemap/components/TreemapHeader";
import { setCapabilitiesOffered } from "../navigation/ViewTabs";
import { RightPanel, RightPanelSlot, setViewAreaWidth } from "../viz/rightPanel";
import TreemapTooltip from "../viz/treemap/components/TreemapTooltip";
import { useTreemapTooltip } from "../viz/treemap/hooks/useTreemapTooltip";
import { atFromTreePath, baseName, folderOf, hasInspector, parentAt, treePathFromAt } from "../navigation/location";
import { resolveTreeAt } from "../navigation/resolveTree";
import TreemapInspector from "../viz/treemap/components/TreemapInspector";
import { RailPanel } from "./rail/Rail";
import { addAnchorPatch, refsPatch, tracePatch } from "../navigation/nodeActions";
import NodeActionsMenu, { type NodeMenuTarget } from "../navigation/NodeActionsMenu";
import { go, location, replace } from "../navigation/store";
import { fetchCapabilities, hasMap } from "../viz/capabilities/model";
import { buildMetricsIndex } from "../viz/deps/metrics";
import { linkedPathFor, setHoverFrom } from "../utils/hoverLink";
import { ART, patternVar } from "../viz/treemap/utils/artStyles";
import { buildArtModel } from "../viz/treemap/utils/artModel";
import ArtLegend from "../viz/treemap/components/ArtLegend";
import { MetricPicker } from "./MetricPicker";
import { CutoffLegend } from "../viz/signal/CutoffLegend";
import { useCutoffs } from "../viz/signal/context";
import { useViewEscape } from "../navigation/escape";
import { ScalePicker } from "../viz/signal/ScalePicker";
import { reportSignals, signalCheckOn, signalKey } from "../viz/signal/check";
import { SIGNAL_FILL } from "../viz/signal/cutoffs";
import { activeExtensions, fileFilters, maxLoc, setActiveExtensions, setMaxLoc } from "../viz/treemap/filters";

// Retryable: a view whose code failed to load while the server was away loads again when it is back.
const DependencyView = retryableLazy(() => import("../viz/deps/DependencyView"));
const ScatterView = retryableLazy(() => import("../viz/scatter/ScatterView"));
const ChangeLensView = retryableLazy(() => import("../changelens/ChangeLensView"));
const CapabilitiesView = retryableLazy(() => import("../viz/capabilities/CapabilitiesView"));
const FlowsView = retryableLazy(() => import("../viz/flows/FlowsView"));
const JourneysView = retryableLazy(() => import("../viz/journeys/JourneysView"));
const FindingsView = retryableLazy(() => import("../viz/findings/FindingsView"));

/** One view's own loading and failure: its wait is named, and a failure stays inside it and retries on reconnect. */
function ViewSlot(props: { what: string; match: RegExp; resumes?: boolean; children: JSX.Element }) {
  return (
    <Recoverable name={props.what}>
      <Suspense fallback={<PendingView what={props.what} match={props.match} resumes={props.resumes} />}>{props.children}</Suspense>
    </Recoverable>
  );
}

interface TreemapProps {
  data: any;
  /** The whole scan, before Explorer filters: what Capabilities rolls up, so a filter never changes a capability's numbers. */
  scan?: any;
  currentRoot?: any;
  /** Absolute path of the scan root; the graph is always fetched for it. */
  rootPath: string;
  /** Open a file or scope (by location) in the code viewer. */
  onOpenAt: (at: string, line?: number) => void;
  onZoom?: (node: any) => void;
  /** A click on a tile, a 2x2 point or an inspector row: select it (the inspector shows it; the map stays). */
  onSelectNode: (node: any) => void;
  /** A double-click, ⌘/Ctrl-click or Enter: zoom into it, or open the code of one with nothing inside. */
  onActNode: (node: any) => void;
  onFileSelect?: (
    path: string,
    startLine?: number,
    endLine?: number,
    node?: any
  ) => void;
  minNodeRenderSizePx?: number;
  /**
   * Called once the treemap shows the data: after the canvas paints, or
   * right away when filters leave nothing to draw.
   */
  onPaint?: () => void;
}

/** Below this width the inspector leaves the layout and opens over the map, like the Capabilities rail. */
const NARROW_PX = 980;
/**
 * The 2x2 keeps it in the layout further down: it makes room by moving its member list under the
 * plot, and an overlay would cover that list (or the high-x points) on the click that selects.
 */
const SCATTER_NARROW_PX = 720;

export default function Treemap(props: TreemapProps) {
  let containerRef: HTMLDivElement | undefined;
  let rowRef: HTMLDivElement | undefined;
  const [rowWidth, setRowWidth] = createSignal(1600);
  const [dimensions, setDimensions] = createSignal({ width: 0, height: 0 });
  const [currentRoot, setCurrentRoot] = createSignal<any>(null);
  // The filters outlive this component (App reads them for the cutoffs); a new treemap starts unfiltered.
  onCleanup(() => {
    setActiveExtensions([]);
    setMaxLoc(undefined);
  });
  const [isAltPressed, setIsAltPressed] = createSignal(false);
  const [isIsolateMode, setIsIsolateMode] = createSignal(false);
  const showDependencyGraph = () => location().view === "graph";
  const showScatter = () => location().view === "scatter";
  /** The treemap canvas is covered by another view. */
  const showChanges = () => location().view === "changes";
  const showCapabilities = () => location().view === "capabilities";
  const showFlows = () => location().view === "flows";
  const showJourneys = () => location().view === "journeys";
  const showFindings = () => location().view === "findings";
  // Until the map's status is known, a repo that has a map could still land on Capabilities: hold the
  // treemap canvas (seconds, after a first scan) instead of flashing it and switching away.
  const deciding = () => !location().pinned && !noMap() && !capMap() && capabilities.state !== "errored" && location().view === "treemap";
  const covered = () => showDependencyGraph() || showScatter() || showChanges() || showCapabilities() || showFlows() || showJourneys() || showFindings() || deciding();
  // The capabilities map (docs/capabilities/*.yaml), read again with each new scan of the root.
  // Keyed on the root, not the filtered tree: an Explorer filter that matches nothing must not stall it.
  const [capabilities, { refetch: refetchCapabilities }] = createResource(
    () => props.rootPath || null,
    (root) => fetchCapabilities(root),
  );
  const [present] = createResource(() => props.rootPath || null, hasMap);
  const noMap = () => present.state === "ready" && present() === false;
  // Read the value only once it exists: a first read of a resource suspends the boundary above it.
  const capMap = () => (capabilities.state === "ready" || capabilities.state === "refreshing" ? capabilities.latest : undefined);
  // A repo with no map still gets the switch: the view then says how to start one.
  // The Capabilities tab is offered once the map was read: a map, or none yet (its view says how to start one).
  createEffect(() => setCapabilitiesOffered(capMap()?.status === "checked" || capMap()?.status === "no-map"));
  // A repo with a map opens on it, unless the URL already names a view; one without stays on the treemap.
  let landedFor = "";
  createEffect(() => {
    const map = capMap();
    if (!map || landedFor === props.rootPath) return;
    landedFor = props.rootPath;
    if (map.status === "checked" && !location().pinned && location().view === "treemap") replace({ view: "capabilities" });
  });
  const [menu, setMenu] = createSignal<NodeMenuTarget | null>(null);

  const openTileMenu = (event: MouseEvent, tile: TreemapTile) => {
    const at = tile.data?.path ? atFromTreePath(tile.data.path, props.rootPath) : null;
    if (at === null) return;
    hideTooltip();
    const type = tile.data?.type;
    setMenu({
      x: event.clientX,
      y: event.clientY,
      at,
      kind: type === "folder" ? "folder" : type === "file" ? "file" : "symbol",
      title: at || baseName(props.rootPath),
      currentAt: location().at,
      current: location(),
      line: typeof tile.data?.start_line === "number" && tile.data.start_line > 0 ? tile.data.start_line : undefined,
    });
  };
  const {
    metric: primaryMetric,
    setMetric,
    toggleExcludedPath,
    excludedPaths,
  } = useMetricsStore();
  // absPath → treemap node for the dependency graph's LOC and colors; once per scan.
  const metricsIndex = createMemo(() => buildMetricsIndex(props.data));
  const cutoffs = useCutoffs();
  const { tooltip, show: showTooltip, hide: hideTooltip } = useTreemapTooltip({
    primaryMetricId: primaryMetric,
    cutoffs,
  });

  onMount(() => {
    const resetModifiers = () => {
      setIsIsolateMode(false);
      setIsAltPressed(false);
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Meta" || event.key === "Control") setIsIsolateMode(true);
      if (event.key === "Alt") setIsAltPressed(true);
    };
    const handleKeyUp = (event: KeyboardEvent) => {
      if (event.key === "Meta" || event.key === "Control") setIsIsolateMode(false);
      if (event.key === "Alt") setIsAltPressed(false);
    };
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("keyup", handleKeyUp);
    window.addEventListener("blur", resetModifiers);
    onCleanup(() => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("keyup", handleKeyUp);
      window.removeEventListener("blur", resetModifiers);
    });
  });

  onMount(() => {
    if (!containerRef) return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[entries.length - 1];
      if (!entry) return;
      setDimensions({
        width: entry.contentRect.width,
        height: entry.contentRect.height,
      });
    });
    observer.observe(containerRef);
    const rowObserver = new ResizeObserver(() => {
      if (!rowRef) return;
      setRowWidth(rowRef.clientWidth);
      setViewAreaWidth(rowRef.clientWidth);
    });
    if (rowRef) rowObserver.observe(rowRef);
    onCleanup(() => {
      observer.disconnect();
      rowObserver.disconnect();
    });
  });

  createEffect(() => {
    const dataRoot = props.data;
    const requestedRoot = props.currentRoot;
    if (!dataRoot) {
      setCurrentRoot(null);
      return;
    }
    const resolved = requestedRoot ? resolveNodeByPath(dataRoot, requestedRoot.path) : null;
    setCurrentRoot(resolved?.node ?? dataRoot);
  });

  const toggleExtension = (extension: string) => {
    setActiveExtensions((current) =>
      current.includes(extension)
        ? current.filter((item) => item !== extension)
        : [...current, extension]
    );
  };

  /** A click selects, ⌘/Ctrl-click opens a file's code (a folder zooms, like a double-click), Alt-click hides the tile. */
  function handlePick(node: TreemapTile, event: ActivationModifiers) {
    if (event.altKey) {
      if (node.data.path) toggleExcludedPath(node.data.path);
      return;
    }
    if (event.metaKey || event.ctrlKey) {
      const d = node.data;
      if (d.type === "folder") props.onActNode(d);
      else props.onOpenAt(atFromTreePath(String(d.path), props.rootPath) ?? "", d.start_line > 0 ? d.start_line : undefined);
    } else props.onSelectNode(node.data);
  }

  /** The selected node, or the zoomed one when nothing (or nothing that still exists) is selected. */
  const inspected = createMemo(() => {
    const sel = location().sel;
    const root = currentRoot();
    if (sel === undefined || !props.data) return { node: root, zoomed: true };
    const r = resolveTreeAt(props.data, props.rootPath, sel);
    return r.match === "exact" ? { node: r.node, zoomed: false } : { node: root, zoomed: true };
  });
  const selectedPath = () => {
    const sel = location().sel;
    return sel === undefined ? null : treePathFromAt(sel, props.rootPath);
  };
  const narrow = () => rowWidth() < (showScatter() ? SCATTER_NARROW_PX : NARROW_PX);
  /** The view on screen is the treemap or the 2x2: it selects into the inspector. */
  const inspects = () => showScatter() || !covered();
  const inspectorOpen = () => inspects() && (!narrow() || location().sel !== undefined);

  useViewEscape(() => {
    const loc = location();
    if (!inspects() || !hasInspector(loc.view)) return;
    if (loc.sel !== undefined) replace({ sel: undefined });
    else if (loc.at) go({ at: parentAt(loc.at) ?? "" });
  });

  const processedData = createMemo(() => {
    const rootData = currentRoot();
    if (!rootData) return null;
    const filteredData = filterData(rootData, { ...fileFilters(rootData), excludedPaths: excludedPaths() });
    return filteredData ? addScopeBodyDummyNodes(filteredData) : null;
  });

  const layoutRoot = createMemo(() => {
    const data = processedData();
    const { width, height } = dimensions();
    if (!data || width === 0 || height === 0) return null;

    const root = d3
      .hierarchy(data)
      .sum((node: any) => {
        if (!node?.metrics) return 0;
        return node.children?.length ? 0 : node.metrics.loc || 0;
      })
      .sort((a, b) => {
        const aBody = a.data?.type === "function_body" || a.data?.name === "(body)";
        const bBody = b.data?.type === "function_body" || b.data?.name === "(body)";
        if (aBody !== bBody) return aBody ? 1 : -1;
        return (b.value || 0) - (a.value || 0);
      });

    const art = ART;
    const layout = d3.treemap().size([width, height]).round(true).tile(d3.treemapBinary);
    const node = (n: unknown) => n as d3.HierarchyRectangularNode<any>;
    layout
      .paddingInner((n) => art.inner(node(n)))
      .paddingRight((n) => art.outer(node(n)))
      .paddingBottom((n) => art.outer(node(n)))
      .paddingLeft((n) => art.outer(node(n)))
      .paddingTop((n) => art.outer(node(n)) + art.band(node(n)));
    layout(root);
    return root as d3.HierarchyRectangularNode<any>;
  });

  const layoutNodes = createMemo(() =>
    layoutRoot()
      ?.descendants()
      .filter(
        (node) => node.data?.type !== "function_body" && node.data?.name !== "(body)"
      ) ?? []
  );
  // Art styles: each file's fill and pattern, and the legend's numbers, worked out once.
  const artModel = createMemo(() => buildArtModel(layoutNodes(), primaryMetric(), patternVar(), cutoffs()));
  if (signalCheckOn) {
    createEffect(() => {
      const map = new Map<string, string>();
      for (const [node, tile] of artModel().tiles) {
        const path = node.ancestors().reverse().map((a) => signalKey(a.data)).join("/");
        map.set(path, tile.fill === SIGNAL_FILL.red || tile.fill === SIGNAL_FILL.yellow ? tile.fill : "");
      }
      reportSignals("treemap", map);
    });
  }
  const minNodeRenderSizePx = () => props.minNodeRenderSizePx ?? 4;

  createEffect(() => {
    // Nothing to draw (or the dependency view covers the treemap): release the
    // loading state now instead of waiting for a canvas paint that won't come.
    if (props.data && (!processedData() || covered())) props.onPaint?.();
  });

  return (
    // The view area: the view column (toolbar, key, canvas), then the active view's right panel, which
    // runs the full height. `rowRef` measures both, so docking the panel never makes the view narrow.
    <div ref={rowRef} class="plc-panel relative flex h-full w-full overflow-hidden rounded-none">
    <div class="relative flex min-w-0 flex-1 flex-col">
      <TreemapHeader
        data={props.data}
        activeExtensions={activeExtensions}
        onToggleExtension={toggleExtension}
        onClearExtensions={() => setActiveExtensions([])}
        maxLoc={maxLoc}
        onMaxLocChange={setMaxLoc}
        view={() => location().view}
        rootPath={props.rootPath}
      />
      {/* The color key and its pickers, at the top of every view that colors by the metric. */}
      <Show when={!covered() && layoutRoot()}>
        <ArtLegend model={artModel()} metricId={primaryMetric()} onMetricChange={setMetric} />
      </Show>
      <Show when={showDependencyGraph()}>
        <div class="flex min-h-9 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-[var(--plc-border)] bg-[var(--plc-surface)] px-2 py-1" data-graph-legend>
          <MetricPicker prefix="Color" placement="bottom-start" selected={primaryMetric()} onChange={setMetric} class="max-w-[220px]" />
          <ScalePicker />
          <CutoffLegend untitled thresholds />
        </div>
      </Show>

      {/* The canvas, and the inspector laid over it on a narrow view; wide, the inspector docks in the right panel. */}
      <div class="relative flex min-h-0 flex-1">
      <div ref={containerRef} class="relative min-w-0 flex-1 overflow-hidden" data-treemap-canvas>
          <Show when={showDependencyGraph()}>
            <ViewSlot what="Graph" match={/^\/api\/analysis\//}>
            <DependencyView
              rootPath={props.rootPath}
              onOpen={props.onOpenAt}
              metricsIndex={metricsIndex()}
              colorMetric={primaryMetric()}
            />
            </ViewSlot>
          </Show>
          <Show when={showScatter()}>
            <ViewSlot what="2×2" match={/^\/api\/analysis\//}>
            <ScatterView
              data={processedData()}
              scanRoot={props.data}
              rootPath={props.rootPath}
              selectedPath={selectedPath()}
              onSelectNode={props.onSelectNode}
              onActNode={props.onActNode}
              onFileSelect={(path, start, end, node) => props.onFileSelect?.(path, start, end, node)}
              onZoom={(node) => props.onZoom?.(node)}
            />
            </ViewSlot>
          </Show>
          <Show when={showChanges()}>
            <ViewSlot what="Changes" match={/^\/api\/(changelens|files\/commits)/}>
            <ChangeLensView data={props.data} rootPath={props.rootPath} />
            </ViewSlot>
          </Show>
          <Show when={showCapabilities()}>
            <ViewSlot what="Capabilities" match={/^\/api\/capabilities/}>
            <CapabilitiesView map={capMap()} scan={props.scan ?? props.data} onOpenAt={props.onOpenAt} onMapChanged={() => void refetchCapabilities()} />
            </ViewSlot>
          </Show>
          <Show when={showFlows()}>
            <ViewSlot what="Flows" match={/^\/api\/dataflow/}>
            <FlowsView rootPath={props.rootPath} onOpenAt={props.onOpenAt} />
            </ViewSlot>
          </Show>
          <Show when={showJourneys()}>
            {/* Journeys shares its list and map fetches (model.ts), so leaving and coming back resumes the same wait. */}
            <ViewSlot what="Journeys" match={/^\/api\/journeys(\/map)?$/} resumes>
            <JourneysView rootPath={props.rootPath} onOpenAt={props.onOpenAt} />
            </ViewSlot>
          </Show>
          <Show when={showFindings()}>
            <ViewSlot what="Findings" match={/^\/api\/scans\/[^/]+\/findings\/rows$/}>
            <FindingsView rootPath={props.rootPath} onOpenAt={props.onOpenAt} />
            </ViewSlot>
          </Show>
        <Show when={!covered() && layoutRoot()}>
          <TreemapCanvas
            nodes={layoutNodes}
            width={() => dimensions().width}
            height={() => dimensions().height}
            minNodeSize={minNodeRenderSizePx}
            metricId={primaryMetric}
            altPressed={isAltPressed}
            isolateMode={isIsolateMode}
            onPick={handlePick}
            onAct={(node) => props.onActNode(node.data)}
            selectedPath={selectedPath}
            onContextMenu={openTileMenu}
            onHover={(event, node) => {
              if (event && node) showTooltip(event, node);
              else hideTooltip();
              setHoverFrom("treemap", node?.data?.path);
            }}
            linkedPath={() => linkedPathFor("treemap")}
            artModel={artModel}
            onPaint={() => props.onPaint?.()}
          />
        </Show>
        <Show when={deciding()}>
          <div class="flex h-full items-center justify-center text-[var(--plc-on-subtle)]">Reading the capabilities map…</div>
        </Show>
        {/* Over the canvas, which stays mounted: its "painted" signal must still fire. */}
        <Show when={!covered() && (props.scan ?? props.data)?.ignored}>
          {(ignored) => (
            <div class="absolute inset-0 bg-[var(--plc-surface)] [overflow-wrap:anywhere]" data-ignored-root>
              <EmptyState
                title="Git ignores this folder"
                description={<>No file was scanned. Git ignores <code>{ignored().folder}</code>: the pattern <code>{ignored().pattern}</code> in <code>{ignored().source}</code>.</>}
              />
            </div>
          )}
        </Show>
        <Show when={!processedData() && !covered() && !(props.scan ?? props.data)?.ignored}>
          <div class="flex h-full items-center justify-center text-[var(--plc-on-subtle)]">
            No files match the selected filters
          </div>
        </Show>
      </div>
      <Show when={inspectorOpen() && inspected().node}>
        <RightPanel inline={narrow()}>
        <RailPanel
          over={narrow()}
          close={location().sel !== undefined ? { label: "Clear the selection", onClick: () => replace({ sel: undefined }) } : undefined}
          data-treemap-inspector=""
        >
          <TreemapInspector
            node={inspected().node}
            zoomed={inspected().zoomed}
            rootPath={props.rootPath}
            metricId={primaryMetric()}
            capMap={capMap()}
            onSelect={props.onSelectNode}
            onAct={props.onActNode}
            onOpenAt={props.onOpenAt}
          />
        </RailPanel>
        </RightPanel>
      </Show>
      </div>
    </div>
      <RightPanelSlot />
      <TreemapTooltip model={tooltip} />
      <Show when={menu()}>
        {(m) => (
          <NodeActionsMenu
            target={m()}
            onClose={() => setMenu(null)}
            onAction={(id) => {
              const at = m().at;
              if (id === "focus") go({ at });
              else if (id === "open") props.onOpenAt(at);
              else if (id === "traceTo" || id === "traceFrom") go(tracePatch({ at, line: m().line }, id));
              else if (id === "refs") go(refsPatch({ at }));
              else if (id === "traceAdd") {
                const patch = addAnchorPatch({ at, line: m().line }, location());
                if (patch) go(patch);
              } else go({ at: folderOf(at) });
            }}
          />
        )}
      </Show>
    </div>
  );
}

