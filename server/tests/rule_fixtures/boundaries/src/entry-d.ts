// "entries use no core internals": in both findings, since it imports two internal files to move.
import { chartFor, compile } from "./core/api";

export const d = () => chartFor(compile("d"));
