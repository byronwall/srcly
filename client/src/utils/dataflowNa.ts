import { scanStore } from "../state/scanStore";
import { dataflowAction, isDataflowMetric, type MetricId } from "./metricsStore";

type TreeNode = { children?: TreeNode[]; metrics?: { na_reasons?: Record<string, string> | null } };

/** What the data-flow metric's N/A cells wait on: a running check, a check to run, or nothing the user can act on. */
export type NaNote = { kind: "calculating" | "run" | "plain"; text: string };

const cache = new WeakMap<object, Map<string, NaNote>>();

function note(root: TreeNode, id: MetricId): NaNote {
  const counts = new Map<string, number>();
  const stack = [root];
  while (stack.length) {
    const n = stack.pop()!;
    const r = n.metrics?.na_reasons?.[id];
    if (r) counts.set(r, (counts.get(r) ?? 0) + 1);
    if (n.children) stack.push(...n.children);
  }
  const reasons = [...counts.keys()];
  const calc = reasons.find((r) => r.startsWith("Calculating"));
  if (calc) return { kind: "calculating", text: calc };
  const open = reasons.find((r) => r.startsWith("Not checked yet") || r.startsWith("Checked on older source"));
  if (open) return { kind: "run", text: open };
  const top = [...counts].sort((a, b) => b[1] - a[1])[0];
  return { kind: "plain", text: top?.[0] ?? "" };
}

/** Why the data-flow metric `id` is N/A in `root` (default: the whole scan), from the reasons the files carry. */
export function naNote(id: MetricId, root: TreeNode | null | undefined = scanStore.data()): NaNote {
  if (!root || !isDataflowMetric(id)) return { kind: "plain", text: "" };
  let byId = cache.get(root);
  if (!byId) cache.set(root, (byId = new Map()));
  let n = byId.get(id);
  if (!n) byId.set(id, (n = note(root, id)));
  return n;
}

/** The legend's N/A label: "N/A", plus what the N/A cells wait on when that is a check. */
export function naLegendLabel(id: MetricId, root?: TreeNode | null): string {
  const n = naNote(id, root);
  return n.kind === "calculating" ? "N/A · calculating" : n.kind === "run" ? `N/A · ${dataflowAction(id)}` : "N/A";
}

/** The short tail for one node's N/A value, from the reason that node carries. */
export function naTail(id: MetricId, reason: string): string {
  if (reason.startsWith("Calculating")) return "calculating";
  return reason.startsWith("Not checked yet") || reason.startsWith("Checked on older source") ? dataflowAction(id) : "";
}
