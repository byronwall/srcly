// Found: moving ALPHA out of alpha.ts (3 import statements) beats moving BETA and BETA_EXTRA out of
// beta.ts: only 2 files import them, but in 4 statements.
import { BETA } from "./beta";
import { BETA_EXTRA } from "./beta";
import { GAMMA } from "./gamma";

export const ALPHA = 1;
export const alpha = () => BETA + GAMMA;
export const extra = () => BETA_EXTRA;
