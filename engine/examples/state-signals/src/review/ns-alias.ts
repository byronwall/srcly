// Rule A through a namespace import and a local alias: `p` is `state.panel`,
// a variable, so its three fields stay three slots of one cluster.
import * as state from "./ns-state";

export function showPanel(width: number) {
  const p = state.panel;
  p.open = true;
  p.width = width;
  p.pinned = false;
}

export function hidePanel() {
  const p = state.panel;
  p.open = false;
  p.width = 0;
}

export function pinPanel() {
  const p = state.panel;
  p.pinned = true;
  p.open = true;
}
