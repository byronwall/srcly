import { Show, createMemo } from "solid-js";
import { CornerLeftUp } from "lucide-solid";
import { IconButton } from "./ui/IconButton";
import { metricCellColor, metricCellText } from "../utils/explorerColumns";
import { HeatSwatch } from "./ui/HeatSwatch";
import { ancestorChain, scopeDisplayName, summarizeScope, topWitness } from "../utils/explorerScope";
import type { MetricDef } from "../utils/metricsStore";
import { naNote } from "../utils/dataflowNa";
import { extractFilePath } from "../utils/dataProcessing";
import type { Node, Witness } from "./Explorer";
import { useCutoffs } from "../viz/signal/context";

const count = (n: number) => n.toLocaleString("en-US");

function Stat(props: { value: number; unit: string; title?: string }) {
  return (
    <span class="shrink-0 whitespace-nowrap" title={props.title}>
      <span class="plc-data-sm text-[var(--plc-on-surface)]">{count(props.value)}</span>{" "}
      {props.unit}
    </span>
  );
}

/**
 * Which scope the explorer shows (with a step up) and what is in it: lines,
 * files and functions, plus the file (inside a file, the function) that most
 * needs attention under the treemap's color metric.
 */
export function ExplorerScopeBar(props: {
  root: Node;
  fullRoot?: Node;
  colorMetric: MetricDef;
  /** The top-file line; Hot Spots lists it as #1 already. */
  showTop?: boolean;
  onZoom: (node: Node) => void;
  onSelect: (path: string, startLine?: number, endLine?: number, node?: Node) => void;
  onOpenWitness: (witness: Witness) => void;
}) {
  const cutoffs = useCutoffs();
  const chain = createMemo(() => {
    const full = props.fullRoot;
    const found = full ? ancestorChain(full, props.root.path) : [];
    return found.length ? found : [props.root];
  });
  const scanRootPath = () => chain()[0]?.path;
  const parent = () => chain().at(-2);
  const summary = createMemo(() => summarizeScope(props.root, props.colorMetric));

  // A max (complexity, component metrics) names the scope that sets it, not just its file.
  const witness = () => topWitness(summary(), props.colorMetric.id);
  const witnessFile = () => witness()?.path.split("::")[0].split("/").pop() ?? "";

  const openTop = () => {
    const w = witness();
    if (w) return props.onOpenWitness(w);
    const top = summary().worst?.node;
    const path = top && extractFilePath(top.path, top.type);
    if (top && path) props.onSelect(path, top.start_line || undefined, top.end_line || undefined, top);
  };

  return (
    <div class="shrink-0 border-b border-[var(--plc-border)] bg-[var(--plc-surface-subtle)] px-1 pb-1 pt-0.5 text-[12px] text-[var(--plc-on-subtle)]">
      <div class="flex h-6 min-w-0 items-center gap-0.5 text-[13px]">
        <IconButton
          size="xs"
          label={parent() ? `Up to ${scopeDisplayName(parent()!, scanRootPath())}` : "At the top level"}
          disabled={!parent()}
          onClick={() => {
            const target = parent();
            if (target) props.onZoom(target);
          }}
        >
          <CornerLeftUp size={13} aria-hidden="true" />
        </IconButton>
        {/* The full path is the header's breadcrumb; here, just the scope's name. */}
        <span class="min-w-0 truncate px-1 font-semibold leading-5 text-[var(--plc-on-surface)]" title={props.root.path}>
          {scopeDisplayName(props.root, scanRootPath())}
        </span>
        <div class="ml-auto flex shrink-0 items-center gap-2 pl-2 text-[12px] font-normal">
        <Stat value={summary().loc} unit="LOC" title="Lines of code" />
        <Stat
          value={summary().files}
          unit="files"
          title={`${count(summary().files)} files in ${count(summary().folders)} folders`}
        />
        <Show when={summary().functions > 0}>
          <Stat value={summary().functions} unit="fns" title="Executable functions (classes, types, JSX and bodies not counted)" />
        </Show>
        </div>
      </div>
      <Show when={props.showTop ?? true}>
        {/* Always reserved, so the tree below never shifts when the metric changes. */}
        <div class="flex min-h-5 min-w-0 items-center pl-7">
          <Show
            when={summary().worst}
            fallback={
              <span class={naNote(props.colorMetric.id, props.root).text ? "leading-4" : "truncate"} title={naNote(props.colorMetric.id, props.root).text || undefined}>
                {naNote(props.colorMetric.id, props.root).text || `No ${props.colorMetric.label} ${props.root.type === "folder" ? "in this folder" : "by function here"}`}
              </span>
            }
          >
            {(top) => (
              <button
                type="button"
                class="-ml-1 flex min-w-0 flex-1 items-center gap-1.5 rounded px-1 text-left transition-colors duration-150 hover:bg-[var(--plc-surface-hover)] active:bg-[var(--plc-surface-pressed)]"
                title={witness() ? `Open ${witness()!.name} in ${witnessFile()}` : `Open ${top().node.path}`}
                onClick={openTop}
              >
                <span class="min-w-0 max-w-[55%] shrink truncate" title={`Top ${props.colorMetric.label}`}>
                  Top {props.colorMetric.label}
                </span>
                <Show
                  when={witness()}
                  fallback={<span class="min-w-0 truncate text-[var(--plc-accent)]">{top().node.name}</span>}
                >
                  {(w) => (
                    <span class="min-w-0 truncate">
                      <span class="text-[var(--plc-accent)]">{w().name}</span>
                      <span class="text-[var(--plc-on-subtle)]"> in {witnessFile()}</span>
                    </span>
                  )}
                </Show>
                <span class="plc-data-sm ml-auto flex shrink-0 items-center gap-1.5 pr-0.5 text-[var(--plc-on-surface)]">
                  <Show when={metricCellColor(props.colorMetric, top().node, cutoffs())}>
                    {(fill) => <HeatSwatch color={fill()} />}
                  </Show>
                  {metricCellText(props.colorMetric, top().node) || "0"}
                </span>
              </button>
            )}
          </Show>
        </div>
      </Show>
    </div>
  );
}
