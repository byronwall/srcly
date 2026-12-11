// Found: moving cellFlow out of cells.ts would not break the cycle (it calls rowPaths, which imports flows.ts),
// so the rule names one import instead.
import { flow } from "./flows";
import { helper } from "./support";
function rowPaths() {
  return flow();
}
export function cellFlow() {
  return rowPaths() + helper();
}
