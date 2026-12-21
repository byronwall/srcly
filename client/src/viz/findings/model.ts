// The Findings view's data: GET /api/scans/{id}/findings/rows (server/app/services/findings/surface.py).
import { naReasonFor, type FindingsTool } from "../../utils/metricsStore";
import { resolveTreeAt } from "../../navigation/resolveTree";

export type Stakes = "bug" | "dead" | "style";
export const STAKES: { id: Stakes; label: string; hint: string }[] = [
  { id: "bug", label: "Bug", hint: "Likely wrong at run time when the finding is right" },
  { id: "dead", label: "Dead", hint: "Code nothing needs: unused, unreachable or always the same" },
  { id: "style", label: "Style", hint: "Works, but costs reading or changing it" },
];

/** One place a finding names, relative to the scan root; `inside` is false for a file outside it. */
export interface Site {
  path: string;
  line: number;
  inside: boolean;
}

/** One finding, ranked as `srcly findings` ranks it. */
export interface FindingRow {
  /** The finding's index in the scan's result: two findings on one line are two ids. */
  id: number;
  path: string;
  line: number;
  column: number;
  rule: string;
  severity: "error" | "warning";
  tool: string;
  message: string;
  confidence: "high" | "medium" | "low";
  why: string;
  stakes: Stakes;
  /** Why it ranks last (a test or docs folder); empty when it does not. */
  pushed_down: string;
  source: "checks" | "dataflow";
  sites: Site[];
  /** The entries directly inside the view's folder that hold this finding, each once. */
  under: string[];
  /** Where a click opens: its own line when in scope, else its first site in scope; null outside the scan. */
  open: { path: string; line: number } | null;
  has_safe_fix: boolean;
  /** Names no scanned file (a git-ignored file a checker read, a file outside the root): listed at the root only, in no total. */
  outside: boolean;
}

export interface RuleEntry {
  rule: string;
  stakes: Stakes;
  source: "checks" | "dataflow";
  /** Its findings on scanned files: the tree's count, and the rule column's at the root. */
  count: number;
  /** Its findings on files the scan skips: listed, in no count. */
  outside: number;
  /** `ran` is a complete count; anything else names why in `reason`. */
  status: string;
  reason: string;
}

export interface FindingsPayload {
  status: "ok" | "running" | "na";
  reason: string;
  at: string;
  /** The checks' findings found here (the tree's count); null until the checks finish. */
  total: number | null;
  /** The findings listed here (checks' and data flow's) that name no scanned file, so the tree (and every total) has none of them. */
  outside: number;
  /** Every checker that could report one ran in full. */
  complete: boolean;
  levels: Partial<Record<Stakes, number>>;
  checks: FindingsTool[];
  not_checked: { checker: string; reason: string }[];
  /** Saved data-flow findings for these files: `ok` with their subtotal here, or N/A naming why (never run, older source). */
  dataflow: { status: "ok" | "na"; reason: string; total: number | null };
  rules: RuleEntry[];
  rows: FindingRow[];
}

export async function fetchFindingRows(scanId: string, at: string): Promise<FindingsPayload> {
  const res = await fetch(`/api/scans/${encodeURIComponent(scanId)}/findings/rows?at=${encodeURIComponent(at)}`);
  if (!res.ok) throw new Error(`Couldn't read the findings (${res.status})`);
  return (await res.json()) as FindingsPayload;
}

type TreeNode = { path?: string; name?: string; children?: TreeNode[]; metrics?: Record<string, unknown> };

/**
 * Why `metric` is N/A on the scan tree's node at `at`, or null when the tree measured it there (or has no node).
 * The view reads it so a scope the checks never covered shows its reason, never "0 findings": the tree decides.
 */
export function naAt(tree: TreeNode | null | undefined, at: string, metric: string): string | null {
  if (!tree) return null;
  const hit = resolveTreeAt(tree as TreeNode & { path: string }, tree.path ?? "", at);
  if (hit.match !== "exact") return null;
  const metrics = hit.node.metrics as Parameters<typeof naReasonFor>[0] & Record<string, unknown>;
  return typeof metrics?.[metric] === "number" ? null : naReasonFor(metrics, metric) || "Not measured here";
}

/**
 * How many findings of a rule (and stakes) each file and folder holds, relative to the scan root, and where
 * nothing could report the rule (`na`: path → why; N/A there, never 0). Null while the checks run.
 */
export interface FindingCounts {
  counts: Record<string, number>;
  na: Record<string, string>;
}

export async function fetchFindingCounts(scanId: string, rule: string, stakes: string): Promise<FindingCounts | null> {
  const q = new URLSearchParams({ rule, stakes });
  const res = await fetch(`/api/scans/${encodeURIComponent(scanId)}/findings/counts?${q}`);
  if (!res.ok) throw new Error(`Couldn't read the finding counts (${res.status})`);
  const body = (await res.json()) as { counts: Record<string, number> | null; na?: Record<string, string> };
  return body.counts ? { counts: body.counts, na: body.na ?? {} } : null;
}

/** The folder a location's `at` names: a file's scope (`a.ts#fn`) scopes to its file. */
export const scopeOf = (at: string) => at.split("#")[0];

/** How many of `rows` sit in each entry one level below the folder, most first: a shared finding counts in each, once. */
export function byFolder(rows: FindingRow[]): { name: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const r of rows) for (const name of r.under) counts.set(name, (counts.get(name) ?? 0) + 1);
  return [...counts].map(([name, count]) => ({ name, count })).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

/** The rows a rule and stakes pick leaves: the picked rule's rows at the picked level, or every row of the level. */
export function filterRows(rows: FindingRow[], rule?: string, stakes?: string): FindingRow[] {
  return rows.filter((r) => (!rule || r.rule === rule) && (!stakes || r.stakes === stakes));
}
