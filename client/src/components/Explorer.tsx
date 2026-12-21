import { createSignal, createMemo, createResource, For, Show, createContext, createEffect, on, onCleanup } from "solid-js";
import { pinnedMetrics, togglePinned } from "../state/pinnedMetrics";
import {
  ArrowDown,
  ArrowUp,
  ChevronsDownUp,
  ChevronsUpDown,
  Columns3,
  Flame,
  ListTree,
  PanelLeftClose,
} from "lucide-solid";
import { MetricPicker } from "./MetricPicker";
import Popover from "./Popover";
import { Button } from "./ui/Button";
import { IconButton } from "./ui/IconButton";
import { segmentedKeyDown } from "./ui/segmentedKeys";
import { metricDef, metricDefs, useMetricsStore, type MetricId } from "../utils/metricsStore";
import { HotSpotList } from "./HotSpotList";
import type { HotSpotCohort } from "../utils/hotSpotRanking";
import { TreeNode } from "./TreeNode";
import {
  EXPLORER_ROW_HEIGHT,
  autoExpandPaths,
  flattenExplorerTree,
  repeatGroupPath,
  getVirtualTreeRange,
} from "../utils/explorerTree";
import {
  explorerSortValue,
  visibleExplorerColumns,
  findingRuleColumn,
  type ExplorerColumn,
  type ExplorerSortField,
} from "../utils/explorerColumns";
import { ExplorerScopeBar } from "./ExplorerScopeBar";
import { linkedPathFor, nearestLinked, setHoverFrom } from "../utils/hoverLink";
import { ColumnPickerPanel, ExplorerEmpty, ExplorerFilter } from "./ExplorerControls";
import { location } from "../navigation/store";
import { scanStore } from "../state/scanStore";
import { cellAt, fetchFindingCounts, STAKES } from "../viz/findings/model";
import { relativeToRoot } from "../utils/scanProgress";
import { openFindings } from "../viz/findings/open";

/** The function that sets a file's or folder's max complexity. */
export interface Witness {
  path: string;
  name: string;
  start_line: number;
  end_line: number;
}

/** null = N/A (doesn't apply, skipped or failed); 0 is a measured zero. */
type MetricValue = number | null;

export interface Node {
  name: string;
  /** On the scan's root only: the saved implicit-state run behind its counts, which the code viewer sends back for marks. */
  state_snapshot?: string | null;
  /** On the scan's root only: the saved data-flow facts run behind its counts, which the code viewer sends back for marks. */
  facts_snapshot?: string | null;
  /** On the scan's root only: the background data-flow check, while it runs (the store polls until it ends). */
  dataflow_check?: { status: string; kind?: string } | null;
  path: string;
  /** "group" is the Tree's summary row for repeated scope names; never a scan node. */
  type: "folder" | "file" | "function" | "function_body" | "group";
  /** Scope kind for "function" nodes: "function" is executable; class/type/object/jsx/imports/block are display scopes. */
  kind?: string | null;
  children?: Node[];
  start_line?: number;
  end_line?: number;
  metrics?: {
    loc: number;
    file_count?: number;
    gitignored_count?: number;
    last_modified?: number;
    /** The function behind a file's or folder's max complexity. */
    complexity_witness?: Witness | null;
    /** The component behind each component metric's max. */
    witnesses?: Record<string, Witness> | null;
    /** Why this node's null metrics are N/A. */
    na_reason?: string;
    /** Per-metric N/A reasons that override `na_reason` (Git activity). */
    na_reasons?: Record<string, string> | null;
    /** Per-metric reasons a count is only a lower bound (findings: a checker failed or could not read a file). */
    partial_reasons?: Record<string, string> | null;
    // "ok" | "timeout" | "error" | "crash" | "too_large"; failed files keep fallback LOC.
    analysis_status?: string;
    analysis_error?: string;
    analysis_failed_count?: number;
    /** Every catalog metric, by id (see `metricsStore`). */
    [metric: string]: MetricValue | Witness | Record<string, Witness> | Record<string, string> | string | undefined;
  };
}

type SortField = ExplorerSortField;
type SortDirection = "asc" | "desc";

interface ExplorerContextType {
  sortField: () => SortField;
  sortDirection: () => SortDirection;
  onSelect: (
    path: string,
    startLine?: number,
    endLine?: number,
    node?: any
  ) => void;
  onZoom: (node: any) => void;
  /** A click on a row: select it (the treemap's inspector shows it). */
  onSelectNode: (node: any) => void;
  /** A double-click, ⌘/Ctrl-click or Enter on a row: zoom into it, or open its code. */
  onActNode: (node: any) => void;
  /** Opens the Findings view at a node (a Hot Spots row ranked by findings). */
  onFindings: (node: any) => void;
  /** The selected node's scan path. */
  selectedPath: () => string | null;
  onOpenWitness: (witness: Witness) => void;
  filter: string;
  columns: () => ExplorerColumn[];
  colorMetric: () => MetricId;
  /** The row standing in for the treemap's hovered tile (itself or its nearest shown ancestor). */
  linkedRowPath: () => string | null;
  rootData: Node | null;
  focusedPath: () => string;
  tabbablePath: () => string;
  setFocusedPath: (path: string) => void;
  toggleExpanded: (node: Node) => void;
  onTreeKeyDown: (index: number, event: KeyboardEvent) => void;
}

export const ExplorerContext = createContext<ExplorerContextType>();

export const findNodeByPath = (root: Node, path: string): Node | null => {
  if (root.path === path) return root;

  if (!root.children || root.children.length === 0) return null;

  for (const child of root.children) {
    const found = findNodeByPath(child, path);
    if (found) return found;
  }

  return null;
};

const HOT_SPOT_COHORTS: { id: HotSpotCohort; label: string; title: string }[] = [
  { id: "file", label: "Files", title: "Rank files against files" },
  { id: "function", label: "Functions", title: "Rank functions against functions (no classes, JSX or bodies)" },
];

const VIEW_TABS = [
  { id: "tree", label: "Tree", icon: ListTree },
  { id: "hotspots", label: "Hot Spots", icon: Flame },
] as const;
const VIEW_TAB_IDS = VIEW_TABS.map((t) => t.id);

export default function Explorer(props: {
  data: any;
  fullData?: any;
  onFileSelect: (
    path: string,
    startLine?: number,
    endLine?: number,
    node?: any
  ) => void;
  onZoom: (node: any) => void;
  onSelectNode: (node: any) => void;
  onActNode: (node: any) => void;
  selectedPath?: string | null;
  filter: string;
  onFilterChange: (val: string) => void;
  /** The zoomed node before filtering, so the scope bar survives a filter with no matches. */
  scopeRoot?: any;
  /** The whole scan, unfiltered, for the breadcrumb. */
  scanRoot?: any;
  onCollapse?: () => void;
}) {
  const [sortField, setSortField] = createSignal<SortField>("loc");
  const [sortDirection, setSortDirection] = createSignal<SortDirection>("desc");
  const [viewMode, setViewMode] = createSignal<"tree" | "hotspots">("tree");
  const [showColumnPicker, setShowColumnPicker] = createSignal(false);
  // One metric colors the treemap, ranks Hot Spots, and always shows as the table's last column.
  const { metric: colorMetric, setMetric } = useMetricsStore();
  // The table shows the pinned metrics (LOC first, then in pin order), then the color metric. The default 320px sidebar fits
  // the name and three number columns, so only the first two pins besides the color metric get one.
  const [extraColumns, setExtraColumns] = createSignal<string[]>([]);
  const pinnedColumns = createMemo(() => {
    const ids = pinnedMetrics().filter((id) => id !== colorMetric());
    return [...ids.filter((id) => id === "loc"), ...ids.filter((id) => id !== "loc")].slice(0, 2);
  });
  const pickedColumns = createMemo(() => [...pinnedColumns(), ...extraColumns()]);
  const colorMetricDef = () => metricDef(colorMetric()) ?? metricDefs()[0];
  // In the Findings view, a picked rule (or stakes level) gets its own column, ahead of the color metric, so the
  // visible-column limit never hides it: which folder holds most of it is then a sort, not a click per folder.
  const findingPick = () => {
    const loc = location();
    if (loc.view !== "findings" || !(loc.frule || loc.fstakes) || !scanStore.scanId()) return null;
    const status = (scanStore.data()?.findings as { status?: string } | undefined)?.status;
    return { id: scanStore.scanId()!, rule: loc.frule ?? "", stakes: loc.fstakes ?? "", status };
  };
  const [findingCounts] = createResource(findingPick, (k) => fetchFindingCounts(k.id, k.rule, k.stakes));
  // The server's cell for the pick (its findings projection): a count, null where N/A, and why a count is partial.
  // While the next pick's counts load, the cells wait rather than show the last pick's.
  const findingCell = (node: { path: string }) => {
    const counts = findingPick() && findingCounts.state === "ready" ? findingCounts() : undefined;
    if (!counts) return undefined;
    const rel = relativeToRoot(node.path, props.scanRoot?.path ?? "");
    return cellAt(counts, rel === "." ? "" : rel);
  };
  const findingCount = (node: { path: string }) => findingCell(node)?.n;
  const ruleColumn = createMemo(() => {
    const pick = findingPick();
    if (!pick) return null;
    return findingRuleColumn(pick.rule || STAKES.find((s) => s.id === pick.stakes)?.label || "Rule", findingCell);
  });
  createEffect(() => {
    if (!ruleColumn() && sortField() === "finding_rule") setSortField("loc");
  });
  const columns = createMemo(() => {
    const base = visibleExplorerColumns(pickedColumns(), colorMetric());
    const rule = ruleColumn();
    return rule ? [...base.slice(0, -1), rule, ...base.slice(-1)] : base;
  });
  const scopeNode = () => props.data ?? props.scopeRoot ?? null;
  const [expandedPaths, setExpandedPaths] = createSignal<Set<string>>(new Set());
  const [collapsedPaths, setCollapsedPaths] = createSignal<Set<string>>(new Set());
  const [expandedMode, setExpandedMode] = createSignal<"manual" | "all" | "none">("manual");
  const [focusedPath, setFocusedPath] = createSignal("");
  const [scrollTop, setScrollTop] = createSignal(0);
  const [viewportHeight, setViewportHeight] = createSignal(0);
  let treeScroller: HTMLDivElement | undefined;
  let lastRootPath: string | undefined;

  createEffect(() => {
    const rootPath = props.data?.path;
    if (rootPath === lastRootPath) return;
    lastRootPath = rootPath;
    // Open the biggest folders until the visible rows roughly fill the panel.
    const budget = Math.max(20, Math.floor((treeScroller?.clientHeight || window.innerHeight - 220) / EXPLORER_ROW_HEIGHT));
    setExpandedPaths(props.data ? autoExpandPaths(props.data, budget) : new Set<string>());
    setCollapsedPaths(new Set<string>());
    setExpandedMode("manual");
    setFocusedPath(rootPath ?? "");
  });

  const isExpanded = (node: Node) => {
    if (!node.children?.length) return false;
    if (collapsedPaths().has(node.path)) return false;
    if (expandedMode() === "all") return true;
    if (expandedMode() === "none") return expandedPaths().has(node.path);
    return expandedPaths().has(node.path) || Boolean(props.filter.trim());
  };

  const treeRows = createMemo(() => {
    const field = sortField();
    return flattenExplorerTree<Node>(props.data, {
      isExpanded,
      getValue: (node) => (field === "finding_rule" ? findingCount(node as any) ?? null : explorerSortValue(node, field)),
      direction: sortDirection(),
      // The scope bar above names the root, so the rows start at its children.
      includeRoot: false,
      groupRepeats: true,
    });
  });

  const linkedRowPath = createMemo(
    () => nearestLinked(treeRows(), linkedPathFor("explorer"), (row) => row.node.path)?.node.path ?? null
  );

  const treeRange = createMemo(() =>
    getVirtualTreeRange(scrollTop(), viewportHeight(), treeRows().length)
  );
  const visibleTreeRows = createMemo(() => {
    const rows = treeRows();
    const { start, end } = treeRange();
    return rows.slice(start, end);
  });
  const tabbablePath = createMemo(() => {
    const visible = visibleTreeRows();
    return visible.some((row) => row.node.path === focusedPath())
      ? focusedPath()
      : visible[0]?.node.path ?? "";
  });

  createEffect(() => {
    const rows = treeRows();
    if (!rows.some((row) => row.node.path === focusedPath())) {
      setFocusedPath(rows[0]?.node.path ?? "");
    }
  });

  createEffect(() => {
    viewMode();
    const element = treeScroller;
    if (!element) return;
    const resizeObserver = new ResizeObserver(() => {
      setViewportHeight(element.clientHeight);
    });
    resizeObserver.observe(element);
    setViewportHeight(element.clientHeight);
    onCleanup(() => resizeObserver.disconnect());
  });

  // A selection made on the map shows here too: open its folders and scroll its row into view.
  createEffect(
    on(
      () => props.selectedPath,
      (sel) => {
        const root = props.data as Node | null;
        if (!sel || !root) return;
        const open: string[] = [];
        let node: Node | undefined = root;
        while (node && node.path !== sel) {
          if (node !== root) open.push(node.path);
          node = node.children?.find((c) => sel === c.path || sel.startsWith(`${c.path}/`) || sel.startsWith(`${c.path}::`));
        }
        if (!node) return;
        // A summary row folds repeated names; open the one that holds the selection.
        let parent: Node = root;
        for (const p of [...open, sel]) {
          const child = parent.children?.find((c) => c.path === p);
          if (!child) break;
          open.push(repeatGroupPath(parent.path, child.name));
          parent = child;
        }
        if (open.some((p) => !expandedPaths().has(p) || collapsedPaths().has(p))) {
          setExpandedPaths((paths) => new Set([...paths, ...open]));
          setCollapsedPaths((paths) => new Set([...paths].filter((p) => !open.includes(p))));
        }
        requestAnimationFrame(() => {
          const index = treeRows().findIndex((row) => row.node.path === sel);
          if (index < 0 || !treeScroller) return;
          const rowTop = index * EXPLORER_ROW_HEIGHT;
          const { scrollTop: top, clientHeight: height } = treeScroller;
          if (rowTop < top || rowTop + EXPLORER_ROW_HEIGHT > top + height) {
            treeScroller.scrollTop = Math.max(0, rowTop - height / 3);
            setScrollTop(treeScroller.scrollTop);
          }
        });
      },
    ),
  );

  const toggleExpanded = (node: Node) => {
    const path = node.path;
    if (isExpanded(node)) {
      setExpandedPaths((paths) => {
        const next = new Set(paths);
        next.delete(path);
        return next;
      });
      setCollapsedPaths((paths) => new Set(paths).add(path));
    } else {
      setExpandedPaths((paths) => new Set(paths).add(path));
      setCollapsedPaths((paths) => {
        const next = new Set(paths);
        next.delete(path);
        return next;
      });
    }
  };

  const focusTreeRow = (index: number) => {
    const rows = treeRows();
    const row = rows[index];
    if (!row) return;
    setFocusedPath(row.node.path);
    const rowTop = index * EXPLORER_ROW_HEIGHT;
    const top = treeScroller?.scrollTop ?? scrollTop();
    const height = treeScroller?.clientHeight ?? viewportHeight();
    if (treeScroller && rowTop < top) treeScroller.scrollTop = rowTop;
    else if (treeScroller && rowTop + EXPLORER_ROW_HEIGHT > top + height)
      treeScroller.scrollTop = rowTop + EXPLORER_ROW_HEIGHT - height;
    if (treeScroller) setScrollTop(treeScroller.scrollTop);
    requestAnimationFrame(() => {
      treeScroller?.querySelector<HTMLElement>(`[data-explorer-index="${index}"]`)?.focus();
    });
  };

  const onTreeKeyDown = (index: number, event: KeyboardEvent) => {
    const rows = treeRows();
    const row = rows[index];
    if (!row) return;
    if (event.key === "ArrowDown") focusTreeRow(Math.min(rows.length - 1, index + 1));
    else if (event.key === "ArrowUp") focusTreeRow(Math.max(0, index - 1));
    else if (event.key === "Home") focusTreeRow(0);
    else if (event.key === "End") focusTreeRow(rows.length - 1);
    else if (event.key === "ArrowRight") {
      if (row.hasChildren && !isExpanded(row.node)) toggleExpanded(row.node);
      else if (rows[index + 1]?.depth > row.depth) focusTreeRow(index + 1);
      else return;
    } else if (event.key === "ArrowLeft") {
      if (row.hasChildren && isExpanded(row.node)) toggleExpanded(row.node);
      else {
        for (let i = index - 1; i >= 0; i--) {
          if (rows[i].depth < row.depth) {
            focusTreeRow(i);
            break;
          }
        }
      }
    } else if (row.node.type === "group" && (event.key === "Enter" || event.key === " ")) toggleExpanded(row.node);
    else if (event.key === "Enter") props.onActNode(row.node);
    else if (event.key === " ") props.onSelectNode(row.node);
    else return;
    event.preventDefault();
  };

  const handleHeaderClick = (field: SortField) => {
    if (sortField() === field) {
      setSortDirection((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortField(field);
      setSortDirection("desc");
    }
  };

  const toggleColumn = (col: string) => {
    // A pinned metric is unpinned in the Color picker; the rest are the table's own extras.
    if (pinnedColumns().includes(col)) return togglePinned(col);
    const current = extraColumns();
    setExtraColumns(current.includes(col) ? current.filter((c) => c !== col) : [...current, col]);
  };

  const SortIcon = (p: { field: SortField }) => (
    <Show when={sortField() === p.field}>
      <span class="mr-0.5 inline-flex shrink-0" aria-hidden="true">
        {sortDirection() === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />}
      </span>
    </Show>
  );

  const [hotSpotCohort, setHotSpotCohort] = createSignal<HotSpotCohort>("file");


  /** Open the function behind a file's or folder's max complexity. */
  const openWitness = (witness: Witness) => {
    const filePath = witness.path.split("::")[0];
    const node = props.data ? findNodeByPath(props.data, witness.path) : null;
    props.onFileSelect(
      filePath,
      witness.start_line > 0 ? witness.start_line : undefined,
      witness.end_line > 0 ? witness.end_line : undefined,
      node ?? undefined
    );
  };

  return (
    <ExplorerContext.Provider
      value={{
        sortField,
        sortDirection,
        onSelect: props.onFileSelect,
        onOpenWitness: openWitness,
        onZoom: props.onZoom,
        onSelectNode: props.onSelectNode,
        onActNode: props.onActNode,
        onFindings: (node: any) => openFindings(node.path),
        selectedPath: () => props.selectedPath ?? null,
        // Getters: the provider's value is built once, and the zoom and filter change under it.
        get filter() {
          return props.filter;
        },
        columns,
        colorMetric,
        linkedRowPath,
        get rootData() {
          return props.data ?? null;
        },
        focusedPath,
        tabbablePath,
        setFocusedPath,
        toggleExpanded,
        onTreeKeyDown,
      }}
    >
      {/* Rows can unmount while hovered (virtual scroll), so the panel clears the hover too. */}
      <div
        class="flex h-full w-full flex-col bg-[var(--plc-surface)]"
        onPointerLeave={() => setHoverFrom("explorer", null)}
      >
        {/* Same 40px toolbar as the treemap header, so the borders line up across the seam. */}
        <div class="plc-toolbar flex shrink-0 items-center gap-1 border-b px-2">
          <div
            role="tablist"
            aria-label="Sidebar view"
            onKeyDown={(e) => segmentedKeyDown(e, VIEW_TAB_IDS, viewMode(), setViewMode)}
            class="flex shrink-0 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface-muted)] p-0.5"
          >
            <For each={VIEW_TABS}>
              {(tab) => (
                <Button
                  variant="tab"
                  size="sm"
                  role="tab"
                  aria-selected={viewMode() === tab.id}
                  tabIndex={viewMode() === tab.id ? 0 : -1}
                  active={viewMode() === tab.id}
                  class="h-6 gap-1.5 px-2"
                  onClick={() => setViewMode(tab.id)}
                >
                  <tab.icon size={13} aria-hidden="true" />
                  {tab.label}
                </Button>
              )}
            </For>
          </div>

          <div class="ml-auto flex items-center">
            <Show when={viewMode() === "tree"}>
              <IconButton
                label="Expand all"
                onClick={() => { setCollapsedPaths(new Set<string>()); setExpandedMode("all"); }}
              >
                <ChevronsUpDown size={15} aria-hidden="true" />
              </IconButton>
              <IconButton
                label="Collapse all"
                onClick={() => { setExpandedPaths(new Set<string>()); setCollapsedPaths(new Set<string>()); setExpandedMode("none"); }}
              >
                <ChevronsDownUp size={15} aria-hidden="true" />
              </IconButton>
              <Popover
                isOpen={showColumnPicker()}
                onOpenChange={setShowColumnPicker}
                placement="bottom-end"
                offset={{ x: 0, y: 4 }}
                trigger={(triggerProps) => (
                  <IconButton
                    ref={triggerProps.ref}
                    label="Choose columns"
                    aria-expanded={showColumnPicker()}
                    class={showColumnPicker() ? "bg-[var(--plc-surface-selected)] text-[var(--plc-accent)]" : ""}
                    onClick={(e) => triggerProps.onClick(e)}
                  >
                    <Columns3 size={15} aria-hidden="true" />
                  </IconButton>
                )}
              >
                <ColumnPickerPanel
                  colorMetric={colorMetric()}
                  picked={pickedColumns()}
                  onToggle={toggleColumn}
                />
              </Popover>
              <span aria-hidden="true" class="mx-1 h-4 w-px bg-[var(--plc-border)]" />
            </Show>
            <IconButton label="Hide sidebar ( [ )" onClick={() => props.onCollapse?.()}>
              <PanelLeftClose size={15} aria-hidden="true" />
            </IconButton>
          </div>
        </div>

        <div class="flex shrink-0 items-center border-b border-[var(--plc-border)] px-2 py-1.5">
          <ExplorerFilter
            value={props.filter}
            placeholder={viewMode() === "tree" ? "Filter files" : "Filter hot spots"}
            onChange={props.onFilterChange}
          />
        </div>

        <Show when={scopeNode()}>
          {(root) => (
            <ExplorerScopeBar
              root={root()}
              fullRoot={props.scanRoot ?? props.fullData}
              colorMetric={colorMetricDef()}
              showTop={viewMode() === "tree"}
              onZoom={props.onZoom}
              onSelect={props.onFileSelect}
              onOpenWitness={openWitness}
            />
          )}
        </Show>

        <Show when={viewMode() === "tree"}>
          <div class="plc-table-header plc-label-caps flex items-center border-b select-none" style={{ height: "24px" }}>
            {/* Indented to the row icons, so "Name" sits over the names. */}
            <button
              type="button"
              class="flex h-full flex-1 items-center pl-6 transition-colors duration-150 hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)] focus-visible:outline-offset-[-2px]"
              onClick={() => handleHeaderClick("name")}
            >
              Name <SortIcon field="name" />
            </button>
            <For each={columns()}>
              {(column) => (
                <button
                  type="button"
                  class="relative flex h-full shrink-0 items-center justify-end pr-1.5 transition-colors duration-150 hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)] focus-visible:outline-offset-[-2px]"
                  style={{ width: `${column.width}px` }}
                  title={
                    column.id === colorMetric()
                      ? `${column.title} (treemap color) · click to sort`
                      : `${column.title} · click to sort`
                  }
                  onClick={() => handleHeaderClick(column.id)}
                >
                  <SortIcon field={column.id} />
                  <span class="truncate">{column.header}</span>
                </button>
              )}
            </For>
          </div>
          <div
            ref={(element) => (treeScroller = element)}
            class="flex-1 overflow-y-auto overflow-x-hidden"
            onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
          >
            <Show
              when={visibleTreeRows().length > 0}
              fallback={
                <ExplorerEmpty
                  filter={props.filter}
                  what="files"
                  onClear={() => props.onFilterChange("")}
                />
              }
            >
              <div role="tree" aria-label="Codebase files">
                <div role="presentation" aria-hidden="true" style={{ height: `${treeRange().top}px` }} />
                <For each={visibleTreeRows()}>
                  {(row, index) => (
                    <TreeNode
                      node={row.node}
                      depth={row.depth}
                      index={treeRange().start + index()}
                      expanded={isExpanded(row.node)}
                      parent={row.parent}
                    />
                  )}
                </For>
                <div role="presentation" aria-hidden="true" style={{ height: `${treeRange().bottom}px` }} />
              </div>
            </Show>
          </div>
        </Show>

        <Show when={viewMode() === "hotspots"}>
          <div class="flex shrink-0 items-center gap-2 border-b border-[var(--plc-border)] px-2 py-1.5">
            <MetricPicker
              prefix="Rank by"
              ranking
              selected={colorMetric()}
              onChange={setMetric}
              class="flex-1"
            />
            <div
              role="radiogroup"
              aria-label="Rank files or functions"
              class="flex shrink-0 overflow-hidden rounded border border-[var(--plc-border)]"
            >
              <For each={HOT_SPOT_COHORTS}>
                {(c) => (
                  <button
                    type="button"
                    role="radio"
                    aria-checked={hotSpotCohort() === c.id}
                    title={c.title}
                    class="plc-body-sm px-1.5 py-0.5 text-[var(--plc-on-muted)] hover:bg-[var(--plc-surface-muted)] active:bg-[var(--plc-surface-pressed)]"
                    classList={{
                      "!bg-[var(--plc-surface-muted)] !text-[var(--plc-on-surface)] font-medium": hotSpotCohort() === c.id,
                    }}
                    onClick={() => setHotSpotCohort(c.id)}
                  >
                    {c.label}
                  </button>
                )}
              </For>
            </div>
          </div>
          <HotSpotList
            data={props.data ?? null}
            metric={colorMetric()}
            cohort={hotSpotCohort()}
            onCohortChange={setHotSpotCohort}
            fullData={props.fullData ?? null}
            filter={props.filter}
            onClearFilter={() => props.onFilterChange("")}
          />
        </Show>
      </div>
    </ExplorerContext.Provider>
  );
}
