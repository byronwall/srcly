// Found: a, b and c import each other. Removing this import of "./b" breaks both loops (a → b → a, a → b → c → a).
import { b } from "./b";

export const a = () => b() + 1;
