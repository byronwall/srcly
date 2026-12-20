import { SIG_KEY } from "./cutoffs";
/**
 * Dev-only agreement check (`?signalcheck`): the sidebar's chip and the
 * treemap's tile must give every drawn unit the same mention. Each side
 * reports a map from the unit's name path (from the scope root) to its fill
 * ("" when calm); the result lands on `<html data-signal-check>`.
 * `?signalcheck=mutate` drops one sidebar mention to prove the check fails.
 */
const mode = import.meta.env.DEV ? new URLSearchParams(window.location.search).get("signalcheck") : null;
export const signalCheckOn = mode !== null;

/** A node's step in a unit's key: its name, plus its first line, since JSX callbacks share names. */
// The scan key when the node has one (siblings can share a name and a line), else name@line.
export const signalKey = (node: any) => node?.[SIG_KEY] ?? `${node?.name ?? ""}${node?.start_line ? `@${node.start_line}` : ""}`;

const sides: { sidebar?: Map<string, string>; treemap?: Map<string, string> } = {};
let folded: { groups: number; misses: string[] } = { groups: 0, misses: [] };

/** `groups`: the sidebar's folded rows, and the ones whose chip is not their worst member's. */
export function reportSignals(side: "sidebar" | "treemap", map: Map<string, string>, groups?: { groups: number; misses: string[] }) {
  if (!signalCheckOn) return;
  sides[side] = map;
  if (groups) folded = groups;
  const { treemap } = sides;
  let sidebar = sides.sidebar;
  if (!sidebar || !treemap) return;
  let planted = false;
  if (mode === "mutate") {
    // Drop the sidebar's mention of the first unit the treemap flags.
    const hit = [...treemap].find(([, fill]) => fill);
    if (hit) (sidebar = new Map(sidebar).set(hit[0], "")), (planted = true);
  }
  const misses = [...treemap].filter(([key, fill]) => (sidebar.get(key) ?? "") !== fill);
  const flagged = [...treemap.values()].filter(Boolean).length;
  const sidebarFlagged = [...sidebar.values()].filter(Boolean).length;
  // An empty comparison is not agreement: a map that draws no unit while the
  // sidebar flags some, or a mutation with nothing to plant, fails.
  const empty = treemap.size === 0 && sidebarFlagged > 0;
  const fail = misses.length > 0 || empty || (mode === "mutate" && !planted) || folded.misses.length > 0;
  document.documentElement.dataset.signalCheck =
    `${fail ? "FAIL" : "ok"} units=${treemap.size} flagged=${flagged} sidebarFlagged=${sidebarFlagged} mismatches=${misses.length}` +
    ` groups=${folded.groups} groupMismatches=${folded.misses.length}` +
    (folded.misses.length ? ` groupFirst=${folded.misses.slice(0, 3).join(",")}` : "") +
    (empty ? " treemap-reported-no-units" : "") +
    (mode === "mutate" && !planted ? " nothing-to-mutate" : "") +
    (misses.length
      ? ` first=${misses.slice(0, 3).map(([k, fill]) => `${k} treemap:${fill || "calm"} sidebar:${sidebar.get(k) || "calm"}`).join(", ")}`
      : "");
}
