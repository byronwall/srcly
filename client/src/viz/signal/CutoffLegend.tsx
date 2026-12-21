import { For, Show } from "solid-js";
import { dataflowAction, dataflowHint, formatMetricValue, metricDef } from "../../utils/metricsStore";
import { SIGNAL_FILL, type Cutoffs, type SignalBand } from "./cutoffs";
import { useCutoffs } from "./context";

const SWATCH: Record<SignalBand["signal"], string> = {
  red: SIGNAL_FILL.red,
  yellow: SIGNAL_FILL.yellow,
  calm: "#F7F5EF",
  na: "#ECE9E1",
};

/**
 * The scope's cutoffs as a key: what red and yellow mean here, with each
 * band's real range and count. Every surface that colors by the cutoffs can
 * show it, so a mention is always explained where it appears.
 */
export function CutoffLegend(props: {
  class?: string;
  /** Other cutoffs than the scope's (the Changes view's own selection). */
  cutoffs?: Cutoffs;
  /** Title after "Color ·"; defaults to the metric's short label. */
  title?: string;
  /** Values are changes: print a sign on a rise. */
  signed?: boolean;
  /** A Color picker sits before it and names the metric: leave the title out. */
  untitled?: boolean;
}) {
  const scope = useCutoffs();
  const cutoffs = () => props.cutoffs ?? scope();
  const def = () => metricDef(cutoffs().metricId);
  const fmt = (v: number | null) =>
    v === null ? "" : `${props.signed && v > 0 ? "+" : ""}${formatMetricValue(cutoffs().metricId, v)}`;
  const range = (b: SignalBand) =>
    b.signal === "na" ? "N/A" : b.min === b.max ? fmt(b.min) : `${fmt(b.min)}–${fmt(b.max)}`;
  return (
    <div
      data-cutoff-legend
      class={`flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--plc-on-muted)] ${props.class ?? ""}`}
    >
      <Show
        when={!props.untitled}
        fallback={<Show when={cutoffs().unit === "function"}><span class="text-[var(--plc-on-subtle)]">per function</span></Show>}
      >
        <span class="font-semibold uppercase tracking-wide text-[10px]" title={def()?.label}>
          Color · {props.title ?? def()?.short_label ?? cutoffs().metricId}
          <Show when={!props.title && cutoffs().unit === "function"}> · per function</Show>
        </span>
      </Show>
      <For each={cutoffs().bands}>
        {(b) => (
          <span class="inline-flex items-center gap-1 tabular-nums" title={b.signal === "na" ? dataflowHint(cutoffs().metricId) || undefined : undefined}>
            <span class="inline-block h-2.5 w-2.5 border border-black/40" style={{ background: SWATCH[b.signal] }} />
            {b.signal === "na" ? (dataflowHint(cutoffs().metricId) ? `N/A · ${dataflowAction(cutoffs().metricId)}` : "N/A") : `${def()?.short_label ?? ""} ${range(b)}`}
            <span class="text-[var(--plc-on-subtle)]">{b.count.toLocaleString()}</span>
          </span>
        )}
      </For>
    </div>
  );
}
