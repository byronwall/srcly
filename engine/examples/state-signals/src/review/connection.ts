// Rule C with a writer in another file: `boot.ts` sets "booting" from top-level
// code. That writer is `<module>` at its own file and line, so it gets a mark.
import { createSignal } from "solid-js";

export const [phase, setPhase] = createSignal<string>("idle");

export function connect() {
  setPhase("connecting");
}

export function ready() {
  setPhase("open");
}

export function drop() {
  setPhase("closed");
}
