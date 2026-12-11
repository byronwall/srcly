// Found: no one import breaks this cycle. Moving BETA out of beta.ts (2 imports) breaks it, and so does moving ALPHA
// out of alpha.ts (3 imports); the cut with fewer imports wins, though alpha.ts comes first by path.
import { BETA } from "./beta";
import { GAMMA } from "./gamma";

export const ALPHA = 1;
export const alpha = () => BETA + GAMMA;
