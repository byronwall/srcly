// One line under the map that says what every fill and mark means.

import { For, Show } from "solid-js";
import { metricLabel } from "../utils/metricsStore";
import { ADDED_OUTLINE, DELETED_FILL, NOT_MEASURED_FILL, REVERTED_FILL, STATE_GLYPH, STATE_LABEL, type Lens, type TileState } from "./colors";
import type { Cutoffs } from "../viz/signal/cutoffs";
import { CutoffLegend } from "../viz/signal/CutoffLegend";
import type { LensLayout } from "./urlState";

const STATES: { id: Exclude<TileState, "value">; fill: (lens: Lens) => string; outline?: string; hint: string }[] = [
  { id: "added", fill: () => "var(--plc-surface-muted)", outline: ADDED_OUTLINE, hint: "Not in the base. In a delta lens its value at head counts as a rise from nothing." },
  { id: "deleted", fill: () => DELETED_FILL, hint: "Not in the head. Its lines are the base's." },
  { id: "moved", fill: () => "var(--plc-surface-muted)", outline: "1px dashed rgba(15, 23, 42, 0.65)", hint: "The same symbol in another file, or in a renamed file" },
  { id: "reverted", fill: () => REVERTED_FILL, outline: "1px dashed var(--plc-on-disabled)", hint: "Changed in the window, then put back: the base and the head are equal" },
  { id: "not-measured", fill: () => NOT_MEASURED_FILL, hint: "No analyzer measures this metric here. It is not a zero." },
];

export default function Legend(props: { lens: Lens; layout: LensLayout; cutoffs: Cutoffs }) {
  return (
    <div class="flex min-h-[26px] shrink-0 flex-wrap items-center gap-x-4 gap-y-0.5 whitespace-nowrap border-t py-1 border-[var(--plc-border)] px-3 text-[11px] text-[var(--plc-on-muted)]" data-lens-legend={props.lens.color}>
      <CutoffLegend
        cutoffs={props.cutoffs}
        signed={props.lens.color === "delta"}
        title={`${metricLabel(props.lens.metric)} ${props.lens.color === "delta" ? "rise" : "now"}`}
        class="shrink-0"
      />
      <Show when={props.lens.color === "delta"}>
        <span class="shrink-0 text-[var(--plc-on-subtle)]" title="A fall is never colored: each tile prints its before → after">falls: as text</span>
      </Show>
      <For each={STATES}>
        {(s) => (
          <span class="flex shrink-0 items-center gap-1.5" title={s.hint} data-legend-state={s.id}>
            <span
              aria-hidden="true"
              class="flex h-3 w-[18px] items-center justify-center rounded-[2px] text-[10px] font-semibold leading-none text-[#0f172a] shadow-[inset_0_0_0_1px_rgba(15,23,42,0.12)]"
              style={{ background: s.fill(props.lens), outline: s.outline, "outline-offset": "-1px" }}
            >
              {STATE_GLYPH[s.id]}
            </span>
            {STATE_LABEL[s.id]}
          </span>
        )}
      </For>
      <span class="ml-auto text-[var(--plc-on-subtle)]">
        {props.layout === "edits" ? "Area is changed lines. Dots are commits that touched the chunk." : "Area is file LOC. Bands are edited chunks at their lines."}
      </span>
    </div>
  );
}
