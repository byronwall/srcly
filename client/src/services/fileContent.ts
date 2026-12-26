export async function fetchFileContent(args: {
  path: string;
  /** Read the file from this git commit instead of the disk. */
  ref?: string | null;
  repoRoot?: string;
  fetchImpl?: typeof fetch;
  signal?: AbortSignal;
}): Promise<string> {
  const fetchImpl = args.fetchImpl ?? fetch;
  const query = new URLSearchParams({ path: args.path });
  if (args.ref) {
    query.set("ref", args.ref);
    if (args.repoRoot) query.set("repoRoot", args.repoRoot);
  }
  const res = await fetchImpl(`/api/files/content?${query}`, {
    signal: args.signal,
  });
  if (!res.ok) {
    throw new Error(`Failed to load file: ${res.status} ${res.statusText}`);
  }
  return await res.text();
}



/** Where each metric fires in the file (see `utils/metricMarkers`). */
export async function fetchFileMarkers(args: {
  path: string;
  ref?: string | null;
  /** The scan root for live source; the worktree root at a `ref`. */
  repoRoot?: string;
  /** The scan on screen: the findings marks come from its own checks. */
  scan?: string | null;
  /** The saved implicit-state run behind the scan's tree (`state_snapshot`): marks come from that run only. */
  stateSnapshot?: string;
  /** The saved data-flow facts run behind the tree (`facts_snapshot`): the dropped-promise and defense marks come from it. */
  factsSnapshot?: string;
  signal?: AbortSignal;
}): Promise<Record<string, { line: number; end_line: number; note: string }[]>> {
  const query = new URLSearchParams({ path: args.path });
  if (args.ref) {
    query.set("ref", args.ref);
    if (args.repoRoot) query.set("repoRoot", args.repoRoot);
  } else {
    if (args.scan) query.set("scan", args.scan);
    if (args.repoRoot) {
      query.set("root", args.repoRoot);
      if (args.stateSnapshot) query.set("stateSnapshot", args.stateSnapshot);
      if (args.factsSnapshot) query.set("factsSnapshot", args.factsSnapshot);
    }
  }
  const res = await fetch(`/api/files/markers?${query}`, { signal: args.signal });
  if (!res.ok) throw new Error(`Failed to locate metrics: ${res.status} ${res.statusText}`);
  const body = await res.json();
  return body.markers ?? {};
}
