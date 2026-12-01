// Rule A: a local `const` alias of a module object is that object. `show` and
// `hide` write the panel through `p`, which does not shorten its life, so the
// three fields are one cluster written by three functions.
const panel = { open: false, width: 0, pinned: false };

export function show(width: number) {
  const p = panel;
  p.open = true;
  p.width = width;
  p.pinned = false;
}

export function hide() {
  const p = panel;
  p.open = false;
  p.width = 0;
}

export function pin() {
  panel.pinned = true;
  panel.open = true;
}

export const panelState = () => panel;
