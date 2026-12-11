// "entries use no core internals": its own finding, since it resolves to registry.ts, another file to move.
import { chartFor } from "./core/api";

export const b = () => chartFor("b");
