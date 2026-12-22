import type { App } from "../../../harness/types.ts";
import { app as mockup } from "../mockup/cases.ts";
import { cases as fields } from "../fields/cases.ts";

/** Today's page as a mockup: the same saved screens, with no fix. The case is the one the real page fails, unchanged, golden walk and all. */
export const cases = fields.filter((c) => c.id === "written-answers");
export const app: App = { ...mockup, serve: (ctx) => { const s = mockup.serve(ctx); return { ...s, env: { ...s.env, MOCK: "../mockup-today/mock.js" } }; } };
