// Found, with bug stakes: entries() runs while this file loads (registry calls it), so it reads Panel then.
import { Panel } from "./z-panel";
function entries() {
  return { component: Panel };
}
export const registry = entries();
