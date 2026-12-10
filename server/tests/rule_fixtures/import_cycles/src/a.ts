// Found: a, b and c import each other. Removing the imports of "./b" (lines 2 and 3) breaks both loops.
import { b } from "./b";
import { both } from "./b";

export const a = () => b() + 1;
export const all = () => both();
