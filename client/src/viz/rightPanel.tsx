import { createSignal, Show, type JSX } from "solid-js";
import { Portal } from "solid-js/web";

// The view area holds one slot for the active view's right panel, beside the whole view column, so
// every view's panel runs from under the app's tabs to the bottom, past the view's toolbar and key.
const [slot, setSlot] = createSignal<HTMLElement>();
const [width, setWidth] = createSignal(0);

/**
 * The view area's width: the view column plus its right panel. A view decides whether it is narrow by
 * this, never by its own width, which a docked panel takes from: that would flip the panel between
 * docked and laid over the view.
 */
export const viewAreaWidth = width;
export const setViewAreaWidth = setWidth;

/** The slot, in the view area's row. Laid out as its content: the panel is a direct item of the row. */
export const RightPanelSlot = () => <div ref={setSlot} class="contents [&>div]:contents" data-right-panel-slot />;

/**
 * Renders the view's right panel into the slot. With `inline` (a narrow view, where the panel lies over the
 * view or sits under it) it renders where it is written instead, below the view's own toolbar and key.
 */
export function RightPanel(props: { inline?: boolean; children: JSX.Element }) {
  return (
    <Show when={!props.inline && slot()} fallback={<Show when={props.inline}>{props.children}</Show>}>
      {(el) => <Portal mount={el()}>{props.children}</Portal>}
    </Show>
  );
}
