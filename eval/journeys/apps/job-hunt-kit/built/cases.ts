import type { App } from "../../../harness/types.ts";
import { app as real } from "../cases.ts";

/** The mockup's case, on the app with the fix in it. */
export { cases } from "../mockup/cases.ts";
// The fix as merged. The six recorded runs used 11e178b, before the text for a search with no dated answer changed.
export const app: App = { ...real, clone: "job-hunt-kit-built", commit: "85596cf4731ffb38efb17b77fac09e5ebff5ac76" };
