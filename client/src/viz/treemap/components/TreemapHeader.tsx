import { For, Show, type Accessor } from "solid-js";
import { Blocks, ChartScatter, GitCommitHorizontal, GitFork, LayoutGrid, Route, Waypoints } from "lucide-solid";
import FileTypeFilter from "../../../components/FileTypeFilter";
import type { View } from "../../../navigation/location";
import { ViewToolSlot } from "../../viewToolbar";
import { Button } from "../../../components/ui/Button";
import { segmentedKeyDown } from "../../../components/ui/segmentedKeys";
import { PATH_VIEWS, PathCrumbs, UpButton } from "../../../navigation/LocationBar";

export type TreemapHeaderProps = {
  data: any;

  activeExtensions: Accessor<string[]>;
  onToggleExtension: (ext: string) => void;
  onClearExtensions: () => void;

  maxLoc: Accessor<number | undefined>;
  onMaxLocChange: (v: number | undefined) => void;

  view: Accessor<View>;
  rootPath: string;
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

/**
 * MOCKUP (TASK-0190): the view tabs, moved out of the view toolbar into the app's top bar. Labels always
 * show: the top bar is as wide as the window.
 */
export function ViewTabs(props: { view: Accessor<View>; onViewChange: (view: View) => void }) {
  const viewIds = () => VIEWS.map((v) => v.id);
  return (
    <div
      role="radiogroup"
      aria-label="View"
      onKeyDown={(e) => segmentedKeyDown(e, viewIds(), props.view(), props.onViewChange)}
      class="flex shrink-0 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface-muted)] p-0.5"
      data-view-tabs
    >
      <For each={VIEWS}>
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
            <span>{v.label}</span>
          </Button>
        )}
      </For>
    </div>
  );
}

/**
 * The view toolbar: the folder path at its left (path views only), the view's own tools, the file
 * filter, and Up at its right end (path views only).
 */
export default function TreemapHeader(props: TreemapHeaderProps) {
  const pathView = () => PATH_VIEWS.has(props.view());
  return (
    <div class="plc-toolbar plc-view-toolbar flex items-center gap-1.5 overflow-x-auto px-2 border-b scrollbar-hide">
      <Show when={pathView()}>
        <PathCrumbs rootPath={props.rootPath} />
      </Show>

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
      <Show when={pathView()}>
        <UpButton rootPath={props.rootPath} />
      </Show>
    </div>
  );
}
