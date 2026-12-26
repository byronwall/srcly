import { createEffect, createSignal, onCleanup } from "solid-js";
import { fetchFileMarkers } from "../services/fileContent";
import { scanStore } from "../state/scanStore";
import type { MetricMarkers } from "../utils/metricMarkers";

/** The lines behind each metric of the open file; null until loaded or on failure. */
export function useMetricMarkers(args: {
  filePath: () => string | null;
  gitRef?: () => string | null | undefined;
  repoRoot?: () => string | undefined;
  /** The saved implicit-state run behind the tree on screen. */
  stateSnapshot?: () => string | undefined;
  /** The saved data-flow facts run behind the tree on screen. */
  factsSnapshot?: () => string | undefined;
}) {
  const [markers, setMarkers] = createSignal<MetricMarkers | null>(null);

  createEffect(() => {
    const path = args.filePath();
    const ref = args.gitRef?.() ?? null;
    const repoRoot = args.repoRoot?.();
    const stateSnapshot = args.stateSnapshot?.();
    const factsSnapshot = args.factsSnapshot?.();
    const scan = scanStore.scanId();
    setMarkers(null);
    if (!path) return;
    const controller = new AbortController();
    fetchFileMarkers({ path, ref, repoRoot, scan, stateSnapshot, factsSnapshot, signal: controller.signal })
      .then((m) => !controller.signal.aborted && setMarkers(m))
      // Without markers the metrics still read; they just can't be overlaid.
      .catch(() => {});
    onCleanup(() => controller.abort());
  });

  return markers;
}
