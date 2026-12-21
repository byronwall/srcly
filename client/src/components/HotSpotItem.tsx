import { createContext, useContext, Show } from "solid-js";
import { Focus } from "lucide-solid";
import { extractFilePath } from "../utils/dataProcessing";
import { formatMetricWithUnit, metricDef, naReasonFor, type MetricId } from "../utils/metricsStore";
import { metricCellColor, metricCellTitle, witnessOf } from "../utils/explorerColumns";
import type { HotSpotCohort } from "../utils/hotSpotRanking";
import { HeatSwatch } from "./ui/HeatSwatch";
import { isSameOrAncestor, linkedPathFor, setHoverFrom } from "../utils/hoverLink";
import { ExplorerContext, findNodeByPath } from "./Explorer";
import type { Node } from "./Explorer";
import type { CellWitness } from "../utils/explorerColumns";
import { useCutoffs } from "../viz/signal/context";
import { go } from "../navigation/store";
import { scanStore } from "../state/scanStore";
import { relativeToRoot } from "../utils/scanProgress";

/**
 * What a row needs from its list. The explorer provides it through
 * `ExplorerContext`; other lists (the 2x2's quadrant members) provide this.
 */
type RowContext = {
  onSelect: (path: string, startLine?: number, endLine?: number, node?: any) => void;
  onOpenWitness: (witness: CellWitness) => void;
  onZoom: (node: any) => void;
  rootData: Node | null;
  /** When set, a click selects the row's node and a double-click opens it, like the tree. */
  onSelectNode?: (node: any) => void;
  /** When set, a double-click, ⌘/Ctrl-click or Enter acts on the node (the treemap's act) instead of opening its code. */
  onAct?: (node: any) => void;
  /** Scan path of the selected node; its row is marked. */
  selectedPath?: () => string | null;
};
export const HotSpotRowContext = createContext<RowContext>();

/**
 * One Hot Spots row: rank, name, cohort and path, the value with its unit,
 * and the function or component behind a file's max. N/A rows (`rank` null)
 * show the reason instead.
 */
export function HotSpotItem(props: {
  node: Node;
  /** 1-based rank; null for an N/A row. */
  rank: number | null;
  metric: MetricId;
  cohort: HotSpotCohort;
  /** Share of the worst value (0–1), drawn as the row's bar. */
  score: number;
  /** The one row in the list that takes Tab focus. */
  tabbable: boolean;
  onKeyDown: (event: KeyboardEvent) => void;
  onFocus: () => void;
  ref?: (el: HTMLDivElement) => void;
  /** Replaces the value cell (and its swatch), e.g. both axes of a 2x2 point. */
  valueText?: string;
  /** The list ranks by findings: a file or folder with any links to them in the Findings view. */
  findings?: boolean;
}) {
  const cutoffs = useCutoffs();
  const ctx: RowContext = useContext(HotSpotRowContext) ?? useContext(ExplorerContext)!;
  const def = () => metricDef(props.metric);
  const witness = () => witnessOf(props.node, props.metric);
  const value = () => {
    const raw = (props.node.metrics as Record<string, unknown> | undefined)?.[props.metric];
    return typeof raw === "number" && Number.isFinite(raw) ? raw : null;
  };

  // Lit when the treemap hovers this item or something inside it.
  const isLinked = () => {
    const target = linkedPathFor("explorer");
    return Boolean(target && isSameOrAncestor(props.node.path, target));
  };

  const open = () => {
    if (ctx.onAct) return ctx.onAct(props.node);
    const filePath = extractFilePath(props.node.path, props.node.type);
    if (!filePath) return;
    const startLine = props.node.start_line && props.node.start_line > 0 ? props.node.start_line : undefined;
    const endLine = props.node.end_line && props.node.end_line > 0 ? props.node.end_line : undefined;
    ctx.onSelect(filePath, startLine, endLine);
  };

  const openWitness = () => {
    const w = witness();
    if (w) ctx.onOpenWitness(w);
  };

  const handleZoomToParent = (e: MouseEvent) => {
    e.stopPropagation();
    const fileOrFolderPath = props.node.path.split("::")[0] || props.node.path;
    const lastSlash = fileOrFolderPath.lastIndexOf("/");
    if (lastSlash === -1 || !ctx.rootData) return;
    const parentNode = findNodeByPath(ctx.rootData, fileOrFolderPath.substring(0, lastSlash));
    if (parentNode) ctx.onZoom(parentNode);
  };

  const findingCount = () => {
    if (!props.findings || (props.node.type !== "file" && props.node.type !== "folder")) return 0;
    const n = (props.node.metrics as Record<string, unknown> | undefined)?.finding_count;
    return typeof n === "number" ? n : 0;
  };
  const showFindings = (e: MouseEvent) => {
    e.stopPropagation();
    const at = relativeToRoot(props.node.path, String(scanStore.data()?.path ?? ""));
    go({ view: "findings", at: at === "." ? "" : at });
  };

  const displayPath = () => {
    const [fileOrFolderPath, ...rest] = props.node.path.split("::");
    const rootPath = ctx.rootData?.path;
    let relative = fileOrFolderPath;
    if (rootPath && fileOrFolderPath.startsWith(rootPath)) relative = fileOrFolderPath.slice(rootPath.length).replace(/^\//, "");
    // A function's own name is the row title; show where it lives.
    const shown = props.cohort === "function" ? [relative, ...rest.slice(0, -1)].join(" › ") : [relative, ...rest].join("::");
    // A list zoomed into this very file has nothing left of the path: name the file.
    return shown || props.node.name;
  };

  const naReason = () => {
    return naReasonFor(props.node.metrics as Parameters<typeof naReasonFor>[0], props.metric) || "Not measured here";
  };

  return (
    <div
      ref={props.ref}
      role="option"
      aria-selected={ctx.selectedPath?.() === props.node.path}
      data-hotspot-path={props.node.path}
      tabIndex={props.tabbable ? 0 : -1}
      class="plc-row plc-body-sm group relative flex cursor-pointer items-start gap-2 border-b px-2 pb-2 pt-1 outline-none focus-visible:bg-[var(--plc-surface-muted)] focus-visible:shadow-[inset_2px_0_0_var(--plc-accent)]"
      onClick={(e) => (ctx.onSelectNode && !e.metaKey && !e.ctrlKey ? ctx.onSelectNode(props.node) : open())}
      onDblClick={(e) => {
        // A double-click on the row's own buttons is not a double-click on the row.
        if (!ctx.onSelectNode || e.metaKey || e.ctrlKey || (e.target as HTMLElement).closest("button")) return;
        open();
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          if (e.shiftKey) openWitness();
          else open();
          return;
        }
        props.onKeyDown(e);
      }}
      onFocus={() => {
        props.onFocus();
        setHoverFrom("explorer", props.node.path);
      }}
      onBlur={() => setHoverFrom("explorer", null)}
      data-linked={isLinked() ? "" : undefined}
      onPointerEnter={() => setHoverFrom("explorer", props.node.path)}
      onPointerLeave={() => setHoverFrom("explorer", null)}
    >
      {/* Value relative to #1, inset under the text so it reads as part of the row. */}
      <Show when={props.rank !== null}>
        <span aria-hidden="true" class="absolute bottom-[3px] left-10 right-2 h-[2px]">
          <span
            class="block h-full rounded-full bg-[var(--plc-on-subtle)] opacity-30"
            style={{ width: `${Math.max(0, Math.min(1, props.score)) * 100}%` }}
          />
        </span>
      </Show>
      <div class="plc-data-sm w-6 shrink-0 pt-[2px] text-right text-[var(--plc-on-subtle)]">
        {props.rank ?? "–"}
      </div>
      <div class="min-w-0 flex-1">
        <div class="flex min-w-0 items-baseline gap-2">
          <span class="min-w-0 flex-1 truncate text-[var(--plc-on-surface)]" title={props.node.name}>
            {props.node.name}
          </span>
          <span
            class="plc-data-md flex shrink-0 items-center gap-1.5 text-right font-semibold text-[var(--plc-on-surface)]"
            classList={{ "!font-normal !text-[var(--plc-on-disabled)]": value() === null }}
            title={def() ? metricCellTitle(def()!, props.node) : undefined}
          >
            <Show when={props.valueText === undefined && def() && metricCellColor(def()!, props.node, cutoffs())}>
              {(fill) => <HeatSwatch color={fill() as string} />}
            </Show>
            {props.valueText ?? (value() === null ? "N/A" : formatMetricWithUnit(props.metric, value()!))}
          </span>
        </div>
        <div class="plc-data-sm flex min-w-0 items-baseline gap-1.5 text-[var(--plc-on-subtle)]">
          <span
            class="shrink-0 uppercase tracking-wide text-[var(--plc-on-disabled)]"
            title={props.cohort === "file" ? "Ranked among files" : "Ranked among functions"}
          >
            {props.cohort === "file" ? "file" : "fn"}
          </span>
          <span class="min-w-0 truncate" title={displayPath()}>
            {displayPath()}
          </span>
          <Show
            when={props.rank !== null}
            fallback={
              <span class="shrink-0 truncate text-[var(--plc-on-disabled)]" title={naReason()}>
                · {naReason()}
              </span>
            }
          >
            <Show when={findingCount() > 0}>
              <button
                type="button"
                tabIndex={-1}
                class="ml-auto shrink-0 text-[var(--plc-accent)] hover:underline active:text-[var(--plc-accent-pressed)]"
                title="List them in the Findings view"
                data-hotspot-findings
                onClick={showFindings}
              >
                {findingCount().toLocaleString("en-US")} {findingCount() === 1 ? "finding" : "findings"} →
              </button>
            </Show>
            <Show when={witness()}>
              {(w) => (
                <button
                  type="button"
                  tabIndex={-1}
                  class="ml-auto max-w-[50%] shrink-0 truncate text-left text-[var(--plc-on-subtle)] hover:text-[var(--plc-accent)] active:text-[var(--plc-accent-pressed)]"
                  title={`Open ${w().name}, which sets this ${def()?.label ?? props.metric} (Shift+Enter)`}
                  onClick={(e) => {
                    e.stopPropagation();
                    openWitness();
                  }}
                >
                  in <span class="text-[var(--plc-on-muted)] underline decoration-dotted underline-offset-2">{w().name}</span>
                  {w().start_line > 0 ? ` · L${w().start_line}` : ""}
                </button>
              )}
            </Show>
          </Show>
        </div>
      </div>
      {/* Always laid out, shown on hover or focus, so the value and path never move. */}
      <button
        type="button"
        tabIndex={-1}
        class="invisible flex h-6 w-6 shrink-0 items-center justify-center rounded text-[var(--plc-on-subtle)] hover:bg-[var(--plc-surface-muted)] hover:text-[var(--plc-accent)] active:bg-[var(--plc-surface-pressed)] group-hover:visible group-focus-within:visible [@media(hover:none)]:visible"
        title="Zoom treemap to containing folder"
        aria-label="Zoom treemap to containing folder"
        onClick={handleZoomToParent}
      >
        <Focus size={13} aria-hidden="true" />
      </button>
    </div>
  );
}
