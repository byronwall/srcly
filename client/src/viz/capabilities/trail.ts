import { createSignal } from "solid-js";

/**
 * Where you are in the capabilities map, for the app's one breadcrumb (`LocationBar`): the area
 * chain down to the selected capability, or to the zoomed area when nothing is selected. The view
 * owns the state and publishes it here; `go` moves there (null: all areas).
 */
export type CapTrail = {
  crumbs: { id: string; title: string }[];
  go: (id: string | null) => void;
  /** The repo's guides (`docs/capabilities/guides/`), the one shown, and how to pick one (null: the whole map). */
  guides?: { id: string; title: string }[];
  guide?: string | null;
  pickGuide?: (id: string | null) => void;
};

const [capTrail, setCapTrail] = createSignal<CapTrail | null>(null);
export { capTrail, setCapTrail };
