// The flows × files grid. A row is a flow, a column a file, a square a file the flow reads
// (darker when reached sooner). Each row draws only its own squares over a ruled strip, so a
// group of 200 flows and 400 files stays a few thousand elements, and hover works out the column
// from the pointer instead of listening on every cell.
import { For, Show, createMemo, createSignal, onCleanup } from "solid-js";
import { HoverCard } from "../../components/rail/Rail";
import "./flows.css";
import type { FlowItem, FlowMap } from "../../symbols/contract";
import { base, dirOf, stem, type Layout } from "./model";

export const CELL = 15;
export const ROW = 18;
const BAR_W = 74;
// The scroller's padding: sticky cells paint over it, so nothing scrolled shows through beside them.
const PAD_X = 20;
const PAD_Y = 12;
const SURFACE = "var(--plc-surface)";
const COVER_LEFT = `-${PAD_X}px 0 0 ${SURFACE}`;
const COVER_TOP = `0 -${PAD_Y}px 0 ${SURFACE}`;
const COVER_BOTH = `${COVER_LEFT}, ${COVER_TOP}, -${PAD_X}px -${PAD_Y}px 0 ${SURFACE}`;
const nf = new Intl.NumberFormat("en-US");

export type Hover = { row: string | null; col: string | null };

export function FlowGrid(props: {
  l: Layout;
  total: number;
  together: FlowMap["together"];
  sharedAt: number;
  maxFiles: number;
  /** The flow picked by the user, if any (the rail may show a default one; that one is not marked here). */
  flow?: string;
  /** The file picked by the user: its column is marked and rows that don't read it fade. */
  file?: string;
  hover: Hover;
  /** Narrow views give flow names less room. */
  compact?: boolean;
  onHover: (h: Hover) => void;
  onSelect: (id: string) => void;
  onFile: (file: string) => void;
}) {
  const NAME_W = () => (props.compact ? 150 : 210);
  const LEFT = () => NAME_W() + BAR_W;
  // Folder bands: a label that doesn't fit gives way to its last folder; a band row with no label at all is left out.
  const bands = createMemo(() =>
    props.l.bands.map((b) => {
      const room = b.span * CELL - 8;
      const fit = (t: string) => t.length * 6 <= room;
      const last = b.label.slice(b.label.lastIndexOf("/") + 1);
      return { ...b, text: b.span < 2 ? "" : fit(b.label) ? b.label : fit(last) ? last : "", full: b.label };
    }),
  );
  const BAND_H = () => (bands().some((b) => b.text) ? 18 : 0);
  // File names stand up in the head row: it is as tall as the group's longest name needs, at most 118px.
  // The whole group sets it, not the shown columns, so search and Hide shared never move the rows.
  const LABEL_H = createMemo(() => Math.round(Math.min(118, Math.max(48, Math.max(0, ...[...props.l.readers.keys()].map((c) => stem(c).length)) * 6.1 + 12))));
  const HEAD_H = () => BAND_H() + LABEL_H();
  const index = createMemo(() => new Map(props.l.cols.map((c, i) => [c, i])));
  const shared = (f: string) => (props.l.readers.get(f) ?? 0) >= props.sharedAt;
  const tone = (f: string) => (shared(f) ? "var(--plc-on-disabled)" : props.l.groupOf.has(f) ? "var(--plc-chart-6)" : "var(--plc-chart-1)");
  const width = () => props.l.cols.length * CELL;
  const footprint = createMemo(() => {
    const f = props.l.rows.find((r) => r.id === props.flow);
    return f ? new Set(f.files.map(([x]) => x)) : null;
  });
  const reads = (f: FlowItem, file: string) => props.l.depth.get(f.id)?.has(file) ?? false;

  // The card follows the pointer once it has rested on the grid for a moment, so sweeping past doesn't flash cards.
  const [card, setCard] = createSignal<{ x: number; y: number; row: FlowItem | null; col: string } | null>(null);
  const [armed, setArmed] = createSignal(false);
  let arm: number | undefined;
  const enter = () => {
    clearTimeout(arm);
    arm = window.setTimeout(() => setArmed(true), 160);
  };
  const leave = () => {
    clearTimeout(arm);
    setArmed(false);
    setCard(null);
    props.onHover({ row: null, col: null });
  };
  onCleanup(() => clearTimeout(arm));
  const colAt = (e: MouseEvent, strip: HTMLElement) => {
    const r = strip.getBoundingClientRect();
    const i = Math.floor((e.clientX - r.left) / CELL);
    // The card opens under the row and right of the column, so neither line of the crosshair is covered.
    return i >= 0 && i < props.l.cols.length ? { col: props.l.cols[i], x: r.left + (i + 1) * CELL - 12, y: r.bottom - 6 } : null;
  };

  return (
    <div class="mt-2 w-max" data-flows-grid="" onMouseEnter={enter} onMouseLeave={leave}>
      <div class="relative grid" style={{ "grid-template-columns": `${NAME_W()}px ${BAR_W}px ${Math.max(width(), 1)}px` }}>
        {/* Column marks over the body: the hovered column and the picked file. Under the sticky heads and names. */}
        <For each={[props.file, props.hover.col].filter((c, i, a): c is string => !!c && index().has(c) && a.indexOf(c) === i)}>
          {(c) => (
            <div
              class="pointer-events-none absolute bottom-0 z-[1]"
              style={{
                top: `${BAND_H()}px`,
                left: `${LEFT() + index().get(c)! * CELL}px`,
                width: `${CELL}px`,
                background: c === props.file ? "color-mix(in oklab, var(--plc-accent) 13%, transparent)" : "color-mix(in oklab, var(--plc-on-surface) 6%, transparent)",
              }}
            />
          )}
        </For>

        {/* Heads: folder bands over rotated file names. They stick to the top; the corner sticks both ways. */}
        <Show when={BAND_H()}>
          <div class="sticky left-0 top-0 z-[4] bg-[var(--plc-surface)]" style={{ "grid-column": "span 2", height: `${BAND_H()}px`, "box-shadow": COVER_BOTH }} />
          <div class="sticky top-0 z-[3] flex bg-[var(--plc-surface)]" style={{ height: `${BAND_H()}px`, "box-shadow": COVER_TOP }}>
            <For each={bands()}>
              {(b) => (
                <div
                  class="truncate border-l border-[var(--plc-border)] px-1 text-[10px] leading-[16px]"
                  classList={{ "text-[var(--plc-on-disabled)]": b.full === "shared", "text-[var(--plc-on-subtle)]": b.full !== "shared" }}
                  style={{ width: `${b.span * CELL}px` }}
                  aria-label={b.full}
                >
                  {b.text}
                </div>
              )}
            </For>
          </div>
        </Show>
        <div
          class="sticky left-0 z-[4] flex items-end bg-[var(--plc-surface)] pb-1 text-[10.5px] font-semibold uppercase tracking-[0.06em] text-[var(--plc-on-muted)]"
          style={{ top: `${BAND_H()}px`, "grid-column": "span 2", height: `${LABEL_H()}px`, "box-shadow": BAND_H() ? COVER_LEFT : COVER_BOTH }}
        >
          <span style={{ width: `${NAME_W()}px` }}>Flow</span>
          <span class="pr-2 text-right" style={{ width: `${BAR_W}px` }}>Files</span>
        </div>
        <div class="sticky z-[3] flex bg-[var(--plc-surface)]" style={{ top: `${BAND_H()}px`, height: `${LABEL_H()}px`, "box-shadow": BAND_H() ? undefined : COVER_TOP }}>
          <For each={props.l.cols}>
            {(c) => {
              const on = () => c === props.file || c === props.hover.col;
              const faded = () => !!footprint() && !footprint()!.has(c) && c !== props.file;
              return (
                <button
                  type="button"
                  class="flows-col relative h-full shrink-0"
                  style={{ width: `${CELL}px` }}
                  aria-pressed={c === props.file}
                  aria-label={`${c}: ${props.l.readers.get(c)} flows`}
                  data-flow-col={c}
                  onMouseEnter={(e) => {
                    props.onHover({ row: null, col: c });
                    const r = e.currentTarget.getBoundingClientRect();
                    setCard({ x: r.right - 12, y: r.bottom - 6, row: null, col: c });
                  }}
                  onFocus={(e) => {
                    const r = e.currentTarget.getBoundingClientRect();
                    setArmed(true);
                    setCard({ x: r.right - 12, y: r.bottom - 6, row: null, col: c });
                    props.onHover({ row: null, col: c });
                  }}
                  onBlur={() => setCard(null)}
                  onClick={() => props.onFile(c)}
                >
                  <span
                    class="absolute bottom-1 left-1/2 origin-bottom-left truncate whitespace-nowrap text-left font-mono text-[10px] leading-[12px]"
                    style={{
                      width: `${LABEL_H() - 4}px`,
                      transform: "translateX(6px) rotate(-90deg)",
                      color: c === props.file ? "var(--plc-accent)" : shared(c) ? "var(--plc-on-disabled)" : props.l.groupOf.has(c) ? "var(--plc-chart-6)" : "var(--plc-on-muted)",
                      opacity: faded() ? 0.45 : 1,
                      "font-weight": on() ? 600 : footprint()?.has(c) ? 500 : 400,
                    }}
                  >
                    {stem(c)}
                  </span>
                </button>
              );
            }}
          </For>
        </div>

        {/* Rows. */}
        <For each={props.l.rows}>
          {(f) => {
            const on = () => f.id === props.flow;
            const hot = () => f.id === props.hover.row;
            const out = () => !!props.file && !reads(f, props.file);
            const tint = () => (on() ? "var(--plc-surface-selected)" : hot() ? "var(--plc-surface-hover)" : "var(--plc-surface)");
            return (
              <>
                <button
                  type="button"
                  class="flows-row sticky left-0 z-[2] truncate pr-2 text-left text-[12px]"
                  style={{ "line-height": `${ROW}px`, "--tint": tint(), "box-shadow": COVER_LEFT, "scroll-margin-top": `${HEAD_H() + 4}px`, opacity: out() ? 0.45 : 1 }}
                  classList={{ "font-semibold": on() }}
                  data-flow-row={f.id}
                  aria-pressed={on()}
                  onMouseEnter={() => {
                    props.onHover({ row: f.id, col: null });
                    setCard(null);
                  }}
                  onClick={() => props.onSelect(f.id)}
                >
                  {f.name}
                </button>
                <div
                  class="sticky z-[2] flex items-center justify-end gap-1.5 pr-2 font-mono text-[10.5px] tabular-nums text-[var(--plc-on-muted)]"
                  style={{ left: `${NAME_W()}px`, background: tint(), opacity: out() ? 0.45 : 1 }}
                  onMouseEnter={() => {
                    props.onHover({ row: f.id, col: null });
                    setCard(null);
                  }}
                >
                  <span class="relative inline-block h-[5px] w-[30px] shrink-0 rounded-full bg-[var(--plc-surface-muted)]">
                    <span class="absolute inset-y-0 left-0 rounded-full bg-[var(--plc-chart-1)]" style={{ width: `${Math.min(1, f.files.length / props.maxFiles) * 100}%` }} />
                  </span>
                  <span class="w-6 text-right">{f.files.length}</span>
                </div>
                <div
                  class="flows-strip relative"
                  style={{
                    height: `${ROW}px`,
                    "--tint": on() ? "var(--plc-surface-selected)" : hot() ? "var(--plc-surface-hover)" : "transparent",
                    "background-image": "linear-gradient(to right, var(--plc-divider) 1px, transparent 1px)",
                    "background-size": `${CELL}px 100%`,
                  }}
                  data-flow-strip={f.id}
                  // The row's name button is its tab stop; ↑ ↓ move between rows. The strip only takes focus when clicked.
                  tabindex="-1"
                  onMouseMove={(e) => {
                    const at = colAt(e, e.currentTarget);
                    if (!at) return;
                    if (props.hover.row !== f.id || props.hover.col !== at.col) props.onHover({ row: f.id, col: at.col });
                    const c = card();
                    if (!c || c.row !== f || c.col !== at.col) setCard({ x: at.x, y: at.y, row: f, col: at.col });
                  }}
                  onClick={() => props.onSelect(f.id)}
                >
                  <For each={f.files}>
                    {([file, hops]) => (
                      <Show when={index().has(file)}>
                        <span
                          class="pointer-events-none absolute top-1/2 h-[9px] w-[9px] -translate-y-1/2 rounded-[2px]"
                          style={{
                            left: `${index().get(file)! * CELL + (CELL - 9) / 2 + 0.5}px`,
                            background: tone(file),
                            opacity: String(Math.max(0.3, 1 - hops * 0.17) * (out() ? 0.35 : 1)),
                          }}
                        />
                      </Show>
                    )}
                  </For>
                </div>
              </>
            );
          }}
        </For>
      </div>

      <Show when={armed() && card()}>
        {(c) => <CellCard x={c().x} y={c().y} row={c().row} col={c().col} l={props.l} total={props.total} sharedAt={props.sharedAt} together={props.together} />}
      </Show>
    </div>
  );
}

/** What one square (or one column head) means: the file, how far the flow is from it, and who else reads it. */
function CellCard(props: { x: number; y: number; row: FlowItem | null; col: string; l: Layout; total: number; sharedAt: number; together: FlowMap["together"] }) {
  const n = () => props.l.readers.get(props.col) ?? 0;
  const hops = () => (props.row ? props.l.depth.get(props.row.id)?.get(props.col) : undefined);
  const together = () => {
    const g = props.l.groupOf.get(props.col);
    return g === undefined ? undefined : props.together[g];
  };
  return (
    <HoverCard
      anchor={{ x: props.x, y: props.y }}
      width={300}
      crumb={<span class="font-mono">{dirOf(props.col) || "(top)"}/</span>}
      title={<span class="font-mono text-[13px]">{base(props.col)}</span>}
      foot={props.row ? "Click: pick this flow" : "Click: list the flows that read it"}
      data-flows-card=""
    >
      <div class="mt-1.5 flex flex-col gap-0.5 text-[12px] tabular-nums">
        <Show when={props.row}>
          {(r) => (
            <div>
              <span class="font-semibold">{r().name}</span>{" "}
              <span class="text-[var(--plc-on-muted)]">
                {hops() === undefined ? "doesn't read it" : hops() === 0 ? "starts here" : `reaches it in ${hops()} hop${hops() === 1 ? "" : "s"}`}
              </span>
            </div>
          )}
        </Show>
        <div class="text-[var(--plc-on-muted)]">
          Read by {nf.format(n())} of {nf.format(props.total)} flows
          {n() >= props.sharedAt ? " · shared code" : n() === 1 ? " · only this flow" : ""}
        </div>
        <Show when={together()}>
          {(g) => (
            <div class="text-[var(--plc-chart-6)]">
              Always read with {g().files.filter((f) => f !== props.col).map(base).join(", ")}
            </div>
          )}
        </Show>
      </div>
    </HoverCard>
  );
}
