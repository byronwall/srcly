import { createSignal } from "solid-js";

/**
 * The treemap's own filters (extensions, a LOC cap). They live outside the
 * component so App can build the color cutoffs from the same files the
 * treemap draws: a filtered-out file must not push a drawn one off red.
 */
export const [activeExtensions, setActiveExtensions] = createSignal<string[]>([]);
export const [maxLoc, setMaxLoc] = createSignal<number | undefined>(undefined);

/**
 * The file filters for a treemap rooted at `root`. They pick files, so they
 * apply to a folder scope only; inside one file or function there is
 * nothing to pick. App (the cutoffs) and the treemap (its layout) both call
 * this, so they rank and draw the same files.
 */
export function fileFilters(root: { type?: string } | null | undefined): { extensions?: string[]; maxLoc?: number } {
  return root?.type === "folder" ? { extensions: activeExtensions(), maxLoc: maxLoc() } : {};
}
