// Found: the cut is this import; view.ts reads LIMIT only inside a function.
import { LIMIT } from "./definition";

export function Chart() {
  return LIMIT;
}
