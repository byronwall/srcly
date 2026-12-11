// Found, with bug stakes: `export default buildPanel()` is set when its line runs, and a-setup.ts reads it while it loads.
import { registry } from "./a-setup";
function buildPanel() {
  return () => registry;
}
export default buildPanel();
