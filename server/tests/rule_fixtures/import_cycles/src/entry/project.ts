// Found: the cut is this import, not index.ts's re-export, though index.ts comes first by path.
import { Entry } from "./index";

export function Project() {
  return Entry();
}
