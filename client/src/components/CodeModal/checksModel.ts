import { metricDef, naReasonFor } from "../../utils/metricsStore";
import type { CheckKind } from "../../services/scanJobs";

export type Offer = { kind: CheckKind; refresh: boolean };

const CHECKS: CheckKind[] = ["facts", "render"];

/**
 * The checks this file's N/A rows can be filled by. The catalog says which check fills each metric
 * (`MetricDef.check`). A row waits on a check only when the server says it was never run ("Not checked
 * yet") or ran on older source. Any other reason (a Python file, a test, a declaration file, no JSX, an
 * engine failure) offers nothing.
 */
export function offeredChecks(metrics: Parameters<typeof naReasonFor>[0]): Offer[] {
  const out: Offer[] = [];
  for (const kind of CHECKS) {
    const reasons = Object.entries(metrics?.na_reasons ?? {})
      .filter(([id]) => metricDef(id)?.check === kind)
      .map(([, reason]) => reason);
    const open = reasons.filter((r) => r.startsWith("Not checked yet") || r.startsWith("Checked on older source"));
    if (open.length) out.push({ kind, refresh: open.every((r) => r.startsWith("Checked on older source")) });
  }
  return out;
}
