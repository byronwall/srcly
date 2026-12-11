// Not the cut: it registers the widget. It reads Widget while it loads, and widget.ts declares Widget
// with `const`, so when widget.ts loads first Widget is not set yet: the cycle has bug stakes.
import { Widget } from "./widget";

export const SIZE = 2;
export const definition = { component: Widget };
