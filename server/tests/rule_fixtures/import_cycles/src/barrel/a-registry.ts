// Not the cut: this one statement loads b-panel.ts and settings.ts through the barrel, and reads DEFAULT_SIZE while the file loads.
import { Panel, DEFAULT_SIZE } from "./index";
export const SIZE = DEFAULT_SIZE;
export function make() {
  return Panel;
}
