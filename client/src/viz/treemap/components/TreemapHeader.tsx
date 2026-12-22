import { Show, type Accessor } from "solid-js";
import FileTypeFilter from "../../../components/FileTypeFilter";
import type { View } from "../../../navigation/location";
import { PathCrumbs, pathShown, UpButton } from "../../../navigation/LocationBar";
import { ViewToolSlot } from "../../viewToolbar";

export type TreemapHeaderProps = {
  data: any;
  rootPath: string;

  activeExtensions: Accessor<string[]>;
  onToggleExtension: (ext: string) => void;
  onClearExtensions: () => void;

  maxLoc: Accessor<number | undefined>;
  onMaxLocChange: (v: number | undefined) => void;

  view: Accessor<View>;
};

/**
 * The view's toolbar, under the app's view tabs: the path at its left (where the view has one), the
 * view's own tools, the file filter, and Up at its right end. Capabilities with no map has nothing to
 * put here, so the row folds away and the start panel sits right under the tabs.
 */
export default function TreemapHeader(props: TreemapHeaderProps) {
  const empty = () => props.view() === "capabilities" && !pathShown();
  return (
    <div class="plc-toolbar plc-view-toolbar flex items-center gap-1.5 overflow-x-auto px-2 border-b scrollbar-hide" classList={{ hidden: empty() }}>
      <PathCrumbs rootPath={props.rootPath} />

      <ViewToolSlot />
      <div class="min-w-0 flex-1" />

      {/* The file filters pick files to draw: Changes, Flows, Journeys, Findings and Capabilities have their own selections. */}
      <Show when={props.view() !== "changes" && props.view() !== "capabilities" && props.view() !== "flows" && props.view() !== "journeys" && props.view() !== "findings"}>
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
      <UpButton rootPath={props.rootPath} />
    </div>
  );
}
