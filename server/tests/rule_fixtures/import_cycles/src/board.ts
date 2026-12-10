// Found: "./panel" loads panel/index.ts, which loads chart.ts, which imports board.ts back.
import { table } from "./panel";

export const board = () => table();
