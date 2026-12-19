import { naReasonFor } from "../../utils/metricsStore";
import type { CheckKind } from "../../services/scanJobs";

export const STATE_METRIC = "dataflow_implicit_state";
export const RENDER_METRICS = [
  "dataflow_impossible_defenses",
  "dataflow_repeated_forks",
  "dataflow_relay_hops",
  "dataflow_fan_out",
  "dataflow_representation_changes",
  "dataflow_path_depth",
];

export type Offer = { kind: CheckKind; refresh: boolean };

/**
 * The checks this file's N/A rows can be filled by: a row waits on a check only when the server says
 * it was never run ("Not checked yet") or ran on older source. Any other reason (a Python file, a
 * test, a declaration file, an engine failure) offers nothing.
 */
export function offeredChecks(metrics: Parameters<typeof naReasonFor>[0]): Offer[] {
  const waits = (ids: string[]) => {
    const reasons = ids.map((id) => naReasonFor(metrics, id));
    const open = reasons.filter((r) => r.startsWith("Not checked yet") || r.startsWith("Checked on older source"));
    return open.length ? { refresh: open.every((r) => r.startsWith("Checked on older source")) } : null;
  };
  const out: Offer[] = [];
  const state = waits([STATE_METRIC]);
  if (state) out.push({ kind: "state", ...state });
  const render = waits(RENDER_METRICS);
  if (render) out.push({ kind: "render", ...render });
  return out;
}
