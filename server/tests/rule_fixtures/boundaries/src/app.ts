// Found by "the app goes through no core barrel": the import names src/core/index.ts, which passes compile through.
import { compile } from "./core";

export const start = () => compile("q");
