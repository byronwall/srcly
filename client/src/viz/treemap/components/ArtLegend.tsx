import { For, Show } from "solid-js";
import { naLegendLabel } from "../../../utils/dataflowNa";
import { isActivityMetric, metricDef, metricLabel, type ActivityInfo, type MetricId } from "../../../utils/metricsStore";
import { scanStore } from "../../../state/scanStore";
import { MetricPicker } from "../../../components/MetricPicker";
import { ScalePicker } from "../../signal/ScalePicker";
import { PATTERN_VARS, patternVar, patternVarId, setPatternVarId } from "../utils/artStyles";
import type { ArtModel, PatternLevel } from "../utils/artModel";

const fmt = (n: number) => n.toLocaleString();
const range = (min: number, max: number) => (min === max ? fmt(min) : `${fmt(min)}–${fmt(max)}`);
const files = (n: number) => `${fmt(n)} ${n === 1 ? "file" : "files"}`;

/** A small white tile with 1–3 pips, drawn as the canvas draws them. */
function PipSwatch(props: { level: PatternLevel }) {
  return (
    <svg width="22" height="16" viewBox="0 0 22 16" class="shrink-0" aria-hidden="true">
      <rect x="0.5" y="0.5" width="21" height="15" fill="#FBFAF6" stroke="#121212" />
      <For each={Array.from({ length: props.level }, (_, i) => i)}>
        {(i) => <rect x={22 - 2.5 - (i + 1) * 3.5 - i * 1.5} y={2.5} width={3.5} height={3.5} fill="#121212" />}
      </For>
    </svg>
  );
}

/** The variable behind the dots, as the title of the dots' key. */
function DotsPicker() {
  return (
    <label class="ml-2 flex shrink-0 items-center gap-1 font-semibold uppercase tracking-wide text-[10px]" title={patternVar().unit}>
      Dots
      <select
        aria-label="What the dots show"
        class="h-6 rounded border border-[var(--plc-border)] bg-[var(--plc-surface)] px-1 text-[11px] font-normal normal-case tracking-normal text-[var(--plc-on-surface)]"
        value={patternVarId()}
        onChange={(e) => setPatternVarId(e.currentTarget.value)}
      >
        <For each={PATTERN_VARS}>{(o) => <option value={o.id}>{o.label}</option>}</For>
      </select>
    </label>
  );
}

/**
 * The map's key, a strip at the top of the treemap: the Color picker and
 * what each color means here, then the Dots picker and what each pip count
 * means, each with its real value range and file count. A picker is the
 * title of the key it changes, so the choice and its meaning sit together.
 *
 * The strip is one line. When it is short of room the dots key gives way
 * first: its entries, then its picker, drop out whole from the right onto a
 * second line that the fixed height hides. The color key keeps its room.
 */
export default function ArtLegend(props: {
  model: ArtModel | null;
  metricId: MetricId;
  onMetricChange: (id: MetricId) => void;
}) {
  const short = () => metricDef(props.metricId)?.short_label ?? metricLabel(props.metricId);
  const pvar = () => patternVar();
  /** The scan's reason when Git history could not be read, so no file has the dots' value. */
  const noHistory = () => {
    const history = scanStore.data()?.activity as ActivityInfo | undefined;
    const metric = pvar().metric;
    return metric && isActivityMetric(metric) && history?.status === "na" ? history.reason : "";
  };
  return (
    <div
      class="flex h-9 shrink-0 flex-wrap content-start items-center gap-x-3 gap-y-3 overflow-hidden border-b border-[var(--plc-border)] bg-[var(--plc-surface)] px-2 py-1.5 text-[11px] text-[var(--plc-on-surface)]"
      data-treemap-legend
    >
      <div class="flex shrink-0 items-center gap-x-3 whitespace-nowrap">
        <MetricPicker prefix="Color" placement="bottom-start" selected={props.metricId} onChange={props.onMetricChange} class="max-w-[220px]" />
        <ScalePicker />
        <Show when={props.model?.unit === "function"}>
          <span class="text-[var(--plc-on-subtle)]">per function</span>
        </Show>
        <Show when={props.model}>
          <For each={props.model!.colors}>
            {(c) => (
              <span class="flex items-center gap-1" title={`${files(c.files)} drawn in this color`}>
                <span class="inline-block h-3.5 w-3.5 shrink-0 border border-[#121212]" style={{ background: c.fill }} />
                <span class="font-mono tabular-nums">{c.na ? naLegendLabel(props.metricId) : `${short()} ${range(c.min, c.max)}`}</span>
                <span class="text-[var(--plc-on-subtle)]">{fmt(c.files)}</span>
              </span>
            )}
          </For>
        </Show>
      </div>

      {/* The dots key's picker and entries are items of the strip itself: each wraps whole onto the hidden second line. */}
      <DotsPicker />
        <Show when={props.model}>
          <Show when={!props.model!.patternMissing} fallback={
              // Short, or the strip has no room and drops it: the tooltip has the whole reason.
              <span class="whitespace-nowrap text-[var(--plc-on-subtle)]" title={noHistory() || undefined}>
                {props.model!.unit === "function"
                  ? `${pvar().label} is measured per file, not per function`
                  : noHistory()
                    ? noHistory().split(":")[0]
                    : `No ${pvar().label.toLowerCase()} data in this scan`}
              </span>
            }>
            <Show when={props.model!.levels.length} fallback={<span class="whitespace-nowrap text-[var(--plc-on-subtle)]">None drawn here</span>}>
              <For each={props.model!.levels}>
                {(l) => (
                  <span class="flex shrink-0 items-center gap-1 whitespace-nowrap" title={`${files(l.files)} with this mark`}>
                    <PipSwatch level={l.level} />
                    <span class="font-mono tabular-nums">{pvar().kind === "test" ? "Test file" : range(l.min, l.max)}</span>
                    <span class="text-[var(--plc-on-subtle)]">{fmt(l.files)}</span>
                  </span>
                )}
              </For>
            </Show>
          </Show>
        </Show>
    </div>
  );
}
