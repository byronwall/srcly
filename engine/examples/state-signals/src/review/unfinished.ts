// An unfinished edit: an alias that names itself. The rules still answer for
// every other file. (A type error on purpose; the fixture is never compiled.)
const view = { open: false };

export function toggle() {
  // @ts-expect-error -- the alias reads itself before it is declared
  const view = view.current;
  view.open = true;
}

export const shownView = () => view;
