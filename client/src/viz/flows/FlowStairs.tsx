// The staircase: one flow's call tree as rows in call order, one column per file. A dot sits in
// the column of the file the row's function lives in, so every jump to another file is a step.
// Rows for functions read elsewhere ("again", "later", "recursion") and calls not followed are muted.
import { For, Show, createMemo } from "solid-js";
import type { FlowRow } from "../../symbols/contract";
import { label, stem, type Stair } from "./model";

export const STAIR_ROW = 18;
const CELL = 9;
const INDENT = 8;

const STATE_WORD: Record<FlowRow["state"], string> = { open: "", again: "again", later: "read below", recursion: "recursion", cut: "not followed" };
const STATE_HINT: Record<FlowRow["state"], string> = {
  open: "read here",
  again: "read above: click to go there",
  later: "read below, under a nearer caller: click to go there",
  recursion: "one of its own callers",
  cut: "past the depth limit: not followed",
};

export function FlowStairs(props: {
  cols: string[];
  items: Stair[];
  /** The file's dot color: shared, together or other. */
  tone: (file: string) => string;
  shared: (file: string) => boolean;
  /** Index of the open row picked (click, j/k), and of the one at the top of the code. */
  picked: number | null;
  spy: number | null;
  /** Row index → the open row it reads (itself for an open row). */
  target: (i: number) => number | undefined;
  nameW: number;
  onPick: (i: number) => void;
  onFold: (i: number) => void;
}) {
  // The head is as tall as the longest file stem needs, at most 120px.
  const headH = createMemo(() => Math.round(Math.min(120, Math.max(40, ...props.cols.map((c) => stem(c).length * 6.2 + 10)))));
  const width = () => props.nameW + Math.max(1, props.cols.length) * CELL + 6;
  const center = (col: number) => props.nameW + col * CELL + CELL / 2;
  return (
    <div class="w-max select-none" style={{ "min-width": `${width()}px` }} data-flow-stairs="">
      <div class="sticky top-0 z-[2] flex bg-[var(--plc-surface)]" style={{ height: `${headH()}px` }}>
        <div class="flex shrink-0 items-end pb-1 text-[10.5px] font-semibold uppercase tracking-[0.06em] text-[var(--plc-on-muted)]" style={{ width: `${props.nameW}px` }}>
          Call order
        </div>
        <For each={props.cols}>
          {(c) => (
            <div class="relative h-full shrink-0" style={{ width: `${CELL}px` }} title={c} data-stair-col={c}>
              <span
                class="absolute bottom-1 left-1/2 origin-bottom-left truncate whitespace-nowrap text-left font-mono text-[10px] leading-[11px]"
                style={{ width: `${headH() - 6}px`, transform: "translateX(4px) rotate(-90deg)", color: props.shared(c) ? "var(--plc-on-disabled)" : "var(--plc-on-muted)" }}
              >
                {stem(c)}
              </span>
            </div>
          )}
        </For>
      </div>
      <For each={props.items}>
        {(s, k) => {
          // The step: a line from the previous row's column to this one's, when the file changes.
          const prevCol = () => {
            for (let j = k() - 1; j >= 0; j--) {
              const p = props.items[j];
              if (p.kind === "row" && p.col >= 0) return p.col;
            }
            return -1;
          };
          if (s.kind === "fold") {
            return (
              <button
                type="button"
                class="flow-stair block w-full truncate text-left text-[11.5px] text-[var(--plc-on-subtle)]"
                style={{ height: `${STAIR_ROW}px`, "line-height": `${STAIR_ROW}px`, "padding-left": `${s.depth * INDENT + 4}px`, "max-width": `${props.nameW + props.cols.length * CELL}px` }}
                title={s.rows.map((r) => `${label(r)} (${STATE_WORD[r.state] || "read"})`).join("\n")}
                data-stair-fold={String(s.i)}
                onClick={() => props.onFold(s.i)}
              >
                +{s.rows.length} calls <span class="text-[var(--plc-on-disabled)]">{STATE_WORD[s.rows[0].state] && s.rows.every((r) => r.state === s.rows[0].state) ? STATE_WORD[s.rows[0].state] : "read elsewhere"}</span>
              </button>
            );
          }
          const r = s.row;
          const open = r.state === "open";
          const picked = () => props.picked !== null && props.target(s.i) === props.picked && open;
          const spy = () => props.spy === s.i;
          return (
            <button
              type="button"
              class="flow-stair relative block w-full text-left"
              classList={{ "flow-stair-picked": picked() }}
              style={{ height: `${STAIR_ROW}px` }}
              title={`${label(r)} · ${r.file}:${r.line} · ${STATE_HINT[r.state]}`}
              data-stair-row={r.id}
              data-stair-index={String(s.i)}
              data-stair-state={r.state}
              data-picked={picked() ? "true" : undefined}
              data-spy={spy() ? "true" : undefined}
              disabled={props.target(s.i) === undefined}
              onClick={() => props.onPick(s.i)}
            >
              <Show when={spy()}>
                <span class="absolute inset-y-[3px] left-0 w-[2px] rounded-full bg-[var(--plc-accent)]" />
              </Show>
              <span
                class="absolute inset-y-0 left-0 flex min-w-0 items-center gap-1 overflow-hidden text-[12px]"
                style={{ width: `${props.nameW - 6}px`, "padding-left": `${r.depth * INDENT + 4}px` }}
              >
                <span
                  class="min-w-[24px] truncate"
                  classList={{ "text-[var(--plc-on-subtle)]": !open, "text-[var(--plc-accent)]": open && spy(), "font-medium": open && spy() }}
                >
                  {label(r)}
                </span>
                <Show when={!open}>
                  <span class="min-w-0 shrink-[999] truncate text-[10.5px] text-[var(--plc-on-disabled)]">{STATE_WORD[r.state]}</span>
                </Show>
              </span>
              <Show when={s.col >= 0 && prevCol() >= 0 && prevCol() !== s.col}>
                <span
                  class="pointer-events-none absolute top-0 h-px bg-[var(--plc-border-strong)]"
                  style={{ left: `${Math.min(center(prevCol()), center(s.col))}px`, width: `${Math.abs(center(prevCol()) - center(s.col))}px` }}
                />
              </Show>
              <Show when={s.col >= 0}>
                <span
                  class="pointer-events-none absolute top-1/2 h-[6px] w-[6px] -translate-x-1/2 -translate-y-1/2 rounded-full"
                  style={
                    open
                      ? { left: `${center(s.col)}px`, background: props.tone(r.file) }
                      : { left: `${center(s.col)}px`, "box-shadow": `inset 0 0 0 1.5px ${props.tone(r.file)}`, opacity: "0.7" }
                  }
                />
              </Show>
            </button>
          );
        }}
      </For>
    </div>
  );
}
