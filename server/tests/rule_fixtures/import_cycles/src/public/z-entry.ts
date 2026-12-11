// Not the cut: this import also feeds a public re-export (`export { Panel }`), though Panel is used here too.
import { Panel } from "./a-panel";
export { Panel };
export function panelFactory() {
  return Panel;
}
