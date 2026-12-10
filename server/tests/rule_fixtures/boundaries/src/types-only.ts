// Not found: Panel and render are used only as types, with no `type` keyword, so the import is erased.
import { Panel, render } from "./ui/panel";

export const describe = (p: Panel): string => p.title;
export type Render = typeof render;
export type { Panel };
