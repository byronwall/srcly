import { useContext, For, Show } from "solid-js";
import { Braces, ChevronRight, Layers, Eye, EyeOff, File, Folder, FolderOpen } from "lucide-solid";
import { type Node, ExplorerContext } from "./Explorer";
import { useMetricsStore } from "../utils/metricsStore";
import { metricCellColor, metricCellIsFaint, metricCellTitle, witnessOf } from "../utils/explorerColumns";
import { HeatSwatch } from "./ui/HeatSwatch";
import { setHoverFrom } from "../utils/hoverLink";
import { useCutoffs } from "../viz/signal/context";

export function TreeNode(props: {
  node: Node;
  depth: number;
  index: number;
  expanded: boolean;
  parent?: Node;
}) {
  const cutoffs = useCutoffs();
  const ctx = useContext(ExplorerContext)!;
  const hasChildren = Boolean(props.node.children?.length);
  const { excludedPaths, toggleExcludedPath } = useMetricsStore();
  const isHidden = () => excludedPaths().includes(props.node.path);
  // Share of the parent's lines, drawn as a hairline under the LOC value.
  const locShare = () => {
    const total = props.parent?.metrics?.loc ?? 0;
    return total > 0 ? Math.min(1, (props.node.metrics?.loc ?? 0) / total) : 0;
  };

  const handleToggleHidden = (e: MouseEvent) => {
    e.stopPropagation();
    toggleExcludedPath(props.node.path);
  };

  const isGroup = props.node.type === "group";
  const handleClick = (e: MouseEvent) => {
    ctx.setFocusedPath(props.node.path);
    // A summary row only folds and unfolds; it has no source of its own.
    if (isGroup) return ctx.toggleExpanded(props.node);
    if (e.altKey) {
      toggleExcludedPath(props.node.path);
      return;
    }
    // Like the treemap: a click selects, ⌘/Ctrl-click acts like a double-click.
    if (e.metaKey || e.ctrlKey) ctx.onActNode(props.node);
    else ctx.onSelectNode(props.node);
  };

  const NodeIcon = () => {
    if (props.node.type === "folder") {
      return props.expanded ? (
        <FolderOpen size={14} aria-hidden="true" />
      ) : (
        <Folder size={14} aria-hidden="true" />
      );
    }
    if (props.node.type === "file") return <File size={14} aria-hidden="true" />;
    if (isGroup) return <Layers size={13} aria-hidden="true" />;
    return <Braces size={13} aria-hidden="true" />;
  };

  return (
    <div
      class={`group/row plc-row plc-body-sm flex h-6 shrink-0 items-center cursor-pointer border-b select-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--plc-border-focus)] ${
        isHidden() ? "opacity-50" : ""
      }`}
      style={{ "min-height": "0", "padding-left": `${props.depth * 12}px` }}
      role="treeitem"
      aria-level={props.depth + 1}
      aria-expanded={hasChildren ? props.expanded : undefined}
      aria-selected={ctx.selectedPath() === props.node.path}
      data-explorer-path={props.node.path}
      tabindex={ctx.tabbablePath() === props.node.path ? 0 : -1}
      data-explorer-index={props.index}
      data-linked={ctx.linkedRowPath() === props.node.path ? "" : undefined}
      onPointerEnter={() => !isGroup && setHoverFrom("explorer", props.node.path)}
      onPointerLeave={() => setHoverFrom("explorer", null)}
      onFocus={() => ctx.setFocusedPath(props.node.path)}
      onClick={handleClick}
      onDblClick={(e) => {
        if (isGroup || e.altKey || e.metaKey || e.ctrlKey || (e.target as HTMLElement).closest("button")) return;
        ctx.onActNode(props.node);
      }}
      onKeyDown={(e) => {
        if ((e.target as HTMLElement).closest("button")) return;
        // H hides or shows the row in the treemap, like Alt-click and the eye button.
        if (e.key === "h" && !isGroup && !e.metaKey && !e.ctrlKey && !e.altKey) {
          e.preventDefault();
          toggleExcludedPath(props.node.path);
          return;
        }
        ctx.onTreeKeyDown(props.index, e);
      }}
    >
      <button
        type="button"
        class="flex h-full w-6 shrink-0 items-center justify-center text-[var(--plc-on-subtle)] transition-colors duration-150 hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)] disabled:cursor-default"
        aria-label={`${props.expanded ? "Collapse" : "Expand"} ${props.node.name}`}
        aria-expanded={hasChildren ? props.expanded : undefined}
        disabled={!hasChildren}
        tabindex={-1}
        onClick={(e) => {
          e.stopPropagation();
          ctx.toggleExpanded(props.node);
        }}
      >
        <Show when={hasChildren}>
          <ChevronRight
            size={14}
            aria-hidden="true"
            class={`transition-transform duration-150 motion-reduce:transition-none ${props.expanded ? "rotate-90" : ""}`}
          />
        </Show>
      </button>
      <div class="group flex min-w-0 flex-1 items-center gap-1.5 overflow-hidden text-[var(--plc-on-surface)]">
        <span class="flex shrink-0 text-[var(--plc-on-subtle)]"><NodeIcon /></span>
        <span class="truncate" title={isGroup ? `${props.node.children?.length} scopes named ${props.node.name}; expand to reach each one` : props.node.name}>
          {props.node.name}
        </span>
        <Show when={isGroup}>
          <span class="plc-data-sm shrink-0 text-[var(--plc-on-subtle)]">×{props.node.children?.length}</span>
        </Show>
        {/* Members of a summary row share a name: the line tells them apart. */}
        <Show when={props.parent?.type === "group" && props.node.start_line}>
          {(line) => <span class="plc-data-sm shrink-0 text-[var(--plc-on-subtle)]">L{line()}</span>}
        </Show>
        <Show when={props.node.type === "folder" && props.node.metrics?.file_count}>
          {(files) => (
            <span class="plc-data-sm shrink-0 text-[var(--plc-on-subtle)]" title={`${files()} files`}>
              {files()}
            </span>
          )}
        </Show>
        <Show when={!isGroup}>
        <button
          type="button"
          class="ml-auto mr-1 hidden h-5 w-5 shrink-0 items-center justify-center rounded text-[var(--plc-on-subtle)] hover:bg-[var(--plc-surface-muted)] hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)] group-hover:flex group-focus-visible/row:flex [@media(hover:none)]:flex"
          tabindex={-1}
          title={isHidden() ? "Show in treemap (H)" : "Hide from treemap (H)"}
          aria-label={isHidden() ? `Show ${props.node.name} in treemap` : `Hide ${props.node.name} from treemap`}
          onClick={handleToggleHidden}
        >
          {isHidden() ? <Eye size={13} aria-hidden="true" /> : <EyeOff size={13} aria-hidden="true" />}
        </button>
        </Show>
      </div>

      <For each={ctx.columns()}>
        {(column) => {
          const isColor = () => column.id === ctx.colorMetric() && Boolean(column.metric);
          const color = () => (isColor() ? metricCellColor(column.metric!, props.node, cutoffs()) : undefined);
          const faint = () => Boolean(column.metric) && metricCellIsFaint(column.metric!, props.node);
          // A file's or folder's max complexity opens the function that sets it.
          const witness = () => witnessOf(props.node, column.id);
          return (
            <div
              class="plc-data-md relative flex h-full shrink-0 items-center justify-end pr-1.5"
              classList={{
                "text-[var(--plc-on-surface)]": isColor() && !faint(),
                "text-[var(--plc-on-subtle)]": !isColor() && !faint(),
                "text-[var(--plc-on-disabled)]": faint(),
              }}
              style={{ width: `${column.width}px` }}
              title={column.metric ? metricCellTitle(column.metric, props.node) : undefined}
            >
              {/* Pinned left, so swatches line up down the column whatever the digit count. */}
              <Show when={color()}>
                {(fill) => <HeatSwatch color={fill()} class="absolute left-1.5 top-1/2 -translate-y-1/2" />}
              </Show>
              {/* Data bar: the row's share of its parent's lines, filling in from the right. */}
              <Show when={column.id === "loc" && locShare() >= 0.01}>
                <span
                  aria-hidden="true"
                  class="absolute inset-y-[3px] right-0.5 rounded-sm bg-[var(--plc-on-subtle)] opacity-[0.12]"
                  style={{ width: `${locShare() * (column.width - 4)}px` }}
                />
              </Show>
              <Show
                when={witness()}
                fallback={<span class="relative">{column.value(props.node)}</span>}
              >
                {(w) => (
                  <button
                    type="button"
                    tabindex={-1}
                    class="relative underline decoration-dotted transition-colors duration-150 decoration-[var(--plc-on-subtle)] underline-offset-2 hover:text-[var(--plc-accent)] hover:decoration-[var(--plc-accent)] active:text-[var(--plc-accent-pressed)]"
                    aria-label={`Open ${w().name}, the most complex function in ${props.node.name}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      ctx.onOpenWitness(w());
                    }}
                  >
                    {column.value(props.node)}
                  </button>
                )}
              </Show>
            </div>
          );
        }}
      </For>
    </div>
  );
}
