import { createSignal, For, Show } from "solid-js";
import { Blocks, ChartScatter, GitCommitHorizontal, GitFork, LayoutGrid, ListChecks, Route, Waypoints } from "lucide-solid";
import { scanStore } from "../state/scanStore";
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
  { id: "findings", label: "Findings", icon: ListChecks },
];

// The treemap reads the capabilities map; it says here once the map was read (a map, or none yet),
// so the Capabilities tab is offered.
const [capabilitiesOffered, setCapabilitiesOffered] = createSignal(false);
export { setCapabilitiesOffered };

/**
 * How you look at the codebase: the app's top row, beside the repo. It stays put in every view, so
 * switching views never moves it.
 */
/** The scan's finding count from its checks, or null while they run or when they did not. */
const findingCount = (): number | null => {
  const info = scanStore.data()?.findings as { status?: string; finding_count?: number } | undefined;
  return info?.status === "ok" && typeof info.finding_count === "number" ? info.finding_count : null;
};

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
            {/* The tab says what it holds before a click: the scan's finding count, once the checks finish. */}
            <Show when={v.id === "findings" && findingCount() !== null}>
              <span class="plc-data-sm tabular-nums text-[var(--plc-on-subtle)]" data-findings-tab-count>
                {findingCount()!.toLocaleString("en-US")}
              </span>
            </Show>
          </Button>
        )}
      </For>
    </div>
  );
}
