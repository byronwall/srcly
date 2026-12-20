import { For, Show, type Accessor } from "solid-js";
import { Blocks, ChartScatter, GitCommitHorizontal, GitFork, LayoutGrid, Route, Waypoints } from "lucide-solid";
import {
  metricLabel,
  type MetricId,
} from "../../../utils/metricsStore";
import FileTypeFilter from "../../../components/FileTypeFilter";
import { isAnyPopoverOpen } from "../../../components/Popover";
import { MetricPicker } from "../../../components/MetricPicker";
import { TREEMAP_GRADIENT, TREEMAP_NA_BACKGROUND } from "../utils/colors";
import type { View } from "../../../navigation/location";
import { ViewToolSlot } from "../../viewToolbar";
import { Button } from "../../../components/ui/Button";
import { segmentedKeyDown } from "../../../components/ui/segmentedKeys";
import { ART_STYLES, artStyleId, setArtStyleId, type ArtStyleId } from "../utils/artStyles";

export type TreemapHeaderProps = {
  data: any;

  activeExtensions: Accessor<string[]>;
  onToggleExtension: (ext: string) => void;
  onClearExtensions: () => void;

  maxLoc: Accessor<number | undefined>;
  onMaxLocChange: (v: number | undefined) => void;

  primaryMetricId: Accessor<MetricId>;
  setMetric: (id: MetricId) => void;

  showLegend: Accessor<boolean>;
  setShowLegend: (v: boolean) => void;

  showMetricPopover: Accessor<boolean>;
  setShowMetricPopover: (v: boolean) => void;

  view: Accessor<View>;
  onViewChange: (view: View) => void;
  /** The capabilities map was read (a map, or none yet), so the Capabilities view is offered. */
  hasCapabilities: Accessor<boolean>;
};

const VIEWS: { id: View; label: string; icon: typeof GitFork }[] = [
  { id: "capabilities", label: "Capabilities", icon: Blocks },
  { id: "treemap", label: "Treemap", icon: LayoutGrid },
  { id: "graph", label: "Graph", icon: GitFork },
  { id: "scatter", label: "2x2", icon: ChartScatter },
  { id: "changes", label: "Changes", icon: GitCommitHorizontal },
  { id: "flows", label: "Flows", icon: Waypoints },
  { id: "journeys", label: "Journeys", icon: Route },
];

export default function TreemapHeader(props: TreemapHeaderProps) {
  // Offered once the map is read: with no map, the view says how to start one.
  const views = () => VIEWS.filter((v) => v.id !== "capabilities" || props.hasCapabilities());
  const viewIds = () => views().map((v) => v.id);
  return (
    <div class="plc-toolbar plc-view-toolbar flex items-center gap-1.5 overflow-x-auto px-2 border-b scrollbar-hide">
      {/* One switch for both projections of the same place. */}
      <div
        role="radiogroup"
        aria-label="View"
        onKeyDown={(e) => segmentedKeyDown(e, viewIds(), props.view(), props.onViewChange)}
        class="flex shrink-0 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface-muted)] p-0.5"
      >
        <For each={views()}>
          {(v) => (
            <Button
              variant="tab"
              size="sm"
              role="radio"
              aria-checked={props.view() === v.id}
              tabIndex={props.view() === v.id ? 0 : -1}
              active={props.view() === v.id}
              class="gap-1.5 px-2"
              title={v.label}
              data-view-option={v.id}
              onClick={() => props.onViewChange(v.id)}
            >
              <v.icon size={13} aria-hidden="true" />
              {/* Icons alone when the toolbar is narrow; the title keeps the name. */}
              <span class="plc-view-label">{v.label}</span>
            </Button>
          )}
        </For>
      </div>

      <ViewToolSlot />
      <div class="min-w-0 flex-1" />

      {/* Changes and Flows color by their own rules, and Capabilities by its lenses: none use these two. */}
      <Show when={props.view() !== "changes" && props.view() !== "capabilities" && props.view() !== "flows" && props.view() !== "journeys"}>
      {/* Filters */}
      <div class="shrink-0">
        <FileTypeFilter
          data={props.data}
          activeExtensions={props.activeExtensions()}
          onToggleExtension={props.onToggleExtension}
          onClearExtensions={props.onClearExtensions}
          maxLoc={props.maxLoc()}
          onMaxLocChange={props.onMaxLocChange}
        />
      </div>

      {/* Trial looks for the map surface. */}
      <Show when={props.view() === "treemap"}>
        <select
          aria-label="Treemap style"
          title="Treemap style"
          class="h-7 shrink-0 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface)] px-1.5 text-xs text-[var(--plc-on-surface)]"
          value={artStyleId()}
          onChange={(e) => setArtStyleId(e.currentTarget.value as ArtStyleId)}
        >
          <For each={ART_STYLES}>{(s) => <option value={s.id}>{s.label}</option>}</For>
        </select>
      </Show>

      {/* Color Metric (linked to Hot Spot metrics) */}
      <div
        class="relative flex min-w-[5.5rem] items-center gap-1.5"
        onMouseEnter={() => props.setShowLegend(true)}
        onMouseLeave={() => props.setShowLegend(false)}
      >
        <MetricPicker
          prefix="Color"
          placement="bottom-end"
          selected={props.primaryMetricId()}
          onChange={props.setMetric}
          onOpenChange={props.setShowMetricPopover}
          class="max-w-[220px]"
        />
      </div>
      </Show>

      {/* Legend: shown while hovering the Color control */}
      <Show when={props.showLegend() && !isAnyPopoverOpen()}>
        <div class="plc-floating pointer-events-none absolute right-3 top-11 z-50 w-56 rounded-lg border p-3 text-xs">
          <div class="mb-2 font-semibold text-[var(--plc-on-surface)]">
            {metricLabel(props.primaryMetricId())}
          </div>
          <div
            class="h-2.5 rounded-full border border-[var(--plc-border)]"
            style={{ background: TREEMAP_GRADIENT }}
          />
          <div class="mt-1 flex justify-between text-[11px] text-[var(--plc-on-subtle)]">
            <span>Fine</span>
            <span>Needs attention</span>
          </div>
          <div class="mt-2 flex items-center gap-1.5 text-[11px] text-[var(--plc-on-subtle)]">
            <span
              aria-hidden="true"
              class="inline-block h-2.5 w-4 rounded-sm border border-[var(--plc-border)]"
              style={{ background: TREEMAP_NA_BACKGROUND }}
            />
            N/A: doesn't apply, skipped, or failed
          </div>
        </div>
      </Show>
    </div>
  );
}
