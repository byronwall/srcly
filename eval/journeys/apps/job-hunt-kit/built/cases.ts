import type { App } from "../../../harness/types.ts";
import { app as real } from "../cases.ts";

/** The mockup's case, on the app with the fix in it. */
export { cases } from "../mockup/cases.ts";
// The commit is on the fix's pull request. After a squash merge, use the commit on main.
export const app: App = { ...real, clone: "job-hunt-kit-built", commit: "11e178bf2c78debd51935cfe2511026027445436" };
