import {
  createEffect,
  createMemo,
  createResource,
  createSignal,
  lazy,
  onCleanup,
  onMount,
  Show,
  Suspense,
} from "solid-js";
import * as d3 from "d3";
import { extractFilePath, filterData } from "../utils/dataProcessing";
import { useMetricsStore } from "../utils/metricsStore";
import { addScopeBodyDummyNodes } from "../viz/treemap/utils/tree";
import { resolveNodeByPath } from "../viz/treemap/utils/path";
import TreemapCanvas, {
  type ActivationModifiers,
} from "../viz/treemap/components/TreemapCanvas";
import type { TreemapTile } from "../viz/treemap/utils/hitTest";
import TreemapHeader from "../viz/treemap/components/TreemapHeader";
import TreemapTooltip from "../viz/treemap/components/TreemapTooltip";
import { useTreemapTooltip } from "../viz/treemap/hooks/useTreemapTooltip";
import { atFromTreePath, baseName, folderOf } from "../navigation/location";
import { addAnchorPatch, refsPatch, tracePatch } from "../navigation/nodeActions";
import NodeActionsMenu, { type NodeMenuTarget } from "../navigation/NodeActionsMenu";
import { go, location, replace } from "../navigation/store";
import { fetchCapabilities, landingOff, setLandingOff } from "../viz/capabilities/model";
import { buildMetricsIndex } from "../viz/deps/metrics";
import { linkedPathFor, setHoverFrom } from "../utils/hoverLink";

const DependencyView = lazy(() => import("../viz/deps/DependencyView"));
const ScatterView = lazy(() => import("../viz/scatter/ScatterView"));
const ChangeLensView = lazy(() => import("../changelens/ChangeLensView"));
const CapabilitiesView = lazy(() => import("../viz/capabilities/CapabilitiesView"));

interface TreemapProps {
  data: any;
  currentRoot?: any;
  /** Absolute path of the scan root; the graph is always fetched for it. */
  rootPath: string;
  /** Open a file or scope (by location) in the code viewer. */
  onOpenAt: (at: string, line?: number) => void;
  onZoom?: (node: any) => void;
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

export default function Treemap(props: TreemapProps) {
  let containerRef: HTMLDivElement | undefined;
  const [dimensions, setDimensions] = createSignal({ width: 0, height: 0 });
  const [currentRoot, setCurrentRoot] = createSignal<any>(null);
  const [activeExtensions, setActiveExtensions] = createSignal<string[]>([]);
  const [maxLoc, setMaxLoc] = createSignal<number | undefined>(undefined);
  const [showLegend, setShowLegend] = createSignal(false);
  const [isAltPressed, setIsAltPressed] = createSignal(false);
  const [isIsolateMode, setIsIsolateMode] = createSignal(false);
  const [showMetricPopover, setShowMetricPopover] = createSignal(false);
  const showDependencyGraph = () => location().view === "graph";
  const showScatter = () => location().view === "scatter";
  /** The treemap canvas is covered by another view. */
  const showChanges = () => location().view === "changes";
  const showCapabilities = () => location().view === "capabilities";
  // Until the map's status is known, a URL with no view could still land on Capabilities:
  // hold the treemap canvas (under a second) instead of flashing it and switching away.
  const viewAsked = new URLSearchParams(window.location.search).has("view");
  const deciding = () => !viewAsked && !capMap() && capabilities.state !== "errored" && location().view === "treemap" && !landingOff(props.rootPath);
  const covered = () => showDependencyGraph() || showScatter() || showChanges() || showCapabilities() || deciding();
  // The capabilities map (docs/capabilities/*.yaml), read again with each new scan of the root.
  const [capabilities] = createResource(
    () => (props.data ? { root: props.rootPath, data: props.data } : null),
    ({ root }) => fetchCapabilities(root),
  );
  // Read the value only once it exists: a first read of a resource suspends the boundary above it.
  const capMap = () => (capabilities.state === "ready" || capabilities.state === "refreshing" ? capabilities.latest : undefined);
  const hasCapabilities = () => capMap()?.status === "checked";
  // A repo with a map opens on it, unless the URL already names a view; one without stays on the treemap.
  let landed = false;
  createEffect(() => {
    const map = capMap();
    if (!map || landed) return;
    landed = true;
    const asked = new URLSearchParams(window.location.search).has("view") || landingOff(props.rootPath);
    if (map.status === "checked" && !asked && location().view === "treemap") replace({ view: "capabilities" });
    else if (map.status !== "checked" && location().view === "capabilities") replace({ view: "treemap" });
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
  const { tooltip, show: showTooltip, hide: hideTooltip } = useTreemapTooltip({
    primaryMetricId: primaryMetric,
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
    onCleanup(() => observer.disconnect());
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

  function handleHierarchyClick(node: TreemapTile, event: ActivationModifiers) {
    if (event.altKey) {
      if (node.data.path) toggleExcludedPath(node.data.path);
      return;
    }
    if (event.metaKey || event.ctrlKey || node.data.type === "folder") {
      props.onZoom?.(node.data);
      return;
    }
    if (!props.onFileSelect) return;
    const path = extractFilePath(node.data?.path, node.data?.type);
    if (path) {
      props.onFileSelect(
        path,
        node.data?.start_line,
        node.data?.end_line,
        node.data
      );
    }
  }

  const processedData = createMemo(() => {
    const rootData = currentRoot();
    if (!rootData) return null;
    const filteredData = filterData(rootData, {
      extensions: activeExtensions(),
      maxLoc: maxLoc(),
      excludedPaths: excludedPaths(),
    });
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

    d3
      .treemap()
      .size([width, height])
      .paddingOuter(3)
      .paddingTop(20)
      .paddingInner(1)
      .round(true)
      .tile(d3.treemapBinary)(root);
    return root as d3.HierarchyRectangularNode<any>;
  });

  const layoutNodes = createMemo(() =>
    layoutRoot()
      ?.descendants()
      .filter(
        (node) => node.data?.type !== "function_body" && node.data?.name !== "(body)"
      ) ?? []
  );
  const minNodeRenderSizePx = () => props.minNodeRenderSizePx ?? 4;

  createEffect(() => {
    // Nothing to draw (or the dependency view covers the treemap): release the
    // loading state now instead of waiting for a canvas paint that won't come.
    if (props.data && (!processedData() || covered())) props.onPaint?.();
  });

  return (
    <div class="plc-panel relative flex h-full w-full flex-col overflow-hidden rounded-none">
      <TreemapHeader
        data={props.data}
        activeExtensions={activeExtensions}
        onToggleExtension={toggleExtension}
        onClearExtensions={() => setActiveExtensions([])}
        maxLoc={maxLoc}
        onMaxLocChange={setMaxLoc}
        primaryMetricId={primaryMetric}
        setMetric={setMetric}
        showLegend={showLegend}
        setShowLegend={setShowLegend}
        showMetricPopover={showMetricPopover}
        setShowMetricPopover={setShowMetricPopover}
        view={() => location().view}
        onViewChange={(view) => {
          // Leaving Capabilities on a mapped repo is a choice to keep; coming back undoes it.
          if (hasCapabilities()) setLandingOff(props.rootPath, view !== "capabilities");
          go({ view });
        }}
        hasCapabilities={hasCapabilities}
      />

      <div ref={containerRef} class="relative flex-1 overflow-hidden">
        <Suspense fallback={<div class="p-3 text-[var(--plc-on-subtle)]">Loading dependencies…</div>}>
          <Show when={showDependencyGraph()}>
            <DependencyView
              rootPath={props.rootPath}
              onOpen={props.onOpenAt}
              metricsIndex={metricsIndex()}
              colorMetric={primaryMetric()}
            />
          </Show>
          <Show when={showScatter()}>
            <ScatterView
              data={processedData()}
              scanRoot={props.data}
              rootPath={props.rootPath}
              onFileSelect={(path, start, end, node) => props.onFileSelect?.(path, start, end, node)}
              onZoom={(node) => props.onZoom?.(node)}
            />
          </Show>
          <Show when={showChanges()}>
            <ChangeLensView data={props.data} rootPath={props.rootPath} />
          </Show>
          <Show when={showCapabilities()}>
            <CapabilitiesView map={capMap()} onOpenAt={props.onOpenAt} />
          </Show>
        </Suspense>
        <Show when={!covered() && layoutRoot()}>
          <TreemapCanvas
            nodes={layoutNodes}
            width={() => dimensions().width}
            height={() => dimensions().height}
            minNodeSize={minNodeRenderSizePx}
            metricId={primaryMetric}
            altPressed={isAltPressed}
            isolateMode={isIsolateMode}
            onActivate={handleHierarchyClick}
            onContextMenu={openTileMenu}
            onHover={(event, node) => {
              if (event && node) showTooltip(event, node);
              else hideTooltip();
              setHoverFrom("treemap", node?.data?.path);
            }}
            linkedPath={() => linkedPathFor("treemap")}
            onPaint={() => props.onPaint?.()}
          />
        </Show>
        <Show when={!processedData() && !covered()}>
          <div class="flex h-full items-center justify-center text-[var(--plc-on-subtle)]">
            No files match the selected filters
          </div>
        </Show>
      </div>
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

