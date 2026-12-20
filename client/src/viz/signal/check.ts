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
export const signalKey = (node: any) => `${node?.name ?? ""}${node?.start_line ? `@${node.start_line}` : ""}`;

const sides: { sidebar?: Map<string, string>; treemap?: Map<string, string> } = {};

export function reportSignals(side: "sidebar" | "treemap", map: Map<string, string>) {
  if (!signalCheckOn) return;
  sides[side] = map;
  const { treemap } = sides;
  let sidebar = sides.sidebar;
  if (!sidebar || !treemap) return;
  if (mode === "mutate") {
    // Drop the sidebar's mention of the first unit the treemap flags.
    const hit = [...treemap].find(([, fill]) => fill);
    if (hit) sidebar = new Map(sidebar).set(hit[0], "");
  }
  const misses = [...treemap].filter(([key, fill]) => (sidebar.get(key) ?? "") !== fill);
  const flagged = [...treemap.values()].filter(Boolean).length;
  document.documentElement.dataset.signalCheck =
    `units=${treemap.size} flagged=${flagged} mismatches=${misses.length}` +
    (misses.length
      ? ` first=${misses.slice(0, 3).map(([k, fill]) => `${k} treemap:${fill || "calm"} sidebar:${sidebar.get(k) || "calm"}`).join(", ")}`
      : "");
}
