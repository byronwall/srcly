// "entries use no core internals": one finding with entry-c.ts (both resolve to compile.ts), apart from entry-b.ts.
import { compile } from "./core/api";

export const a = () => compile("a");
