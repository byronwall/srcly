// Found: no one import breaks this cycle. Moving beta out of beta.ts (2 imports) breaks it, and so does moving alpha
// out of alpha.ts (3 imports); the cut with fewer imports wins, though alpha.ts comes first by path.
import { beta } from "./beta";
import { gamma } from "./gamma";

export const alpha = () => beta() + gamma();
