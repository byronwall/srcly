import {
  createMemo,
  createSignal,
  onCleanup,
  onMount,
  Show,
  createEffect,
  lazy,
  untrack,
} from "solid-js";
import { GitCompare } from "lucide-solid";
import Toast from "./components/Toast";

import Explorer from "./components/Explorer";
import { DialogHeader, DialogShell } from "./components/dialog/DialogShell";
import { ScanProgress } from "./components/feedback/ScanProgress";
import { EmptyState, ErrorState, LoadingState } from "./components/feedback/States";
import FilePicker from "./components/FilePicker";
import Treemap from "./components/Treemap";
import { Button } from "./components/ui/Button";
import { extractFilePath, filterData, filterTree, findScopeForSymbol, findTreeNodeByPath } from "./utils/dataProcessing";
import { fileFilters } from "./viz/treemap/filters";
import { colorScale } from "./state/colorScale";
import { describeResult, formatCount } from "./utils/scanProgress";
import { MetricsStoreProvider, metricDef, useMetricsStore } from "./utils/metricsStore";
import { atFromTreePath, encodeCode, hasInspector, isDataFlow, isExternal, normalizeScopeName, parseCode, splitAt, treePathFromAt, type Location } from "./navigation/location";
import { resolveTreeAt } from "./navigation/resolveTree";
import { go, history, location, replace } from "./navigation/store";
import { scanStore } from "./state/scanStore";
import HistoryMenu from "./navigation/HistoryMenu";
import { RepoMenu } from "./navigation/LocationBar";
import ViewTabs from "./navigation/ViewTabs";
import { enterCompare, readCompareParam } from "./compare/api";
import { useSidebarLayout } from "./hooks/useSidebarLayout";
import { SidebarRail } from "./components/SidebarRail";
import { canZoom } from "./viz/treemap/components/TreemapInspector";
import { scopeDisplayName } from "./utils/explorerScope";
import { rememberPath } from "./utils/recentPaths";
import { retryableLazy } from "./utils/retryableLazy";
import { ConnectionStatus, OpeningNote, Recoverable } from "./components/feedback/Connection";
import { buildCutoffs, cutoffsInView, keyScan, SIGNAL_FILL } from "./viz/signal/cutoffs";
import { flattenExplorerTree } from "./utils/explorerTree";
import { CutoffsProvider } from "./viz/signal/context";
import { reportSignals, signalCheckOn, signalKey } from "./viz/signal/check";
import { metricCellColor } from "./utils/explorerColumns";

// Retryable: a code viewer that failed to load while the server was away loads again when it is back.
const CodeModal = retryableLazy(() => import("./components/CodeModal/CodeModal.tsx"));
const NO_TREE_VIEWS = new Set(["journeys", "capabilities", "flows"]);
const CompareApp = lazy(() => import("./compare/CompareApp.tsx"));

// Stop waiting for the first treemap paint after this long (a hidden tab
// gets no animation frames), so the loading state can never get stuck.
const FIRST_PAINT_TIMEOUT_MS = 15_000;
/** Below this window width, Data flow folds the file tree: tree, graph and inspector don't fit side by side. */
const FLOW_NARROW_WIDTH = 1100;

type AnalysisContext = {
  rootPath: string;
  fileCount: number;
  folderCount: number;
  repoRootPath?: string;
  repoFileCount?: number;
  repoFolderCount?: number;
};

// Helper to find nodes in the tree
function findNodes(
  root: any,
  filePath: string | null,
  lineRange: { start: number; end: number } | null
): { fileNode: any; scopeNode: any } {
  let fileNode: any = null;
  let scopeNode: any = null;

  if (!root || !filePath) return { fileNode, scopeNode };

  const visit = (node: any) => {
    if (fileNode && scopeNode) return; // Found both

    // Check if this is the file
    // The path in `node.path` might be absolute or relative, but `filePath` from selection usually matches it
    // or we might need to be more fuzzy. For now assuming exact or endsWith match if consistent.
    if (!fileNode && node.type === "file" && node.path === filePath) {
      fileNode = node;
    }

    // Check if this is a scope within the file
    if (
      lineRange &&
      fileNode &&
      node.path === filePath &&
      node.start_line === lineRange.start &&
      node.end_line === lineRange.end
    ) {
      scopeNode = node;
    }

    // Also checking children for scope if we already found the file
    // Scopes are children of the file node
    if (node.children) {
      // If we found the file, we only need to look inside it for the scope
      if (fileNode && !scopeNode && node === fileNode) {
        const findScope = (n: any) => {
          if (
            n.start_line === lineRange?.start &&
            n.end_line === lineRange?.end
          ) {
            scopeNode = n;
            return;
          }
          if (n.children) n.children.forEach(findScope);
        };
        node.children.forEach(findScope);
      } else {
        node.children.forEach(visit);
      }
    }
  };

  visit(root);
  return { fileNode, scopeNode };
}

function AnalyzeTarget(props: {
  label: string;
  path: string;
  files: number;
  folders: number;
  primary?: boolean;
  onAnalyze: () => void;
}) {
  return (
    <div class="plc-panel flex items-center gap-4 border p-3">
      <div class="min-w-0 flex-1">
        <div class="plc-label-sm text-[var(--plc-on-subtle)]">{props.label}</div>
        <p class="plc-data-md mt-1 break-all text-[var(--plc-on-surface)]">{props.path}</p>
        <p class="mt-1 text-xs text-[var(--plc-on-subtle)]">
          About {formatCount(props.files)} files in {formatCount(props.folders)} folders
        </p>
      </div>
      <Button
        variant={props.primary ? "primary" : "default"}
        size="md"
        class="shrink-0"
        onClick={() => props.onAnalyze()}
      >
        Analyze
      </Button>
    </div>
  );
}

// Temporary wrapper to allow passing additional props to FilePicker
const FilePickerWithExternal = FilePicker as any;

/** "Opening x…" while the code viewer's own code is still on its way. Mounted again on each retry. */
function CodeViewerOpening(props: { what: string }) {
  const [ready, setReady] = createSignal(false);
  CodeModal.preload().then(() => setReady(true), () => {});
  return (
    <Show when={!ready()}>
      <OpeningNote what={props.what} />
    </Show>
  );
}

function App() {
  // ?compare=<base>..<head> switches to PR compare mode. The normal view stays
  // mounted (hidden) underneath, so its scan and place survive the round trip.
  const [comparing, setComparing] = createSignal(readCompareParam() !== null);
  const sync = () => setComparing(readCompareParam() !== null);
  onMount(() => window.addEventListener("popstate", sync));
  onCleanup(() => window.removeEventListener("popstate", sync));
  return (
    <MetricsStoreProvider>
      <div class={comparing() ? "hidden" : "contents"}>
        <AppContent active={!comparing()} />
      </div>
      <Show when={comparing()}>
        <CompareApp />
      </Show>
    </MetricsStoreProvider>
  );
}

function AppContent(props: { active: boolean }) {
  const {
    data: visualizationData,
    loading,
    error,
    setError,
    scan,
    cancelling,
    clientStage,
    scannedPath,
  } = scanStore;
  const [toastMessage, setToastMessage] = createSignal<string>("");
  const [toastType, setToastType] = createSignal<"success" | "error">(
    "success"
  );
  const [showToast, setShowToast] = createSignal(false);
  const [analysisContext, setAnalysisContext] =
    createSignal<AnalysisContext | null>(null);
  const [contextLoading, setContextLoading] = createSignal(false);
  const [filterQuery, setFilterQuery] = createSignal("");
  const { excludedPaths, metric: colorMetric } = useMetricsStore();
  const sidebar = useSidebarLayout();
  // The file tree folds to its rail where it does not drive the view: Journeys, Capabilities and Flows have their own
  // lists and never follow a tree selection, and data flow needs its width on a narrow window. Not remembered: the
  // rail or `[` opens it for this visit, and the tree views reopen it.
  sidebar.autoCollapse(
    () =>
      NO_TREE_VIEWS.has(location().view) ||
      (location().view === "graph" && isDataFlow(location()) && sidebar.windowWidth() < FLOW_NARROW_WIDTH),
  );
  const [analysisPath, setAnalysisPath] = createSignal(location().repo);
  let resolveTreemapPaint: (() => void) | null = null;
  let pendingNotice: string | null = null;

  // A URL change can precede the scan effect. Never apply the new location to the old tree.
  const scanOwnsLocation = () => !location().repo || location().repo === scannedPath();

  // The scan root's absolute path; locations are relative to it.
  const rootPath = () => visualizationData()?.path ?? "";
  // Where the treemap is zoomed, read from the location.
  const resolved = createMemo(() => {
    const data = scanOwnsLocation() ? visualizationData() : null;
    return data ? resolveTreeAt(data, rootPath(), location().at) : null;
  });
  const currentRoot = () => resolved()?.node ?? null;

  /** An error notice. While a scan is loading, its "Analyzed …" toast would hide it, so it waits. */
  const tell = (message: string) => {
    if (loading()) pendingNotice = message;
    else notify(message, "error");
  };

  // A link can name places the scan no longer has. The zoom, the selection and the code are checked together, so they
  // are corrected in one step and one notice names what is gone:
  // - the zoom shows the nearest ancestor. Only the treemap corrects it: the graph has places the scan lacks (packages,
  //   skipped files, constants), and the treemap shows a constant's file without a notice.
  // - the selection clears unless it is exactly there: the inspector shows nothing else.
  // - the code shows its whole file. A file the scan skipped still opens.
  createEffect(() => {
    const { at, sel, code, view } = location();
    const data = scanOwnsLocation() ? visualizationData() : null;
    if (!data) return;
    const find = (place: string) => resolveTreeAt(data, rootPath(), place);
    const fix: Partial<Location> = {};
    const gone = new Map<string, string[]>();
    const lost = (place: string, shown: string) => gone.set(place, [...(gone.get(place) ?? []), shown]);

    const zoom = view === "treemap" ? find(at) : null;
    if (zoom?.match === "missing") {
      // A new zoom drops the other two unless they are passed on. The code stays while its file is on screen.
      Object.assign(fix, { at: zoom.at, sel, code: splitAt(zoom.at).file === splitAt(at).file ? code : undefined });
      lost(at, `showing ${zoom.at || "the root"}`);
    }
    if (sel && hasInspector(view) && find(sel).match !== "exact") {
      fix.sel = undefined;
      lost(sel, "nothing is selected");
    }
    const codeAt = code && !("code" in fix && !fix.code) ? parseCode(code).at : "";
    if (splitAt(codeAt).scopes.length && ["missing", "file"].includes(find(codeAt).match)) {
      fix.code = splitAt(codeAt).file;
      lost(codeAt, "the code is the whole file");
    }
    if (!gone.size) return;
    replace(fix);
    tell([...gone].map(([place, shown]) => `${place} isn't in this scan; ${shown.join(", ")}`).join(". "));
  });

  const zoomTo = (node: any) => {
    const at = node?.path ? atFromTreePath(node.path, rootPath()) : null;
    if (at !== null) go({ at });
  };

  // One click model for the treemap, the 2x2 and the file tree (and the Capabilities view): a click selects
  // and the inspector shows it; a double-click or ⌘/Ctrl-click acts on it.
  const selectNode = (node: any) => {
    const at = node?.path ? atFromTreePath(node.path, rootPath()) : null;
    if (at === null) return;
    // Other views have no inspector: a click there still focuses (graph) or opens, as before.
    if (!hasInspector(location().view)) return node.type === "folder" ? go({ at }) : openAt(at);
    replace({ sel: at === location().at ? undefined : at });
  };
  /** Zoom into a node with something inside; open the code of one without. */
  const actNode = (node: any) => {
    const at = node?.path ? atFromTreePath(node.path, rootPath()) : null;
    if (at === null) return;
    if (node.type === "folder" || canZoom(node)) go({ at });
    else openAt(at);
  };

  onMount(async () => {
    setContextLoading(true);
    try {
      const res = await fetch("/api/analysis/context");
      if (res.ok) {
        const data = await res.json();
        setAnalysisContext({
          rootPath: data.root_path ?? data.rootPath ?? "",
          fileCount: data.file_count ?? data.fileCount ?? 0,
          folderCount: data.folder_count ?? data.folderCount ?? 0,
          repoRootPath: data.repo_root_path ?? data.repoRootPath ?? "",
          repoFileCount: data.repo_file_count ?? data.repoFileCount ?? 0,
          repoFolderCount: data.repo_folder_count ?? data.repoFolderCount ?? 0,
        });
      }
    } catch (err) {
      console.error("Failed to load analysis context", err);
    } finally {
      setContextLoading(false);
    }
  });

  const notify = (message: string, type: "success" | "error") => {
    setToastMessage(message);
    setToastType(type);
    setShowToast(false);
    queueMicrotask(() => setShowToast(true));
  };

  const waitForTreemapPaint = () =>
    new Promise<void>((resolve) => {
      const timer = setTimeout(done, FIRST_PAINT_TIMEOUT_MS);
      function done() {
        clearTimeout(timer);
        if (resolveTreemapPaint === done) resolveTreemapPaint = null;
        resolve();
      }
      resolveTreemapPaint = done;
    });

  const analyze = (path: string, options: { force?: boolean } = {}) => {
    pendingNotice = null;
    rememberPath(path);
    setAnalysisPath(path);
    void scanStore.start(path, {
      ...options,
      displayPath: analysisContext()?.rootPath,
      waitForPaint: waitForTreemapPaint,
      onComplete: (snapshot) => {
        const skipped =
          snapshot.files_failed > 0
            ? ` (${formatCount(snapshot.files_failed)} skipped)`
            : "";
        if (pendingNotice) notify(pendingNotice, "error");
        // A saved analysis just shows; only a new scan, or one with gaps, has news.
        else if (!snapshot.cached || skipped) notify(`Analyzed ${describeResult(snapshot)}${skipped}`, "success");
        pendingNotice = null;
      },
    });
  };

  // The repo in the URL drives what is analyzed: refresh, a pasted link, or
  // Back across repos all land here. The server's analysis cache makes a
  // revisit fast. A URL with no repo keeps whatever is loaded.
  createEffect(() => {
    const repo = location().repo;
    if (!props.active || !repo || repo === untrack(scannedPath)) return;
    untrack(() => analyze(repo));
  });

  /** A codebase chosen in the picker or on the landing page. */
  const handleFileSelect = (path: string) => {
    const target = path.trim() || analysisContext()?.rootPath || "";
    if (!target) return analyze("");
    if (target === location().repo) return analyze(target);
    // A different codebase starts at its root. A URL that had a place but no
    // repo yet (an old link) keeps that place.
    const here = location();
    go(here.repo ? {
      repo: target,
      at: "",
      open: undefined,
      flow: isDataFlow(here) ? "" : undefined,
      anchor: undefined,
      field: undefined,
      dest: undefined,
      lens: undefined,
      dir: undefined,
      model: undefined,
      depth: undefined,
      links: undefined,
      code: undefined,
    } : { repo: target, code: undefined });
  };

  const handleCancelScan = () => scanStore.cancel();

  /** The code view's place is the URL's `code`: opening it adds a Back step, and Back closes it. */
  const openCode = (at: string, line?: number) => go({ code: encodeCode(at, line) });

  /** A file or scope by its scan-tree path (the explorer, the treemap, the 2×2 view). */
  const handleFileFromTreemap = (path: string, startLine?: number, _endLine?: number, node?: any) => {
    const scope = node?.path && node.type !== "file" ? atFromTreePath(node.path, rootPath()) : null;
    if (scope) return openCode(scope);
    const at = atFromTreePath(path, rootPath());
    if (at) openCode(at, startLine);
  };

  /**
   * Open a location in the code viewer: a scope opens on its lines with its
   * metrics, a graph symbol on the matching scope, a file whole. Folders and
   * packages have no code. A file the scan skipped still opens, without metrics.
   */
  const openAt = (at: string, line?: number) => {
    if (!at || isExternal(at)) return;
    const data = visualizationData();
    const r = data ? resolveTreeAt(data, rootPath(), at) : null;
    let node = r && r.match !== "missing" ? r.node : null;
    if (node?.type === "folder") return;
    // A graph symbol also carries its line: use it to pick among duplicate
    // names, and to land on the symbol when its name matches no scope.
    const { file: symbolFile, scopes } = splitAt(at);
    if (node && (r?.match === "scope" || r?.match === "file") && scopes.length === 1 && typeof line === "number") {
      const fileNode = node.type === "file" ? node : findTreeNodeByPath(data, treePathFromAt(symbolFile, rootPath()));
      const byLine = findScopeForSymbol(fileNode, scopes[0], line);
      if (byLine && (node.type === "file" || normalizeScopeName(String(byLine.name ?? "")) === normalizeScopeName(scopes[0]))) {
        node = byLine;
      } else if (node.type === "file") {
        return openCode(symbolFile, line);
      }
    }
    if (!node) return openCode(symbolFile);
    const nodeAt = atFromTreePath(node.path, rootPath());
    if (nodeAt === null) return;
    // A file location with a line (Data flow mode's boxes) lands on that line.
    if (node.type === "file" && scopes.length === 0) openCode(nodeAt, line);
    else openCode(nodeAt);
  };

  /** What the code view shows, read from the URL's `code`: a scope on its lines, a file whole or on a line. */
  const codeView = createMemo(() => {
    const code = location().code;
    if (!code || !scanOwnsLocation()) return null;
    const { at, line } = parseCode(code);
    const data = visualizationData();
    const r = data ? resolveTreeAt(data, rootPath(), at) : null;
    const node = r && r.match !== "missing" && r.match !== "external" ? r.node : null;
    const filePath = treePathFromAt(splitAt(at).file, rootPath());
    const range = line ? { start: line, end: line } : null;
    if (!node) return { filePath, range, ...findNodes(data, filePath, range) };
    const file = extractFilePath(node.path, node.type) ?? filePath;
    if (node.type !== "file") {
      const { fileNode } = findNodes(data, file, null);
      return { filePath: file, range: { start: node.start_line, end: node.end_line }, fileNode, scopeNode: node };
    }
    if (range) return { filePath: file, range, ...findNodes(data, file, range) };
    return { filePath: file, range, fileNode: node, scopeNode: node };
  });

  const processedData = createMemo(() => {
    const data = visualizationData();
    // Every node gets its scan key once, before any copy is made of it.
    if (data) keyScan(data);
    return data ? filterTree(data, filterQuery(), excludedPaths()) : null;
  });

  const explorerRoot = createMemo(() => {
    const root = processedData();
    if (!root) return null;
    const selectedPath = currentRoot()?.path;
    return selectedPath ? findTreeNodeByPath(root, selectedPath) ?? root : root;
  });

  // One set of color cutoffs, ranked over the whole repo or over the view (the Scale picker): every
  // surface asks it, so a file has one color everywhere. The treemap's own filters (extensions, LOC
  // cap) count in both; a text filter or a hidden tile changes only the view.
  const drawnIn = (root: any) => (root ? filterData(root, { ...fileFilters(root), excludedPaths: [] }) : null);
  const repoCutoffs = createMemo(() => {
    const data = visualizationData();
    if (colorScale() !== "repo" || !data) return null;
    keyScan(data);
    return buildCutoffs(drawnIn(data), colorMetric());
  });
  const cutoffs = createMemo(() => {
    const view = drawnIn(explorerRoot());
    const repo = repoCutoffs();
    return repo ? cutoffsInView(repo, view) : buildCutoffs(view, colorMetric());
  });
  if (signalCheckOn) {
    createEffect(() => {
      const def = metricDef(colorMetric());
      const c = cutoffs();
      const map = new Map<string, string>();
      const walk = (node: any, path: string) => {
        if (def) map.set(path, metricCellColor(def, node, c) ?? "");
        for (const child of node.children ?? []) walk(child, `${path}/${signalKey(child)}`);
      };
      const root = explorerRoot();
      if (root) walk(root, signalKey(root));
      // Rows the scan lacks: each folded group of same-named siblings must show its worst member.
      const rows = flattenExplorerTree(root, { isExpanded: () => true, getValue: () => null, direction: "asc", groupRepeats: true });
      const groups = rows.filter((r) => r.node.type === "group");
      const order = ["", SIGNAL_FILL.yellow, SIGNAL_FILL.red];
      const worst = (nodes: any[]) => nodes.map((n) => (def ? metricCellColor(def, n, c) ?? "" : "")).reduce((a, b) => (order.indexOf(b) > order.indexOf(a) ? b : a), "");
      const groupMisses = groups.filter((r) => (def ? metricCellColor(def, r.node, c) ?? "" : "") !== worst(r.node.children ?? []));
      reportSignals("sidebar", map, { groups: groups.length, misses: groupMisses.map((r) => r.node.name) });
    });
  }

  return (
    <CutoffsProvider cutoffs={cutoffs}>
    <div
      class="plc-app-shell h-screen flex flex-col overflow-hidden"
      // For scripts and tests (`pnpm shot` waits on it): "ready" once a scan's tree has painted.
      data-scan-state={loading() ? "scanning" : error() ? "error" : visualizationData() ? "ready" : "idle"}
    >
      {/* Which codebase and how you look at it. Where you are inside it is the path in the view toolbar below. */}
      <header class="plc-topbar flex items-center gap-2 border-b pl-4 pr-2">
        <h1 class="mr-2 flex shrink-0 items-center gap-2 text-[15px] font-semibold tracking-[-0.01em] text-[var(--plc-primary)]">
          <img src="/favicon.svg" alt="" class="h-5 w-5" />
          Srcly
        </h1>
        <Show
          when={scanOwnsLocation() && visualizationData()}
          fallback={
            <div class="min-w-0 flex-1">
              <FilePickerWithExternal onSelect={handleFileSelect} externalPath={analysisPath()} />
            </div>
          }
        >
          {(data) => (
            <div class="flex min-w-0 flex-1 items-center gap-3">
              <RepoMenu
                rootPath={rootPath()}
                menu={{
                  summary: `${formatCount(data().metrics?.file_count ?? 0)} files · ${formatCount(data().metrics?.loc ?? 0)} LOC`,
                  onAnalyze: handleFileSelect,
                  onRescan: () => analyze(scannedPath() ?? "", { force: true }),
                }}
              />
              <span class="h-5 w-px shrink-0 bg-[var(--plc-border)]" aria-hidden="true" />
              <ViewTabs />
              <div class="min-w-0 flex-1" />
            </div>
          )}
        </Show>
        <div class="flex shrink-0 items-center gap-0.5">
          {/* Server outage, reconnect or a slow request: floats left of History, so nothing moves. */}
          <ConnectionStatus />
          {/* Nothing to list before the first visit. */}
          <Show when={visualizationData() || history().length > 0}>
            <HistoryMenu />
          </Show>
          <Button
            variant="ghost"
            class="gap-1.5"
            title="Compare two git refs: what a branch or PR changed, and whether metrics got better or worse"
            onClick={() => enterCompare()}
          >
            <GitCompare size={14} aria-hidden="true" />
            Compare
          </Button>
        </div>
      </header>

      <main class="flex-1 relative overflow-hidden flex">
        <DialogShell
          open={Boolean(error())}
          onClose={() => setError(null)}
          size="md"
          class="border-[var(--plc-error-border)] bg-[var(--plc-error-subtle)] text-[var(--plc-error)]"
        >
          <DialogHeader
            title="Error"
            actions={
              <Button variant="danger" onClick={() => setError(null)}>
                Close
              </Button>
            }
          />
          <ErrorState
            message={error()}
            class="min-h-40 px-6 py-5"
            tone="error"
          />
        </DialogShell>

        <Show
          when={scanOwnsLocation() && visualizationData()}
          fallback={
            <div class="h-full w-full">
              <Show
                when={loading()}
                fallback={
                  <>
                    <Show
                      when={analysisContext()}
                      fallback={
                        contextLoading() ? (
                          <LoadingState label="Loading current folder information..." />
                        ) : (
                          <EmptyState
                            title="No visualization data yet"
                            description="Enter a path above to visualize the codebase"
                          />
                        )
                      }
                    >
                      {(ctx) => {
                        const showRepoRoot = () =>
                          Boolean(ctx().repoRootPath) &&
                          ctx().repoRootPath !== ctx().rootPath;
                        return (
                          <EmptyState
                            title="Map a codebase"
                            description="Srcly sizes every file and function by lines of code and colors it by the metric you choose. Pick a folder, or type any path above."
                            actions={
                              <div class="flex w-full max-w-xl flex-col gap-3 text-left">
                                <AnalyzeTarget
                                  label="Current directory"
                                  path={ctx().rootPath || "(unknown)"}
                                  files={ctx().fileCount}
                                  folders={ctx().folderCount}
                                  primary
                                  onAnalyze={() => handleFileSelect(ctx().rootPath || "")}
                                />
                                <Show when={showRepoRoot()}>
                                  <AnalyzeTarget
                                    label="Repository root"
                                    path={ctx().repoRootPath ?? ""}
                                    files={ctx().repoFileCount ?? 0}
                                    folders={ctx().repoFolderCount ?? 0}
                                    onAnalyze={() => handleFileSelect(ctx().repoRootPath ?? "")}
                                  />
                                </Show>
                              </div>
                            }
                          />
                        );
                      }}
                    </Show>
                  </>
                }
              >
                <Show
                  when={scan()}
                  fallback={<LoadingState label="Loading analysis…" />}
                >
                  {(snapshot) => (
                    <ScanProgress
                      snapshot={snapshot()}
                      stage={clientStage()}
                      onCancel={
                        snapshot().id && !clientStage() ? handleCancelScan : undefined
                      }
                      cancelling={cancelling()}
                    />
                  )}
                </Show>
              </Show>
            </div>
          }
        >
          <div class="flex h-full w-full overflow-hidden">
            <Show when={sidebar.collapsed()}>
              <SidebarRail
                name={currentRoot() ? scopeDisplayName(currentRoot(), rootPath()) : ""}
                onExpand={() => sidebar.setCollapsed(false)}
              />
            </Show>
            {/* Hidden rather than unmounted, so expansion and sort survive a collapse. */}
            <div
              style={{ width: `${sidebar.width()}px` }}
              class="h-full shrink-0"
              classList={{ hidden: sidebar.collapsed() }}
            >
              <Explorer
                data={explorerRoot()}
                fullData={processedData()}
                scopeRoot={currentRoot()}
                scanRoot={visualizationData()}
                onFileSelect={handleFileFromTreemap}
                onZoom={zoomTo}
                onSelectNode={selectNode}
                onActNode={actNode}
                selectedPath={hasInspector(location().view) && location().sel !== undefined ? treePathFromAt(location().sel!, rootPath()) : null}
                filter={filterQuery()}
                onFilterChange={setFilterQuery}
                onCollapse={() => sidebar.setCollapsed(true)}
              />
            </div>

            <Show when={!sidebar.collapsed()}>
              <div
                role="separator"
                aria-orientation="vertical"
                aria-label="Resize sidebar"
                title="Drag to resize · double-click to reset · drag far left to hide"
                class="group relative z-10 w-px shrink-0 cursor-col-resize bg-[var(--plc-border)]"
                onPointerDown={sidebar.startDrag}
                onDblClick={sidebar.resetWidth}
              >
                {/* Wider invisible hit area; the line itself stays 1px. */}
                <span class="absolute inset-y-0 -left-1 -right-1" />
                <span
                  class="absolute inset-y-0 left-0 w-px transition-colors duration-150 group-hover:bg-[var(--plc-accent)]"
                  classList={{ "bg-[var(--plc-accent)]": sidebar.dragging() }}
                />
              </div>
            </Show>

            <div class="flex-1 h-full overflow-hidden relative">
              <Treemap
                data={processedData()}
                scan={visualizationData()}
                currentRoot={currentRoot()}
                rootPath={rootPath()}
                onOpenAt={openAt}
                onZoom={zoomTo}
                onSelectNode={selectNode}
                onActNode={actNode}
                onFileSelect={handleFileFromTreemap}
                onPaint={() => resolveTreemapPaint?.()}
              />
            </div>
          </div>
        </Show>
        {/* Covers the explorer and treemap while they lay out the new tree. */}
        <Show when={visualizationData() && clientStage() === "rendering" && scan()}>
          {(snapshot) => (
            <div class="plc-app-shell absolute inset-0 z-20">
              <ScanProgress snapshot={snapshot()} stage="rendering" />
            </div>
          )}
        </Show>
      </main>
      <Show when={showToast()}>
        <Toast message={toastMessage()} type={toastType()} duration={4000} />
      </Show>
      <Show when={codeView()}>
        {(view) => {
          const name = () => view().filePath.split("/").pop() ?? view().filePath;
          return (
        <Recoverable name={`the code viewer for ${name()}`} overlay={{ onCancel: () => go({ code: undefined }) }}>
        <CodeViewerOpening what={name()} />
        <CodeModal
          isOpen={true}
          filePath={view().filePath}
          startLine={view().range?.start ?? null}
          endLine={view().range?.end ?? null}
          onClose={() => go({ code: undefined })}
          fileNode={view().fileNode}
          scopeNode={view().scopeNode}
          rootPath={rootPath()}
          stateSnapshot={visualizationData()?.state_snapshot ?? undefined}
          factsSnapshot={visualizationData()?.facts_snapshot ?? undefined}
          onOpenSource={(absPath, line) => {
            const at = atFromTreePath(absPath, rootPath());
            if (at) openAt(at, line);
          }}
        />
        </Recoverable>
          );
        }}
      </Show>
    </div>
    </CutoffsProvider>
  );
}

export default App;
