// Compare payload contract (server/app/services/compare/service.py + diff.py).

import type { DependencyGraphContract } from "../viz/deps/contract";

export type ChangeStatus = "added" | "removed" | "modified" | "renamed";
export type Verdict = "better" | "worse" | "neutral" | "same";
export type MetricDirection = "lower" | "higher" | "neutral";

export interface CompareMetricDef {
  name: string;
  direction: MetricDirection;
  aggregation: "sum" | "max" | "mean";
  source: "tree" | "graph";
}

export interface MetricDelta {
  before: number | null;
  after: number | null;
  delta: number;
  verdict: Verdict;
}

export interface CompareFile {
  path: string;
  oldPath?: string;
  status: ChangeStatus;
  additions: number;
  deletions: number;
  analyzed: boolean;
  before: Record<string, number | null> | null;
  after: Record<string, number | null> | null;
  deltas: Record<string, MetricDelta>;
  /** Metrics measured on one side only: a coverage change, with no delta. */
  coverage?: { lost: string[]; gained: string[] };
  /** Listed but not judged: every delta is neutral, and the file is in no total. */
  fileClass?: "generated" | "vendored";
}

export interface CompareEdge {
  source: string;
  target: string;
  external: boolean;
  crossFolder: boolean;
}

/** Totals leave out coverage changes; `delta` is null when a side has no measured value. */
export interface MetricTotal {
  before: number | null;
  after: number | null;
  delta: number | null;
  verdict: Verdict;
  filesBetter: number;
  filesWorse: number;
  coverageLost: number;
  coverageGained: number;
}

/** PR context on a side resolved from `pr:<n>` or an `auto` base that found the head's PR. */
export interface ComparePrMeta {
  number: number;
  title: string;
  url: string;
  headRefName: string;
  baseRefName: string;
  author: string;
  isDraft: boolean;
  changedFiles: number | null;
}

export interface CompareSideMeta {
  pr?: ComparePrMeta;
  /** Another worktree's directory when this side is its files on disk. */
  dir?: string;
  ref: string;
  sha: string | null;
  label: string;
  subject: string;
  filesTotal: number;
  scanSeconds: number;
  cached: boolean;
}

/** Analysis tree node (models.py:Node) with repo-relative paths. */
export interface TreeNode {
  name: string;
  type: "folder" | "file" | "function" | "code_fragment" | string;
  path: string;
  metrics: Record<string, number | string>;
  children?: TreeNode[];
  start_line?: number;
  end_line?: number;
}

export interface ComparePayload {
  format: number;
  /** Seconds per phase and per side step (see `CompareTimings` in api.ts). */
  timings?: { phases?: Record<string, number>; base?: Record<string, number>; head?: Record<string, number> };
  repo: { root: string; name: string };
  base: CompareSideMeta;
  head: CompareSideMeta;
  metrics: CompareMetricDef[];
  files: CompareFile[];
  edges: { added: CompareEdge[]; removed: CompareEdge[] };
  summary: {
    files: Record<ChangeStatus | "total" | "unjudged", number>;
    lines: { additions: number; deletions: number };
    coverage: { filesLost: number; filesGained: number };
    metrics: Record<string, MetricTotal>;
    net: Record<Verdict, number>;
    edges: { added: number; removed: number; crossFolderAdded: number; crossFolderRemoved: number };
  };
  trees?: { base: TreeNode; head: TreeNode };
  graphs?: { base: DependencyGraphContract; head: DependencyGraphContract };
}
