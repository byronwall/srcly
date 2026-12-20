import { For, Show, type Accessor } from "solid-js";
import { Blocks, ChartScatter, GitCommitHorizontal, GitFork, LayoutGrid, Route, Waypoints } from "lucide-solid";
import FileTypeFilter from "../../../components/FileTypeFilter";
import type { View } from "../../../navigation/location";
import { ViewToolSlot } from "../../viewToolbar";
import { Button } from "../../../components/ui/Button";
import { segmentedKeyDown } from "../../../components/ui/segmentedKeys";

export type TreemapHeaderProps = {
  data: any;

  activeExtensions: Accessor<string[]>;
  onToggleExtension: (ext: string) => void;
  onClearExtensions: () => void;

  maxLoc: Accessor<number | undefined>;
  onMaxLocChange: (v: number | undefined) => void;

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

      {/* The file filters pick files to draw: Changes, Flows, Journeys and Capabilities have their own selections. */}
      <Show when={props.view() !== "changes" && props.view() !== "capabilities" && props.view() !== "flows" && props.view() !== "journeys"}>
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
      </Show>
    </div>
  );
}
