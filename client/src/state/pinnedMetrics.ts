import { createSignal } from "solid-js";
import type { MetricId } from "../utils/metricsStore";

const KEY = "srcly.pinnedMetrics";
/** The five a first-time user sees: what most reviews of a codebase start with. */
export const DEFAULT_PINNED: MetricId[] = ["complexity", "cognitive_complexity", "loc", "churn_lines", "comment_noise"];

function load(): MetricId[] {
  try {
    const raw = JSON.parse(window.localStorage.getItem(KEY) ?? "null");
    if (Array.isArray(raw) && raw.every((x) => typeof x === "string")) return raw;
  } catch {
    // Unreadable or no storage: use the defaults.
  }
  return DEFAULT_PINNED;
}

const [pinned, setPinned] = createSignal<MetricId[]>(load());

/** The metrics the user cares about most: shown in the hover card, the inspector and the tree table. One list for every repo. */
export const pinnedMetrics = pinned;

export const isPinned = (id: MetricId): boolean => pinned().includes(id);

export function togglePinned(id: MetricId): void {
  const next = isPinned(id) ? pinned().filter((m) => m !== id) : [...pinned(), id];
  setPinned(next);
  try {
    window.localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // The pin still holds for this session.
  }
}
