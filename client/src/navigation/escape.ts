import { onCleanup, onMount } from "solid-js";
import { readCompareParam } from "../compare/api";

/**
 * Runs `step` on an Escape that belongs to the view itself: not one a dialog (the code view), a menu
 * or a field takes, and not one pressed in Compare, which hides the view but keeps it mounted.
 */
export function useViewEscape(step: () => void) {
  onMount(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || readCompareParam()) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      if (e.target instanceof HTMLElement && e.target.closest("input, textarea, select, [contenteditable]")) return;
      step();
    };
    window.addEventListener("keydown", onKey);
    onCleanup(() => window.removeEventListener("keydown", onKey));
  });
}
