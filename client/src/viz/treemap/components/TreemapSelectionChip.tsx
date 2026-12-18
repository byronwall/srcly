import { Show } from "solid-js";
import { Code2, ZoomIn } from "lucide-solid";
import { canZoom } from "./TreemapInspector";

const btn =
  "flex h-6 items-center gap-1 rounded px-1.5 text-[11px] font-medium text-[var(--plc-on-muted)] transition-colors duration-150 hover:bg-[var(--plc-surface-hover)] hover:text-[var(--plc-on-surface)] active:bg-[var(--plc-surface-pressed)]";

/**
 * Open code and Zoom in, at the selected tile's top-right corner: the same actions as the inspector's, without
 * crossing to the far edge of a wide screen. A double-click does the same.
 */
export default function TreemapSelectionChip(props: {
  node: any;
  /** The tile's right edge and top, and the map's width and height, in map pixels. */
  x1: number;
  y0: number;
  width: number;
  height: number;
  onOpen: () => void;
  onZoom: () => void;
}) {
  const code = () => String(props.node?.type ?? "") !== "folder";
  return (
    <Show when={code() || canZoom(props.node)}>
      <div
        class="absolute z-10 flex items-center gap-0.5 rounded-md border border-[var(--plc-border)] bg-[var(--plc-surface)] p-px shadow-sm"
        style={{ right: `${Math.max(0, props.width - props.x1) + 2}px`, top: `${Math.min(props.y0 + 2, Math.max(0, props.height - 28))}px` }}
        data-treemap-chip=""
      >
        <Show when={code()}>
          <button type="button" class={btn} title="Open code (double-click)" onClick={props.onOpen} data-chip-open="">
            <Code2 size={12} aria-hidden="true" />
            Open
          </button>
        </Show>
        <Show when={canZoom(props.node)}>
          <button type="button" class={btn} title="Zoom in (double-click)" onClick={props.onZoom} data-chip-zoom="">
            <ZoomIn size={12} aria-hidden="true" />
            Zoom
          </button>
        </Show>
      </div>
    </Show>
  );
}
