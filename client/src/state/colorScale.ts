import { createSignal } from "solid-js";

const KEY = "srcly.colorScale";

/** What red and yellow are ranked against: every file of the repo, or only what the view shows. */
export type ColorScale = "repo" | "view";

function load(): ColorScale {
  try {
    if (window.localStorage.getItem(KEY) === "view") return "view";
  } catch {
    // No storage: use the default.
  }
  return "repo";
}

const [scale, setScale] = createSignal<ColorScale>(load());

export const colorScale = scale;

export function setColorScale(next: ColorScale): void {
  setScale(next);
  try {
    window.localStorage.setItem(KEY, next);
  } catch {
    // The choice still holds for this session.
  }
}
