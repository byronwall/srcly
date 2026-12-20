import { For, Show, type JSX } from "solid-js";
import { metricDef, metricLabel } from "../../../utils/metricsStore";
import { TREEMAP_GRADIENT, TREEMAP_NA_BACKGROUND } from "../utils/colors";
import {
  ART_STYLES,
  PATTERNS,
  PATTERN_VARS,
  artStyle,
  artStyleId,
  patternId,
  patternVar,
  patternVarId,
  setArtStyleId,
  setPatternId,
  setPatternVarId,
  type ArtStyleId,
  type PatternId,
} from "../utils/artStyles";
import type { ArtModel, PatternLevel } from "../utils/artModel";

const fmt = (n: number) => n.toLocaleString();
const range = (min: number, max: number) => (min === max ? fmt(min) : `${fmt(min)}–${fmt(max)}`);
const files = (n: number) => `${fmt(n)} ${n === 1 ? "file" : "files"}`;

/** A small white tile with the pattern at one level, drawn as the canvas draws it. */
function PatternSwatch(props: { pattern: PatternId; level: PatternLevel }) {
  const marks = (): JSX.Element => {
    const l = props.level;
    switch (props.pattern) {
      case "corner": {
        const s = [0, 4, 6, 8][l];
        return <rect x={22 - s} y={0} width={s} height={s} fill="#121212" />;
      }
      case "stripes": {
        const step = [0, 5, 3.5, 2.5][l];
        const ys = Array.from({ length: Math.floor(15 / step) }, (_, i) => (i + 1) * step);
        return <For each={ys}>{(y) => <rect x={0} y={y - 0.5} width={22} height={0.8} fill="#121212" />}</For>;
      }
      case "dots": {
        const s = [0, 1.2, 1.8, 2.6][l];
        const pts = [3, 9, 15].flatMap((x) => [3, 9].map((y) => [x, y]));
        return <For each={pts}>{([x, y]) => <rect x={x} y={y} width={s} height={s} fill="#121212" />}</For>;
      }
      case "frame": {
        const w = [0, 1, 1.6, 2.6][l];
        return <rect x={2.5} y={2.5} width={17} height={11} fill="none" stroke="#121212" stroke-width={w} />;
      }
      default:
        return null;
    }
  };
  return (
    <svg width="22" height="16" viewBox="0 0 22 16" class="shrink-0" aria-hidden="true">
      <rect x="0.5" y="0.5" width="21" height="15" fill="#FBFAF6" stroke="#121212" />
      {marks()}
    </svg>
  );
}

function Picker<T extends string>(props: {
  label: string;
  value: T;
  options: { id: string; label: string }[];
  onChange: (id: T) => void;
}) {
  return (
    <label class="flex shrink-0 items-center gap-1 text-[11px] text-[var(--plc-on-subtle)]">
      {props.label}
      <select
        aria-label={`Treemap ${props.label.toLowerCase()}`}
        class="h-6 rounded border border-[var(--plc-border)] bg-[var(--plc-surface)] px-1 text-[11px] text-[var(--plc-on-surface)]"
        value={props.value}
        onChange={(e) => props.onChange(e.currentTarget.value as T)}
      >
        <For each={props.options}>{(o) => <option value={o.id}>{o.label}</option>}</For>
      </select>
    </label>
  );
}

/**
 * The map's key, always on screen under it: what each color and each
 * pattern step means here, with the real value range and file count, plus
 * the style, pattern and pattern-variable pickers.
 */
export default function ArtLegend(props: { model: ArtModel | null; metricId: string }) {
  const short = () => metricDef(props.metricId)?.short_label ?? metricLabel(props.metricId);
  const art = () => artStyle().id !== "current";
  const pvar = () => patternVar();
  return (
    <div
      class="flex min-h-9 shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-t border-[var(--plc-border)] bg-[var(--plc-surface)] px-3 py-1.5 text-[11px] text-[var(--plc-on-surface)]"
      data-treemap-legend
    >
      <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span class="font-semibold uppercase tracking-wide text-[10px]" title={metricLabel(props.metricId)}>Color · {short()}</span>
        <Show
          when={art() && props.model}
          fallback={
            <span class="flex items-center gap-1.5">
              <span>Fine</span>
              <span class="inline-block h-2.5 w-24 rounded-sm" style={{ background: TREEMAP_GRADIENT }} />
              <span>Needs attention</span>
              <span class="ml-2 inline-block h-2.5 w-4 rounded-sm border border-[var(--plc-border)]" style={{ background: TREEMAP_NA_BACKGROUND }} />
              <span>N/A</span>
            </span>
          }
        >
          <For each={props.model!.colors}>
            {(c) => (
              <span class="flex items-center gap-1" title={`${files(c.files)} drawn in this color`}>
                <span class="inline-block h-3.5 w-3.5 shrink-0 border border-[#121212]" style={{ background: c.fill }} />
                <span class="font-mono tabular-nums">{c.na ? "N/A" : `${short()} ${range(c.min, c.max)}`}</span>
                <span class="text-[var(--plc-on-subtle)]">{fmt(c.files)}</span>
              </span>
            )}
          </For>
        </Show>
      </div>

      <Show when={art() && props.model && patternId() !== "none"}>
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span class="font-semibold uppercase tracking-wide text-[10px]" title={pvar().unit}>
            Pattern · {pvar().label}
          </span>
          <Show when={!props.model!.patternMissing} fallback={<span class="text-[var(--plc-on-subtle)]">No {pvar().label.toLowerCase()} data in this scan</span>}>
            <Show when={props.model!.levels.length} fallback={<span class="text-[var(--plc-on-subtle)]">None drawn here</span>}>
              <For each={props.model!.levels}>
                {(l) => (
                  <span class="flex items-center gap-1" title={`${files(l.files)} with this mark`}>
                    <PatternSwatch pattern={patternId()} level={l.level} />
                    <span class="font-mono tabular-nums">{pvar().kind === "test" ? "Test file" : range(l.min, l.max)}</span>
                    <span class="text-[var(--plc-on-subtle)]">{fmt(l.files)}</span>
                  </span>
                )}
              </For>
            </Show>
          </Show>
        </div>
      </Show>

      <div class="ml-auto flex items-center gap-2">
        <Picker<ArtStyleId> label="Style" value={artStyleId()} options={ART_STYLES} onChange={setArtStyleId} />
        <Show when={art()}>
          <Picker<PatternId> label="Pattern" value={patternId()} options={PATTERNS} onChange={setPatternId} />
          <Show when={patternId() !== "none"}>
            <Picker<string> label="Shows" value={patternVarId()} options={PATTERN_VARS} onChange={setPatternVarId} />
          </Show>
        </Show>
      </div>
    </div>
  );
}
