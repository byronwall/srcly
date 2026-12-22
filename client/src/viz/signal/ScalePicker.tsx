import { colorScale, setColorScale, type ColorScale } from "../../state/colorScale";
import { formatMetricValue } from "../../utils/metricsStore";
import { useCutoffs } from "./context";

/** What the colors are ranked against, beside the key it changes. */
export function ScalePicker() {
  const cutoffs = useCutoffs();
  const title = () => {
    const c = cutoffs();
    const sign = c.worse === "higher" ? "≥" : "≤";
    const at = (name: string, v: number | null) => (v === null ? "" : `${name} ${sign} ${formatMetricValue(c.metricId, v)}`);
    const now = [at("red", c.red), at("yellow", c.yellow)].filter(Boolean).join(", ") || "nothing is flagged";
    return colorScale() === "repo"
      ? `Ranked against the whole repo, so a color means the same at every zoom: ${now}`
      : `Ranked against this view only, so colors change as you zoom: ${now}`;
  };
  return (
    <label class="flex shrink-0 items-center gap-1 text-[10px] font-semibold uppercase tracking-wide" title={title()} data-color-scale={colorScale()}>
      Scale
      <select
        aria-label="What the colors are ranked against"
        class="h-6 cursor-pointer rounded border border-[var(--plc-border)] bg-[var(--plc-surface)] px-1 text-[11px] font-normal normal-case tracking-normal text-[var(--plc-on-surface)] outline-none hover:bg-[var(--plc-surface-hover)]"
        value={colorScale()}
        onChange={(e) => setColorScale(e.currentTarget.value as ColorScale)}
      >
        <option value="repo">Whole repo</option>
        <option value="view">This view</option>
      </select>
    </label>
  );
}
