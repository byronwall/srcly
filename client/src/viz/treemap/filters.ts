import { createSignal } from "solid-js";

/**
 * The treemap's own filters (extensions, a LOC cap). They live outside the
 * component so App can build the color cutoffs from the same files the
 * treemap draws: a filtered-out file must not push a drawn one off red.
 */
export const [activeExtensions, setActiveExtensions] = createSignal<string[]>([]);
export const [maxLoc, setMaxLoc] = createSignal<number | undefined>(undefined);
