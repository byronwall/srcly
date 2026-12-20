import { createSignal, For } from "solid-js";
import { Blocks, ChartScatter, GitCommitHorizontal, GitFork, LayoutGrid, Route, Waypoints } from "lucide-solid";
import { Button } from "../components/ui/Button";
import { segmentedKeyDown } from "../components/ui/segmentedKeys";
import type { View } from "./location";
import { go, location } from "./store";

const VIEWS: { id: View; label: string; icon: typeof GitFork }[] = [
  { id: "capabilities", label: "Capabilities", icon: Blocks },
  { id: "treemap", label: "Treemap", icon: LayoutGrid },
  { id: "graph", label: "Graph", icon: GitFork },
  { id: "scatter", label: "2x2", icon: ChartScatter },
  { id: "changes", label: "Changes", icon: GitCommitHorizontal },
  { id: "flows", label: "Flows", icon: Waypoints },
  { id: "journeys", label: "Journeys", icon: Route },
];

// The treemap reads the capabilities map; it says here once the map was read (a map, or none yet),
// so the Capabilities tab is offered.
const [capabilitiesOffered, setCapabilitiesOffered] = createSignal(false);
export { setCapabilitiesOffered };

/**
 * How you look at the codebase: the app's top row, beside the repo. It stays put in every view, so
 * switching views never moves it.
 */
export default function ViewTabs() {
  const views = () => VIEWS.filter((v) => v.id !== "capabilities" || capabilitiesOffered());
  const ids = () => views().map((v) => v.id);
  const pick = (view: View) => go({ view, pinned: view === "treemap" });
  return (
    <div
      role="radiogroup"
      aria-label="View"
      onKeyDown={(e) => segmentedKeyDown(e, ids(), location().view, pick)}
      class="flex shrink-0 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface-muted)] p-0.5"
    >
      <For each={views()}>
        {(v) => (
          <Button
            variant="tab"
            size="sm"
            role="radio"
            aria-checked={location().view === v.id}
            tabIndex={location().view === v.id ? 0 : -1}
            active={location().view === v.id}
            class="gap-1.5 px-2"
            title={v.label}
            data-view-option={v.id}
            onClick={() => pick(v.id)}
          >
            <v.icon size={13} aria-hidden="true" />
            {/* Icons alone when the window is narrow; the title keeps the name. */}
            <span class="plc-view-label">{v.label}</span>
          </Button>
        )}
      </For>
    </div>
  );
}
