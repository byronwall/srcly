// The staircase: one flow's call tree as rows in call order, one column per file. A dot sits in
// the column of the file the row's function lives in, so every jump to another file is a step.
// Rows for functions read elsewhere ("again", "later", "recursion") and calls not followed are muted.
// The names stay put while the columns scroll sideways; a column head picks its file.
import { For, Show, createSignal, onCleanup, type JSX } from "solid-js";
import type { FlowRow } from "../../symbols/contract";
import { HoverCard } from "../../components/rail/Rail";
import { label, stem, type Stair } from "./model";

export const STAIR_ROW = 18;
export const CELL = 9;
const INDENT = 8;

export const STATE_WORD: Record<FlowRow["state"], string> = { open: "", again: "again", later: "read below", recursion: "recursion", cut: "not followed" };

/** A hover card that waits for the pointer to rest (about 400ms), and opens at once on keyboard focus. */
export function useCard<T>() {
  const [card, setCard] = createSignal<{ el: HTMLElement; at: T } | null>(null);
  let timer: number | undefined;
  onCleanup(() => clearTimeout(timer));
  return {
    card,
    enter: (el: HTMLElement, at: T) => {
      clearTimeout(timer);
      if (card()) return setCard({ el, at });
      timer = window.setTimeout(() => setCard({ el, at }), 420);
    },
    focus: (el: HTMLElement, at: T, anchor: HTMLElement = el) => {
      if (!el.matches(":focus-visible")) return;
      clearTimeout(timer);
      setCard({ el: anchor, at });
    },
    leave: () => {
      clearTimeout(timer);
      setCard(null);
    },
  };
}

export function FlowStairs(props: {
  cols: string[];
  /** Column → the files drawn in it (more than one while a merge is previewed). */
  members: Map<string, string[]>;
  items: Stair[];
  /** The file's dot color: shared, together or other. */
  tone: (file: string) => string;
  shared: (file: string) => boolean;
  /** File → its column. */
  col: (file: string) => string;
  /** Index of the open row picked (click, j/k), and of the one at the top of the code. */
  picked: number | null;
  spy: number | null;
  /** Row index → the open row it reads (itself for an open row). */
  target: (i: number) => number | undefined;
  nameW: number;
  /** The head's height, from every file the flow reads, so merges and Hide shared never move the rows. */
  headH: number;
  /** The column picked (a click on its head): its rows stay, the others dim. */
  pickedCol: string | null;
  /** Files lit by a hovered merge. */
  lit: ReadonlySet<string> | null;
  /** A search: the part of each name to mark. */
  query: string;
  /** The search box, drawn in the head's free corner. */
  search: JSX.Element;
  onPick: (i: number) => void;
  onFold: (i: number) => void;
  onPickCol: (col: string) => void;
  colCard: (col: string) => JSX.Element;
  rowCard: (i: number) => JSX.Element;
}) {
  const width = () => props.nameW + Math.max(1, props.cols.length) * CELL + 6;
  const center = (col: number) => props.nameW + col * CELL + CELL / 2;
  const merged = (c: string) => (props.members.get(c)?.length ?? 1) > 1;
  const colCard = useCard<string>();
  /** A row's card sits beside its name, not past the dots. */
  const nameOf = (row: HTMLElement) => row.querySelector<HTMLElement>(".flow-stair-name") ?? row;
  const rowCard = useCard<number>();
  const dim = (file: string) => props.pickedCol !== null && props.col(file) !== props.pickedCol;
  const marked = (name: string) => {
    const q = props.query.trim().toLowerCase();
    const at = q ? name.toLowerCase().indexOf(q) : -1;
    if (at < 0) return name;
    return (
      <>
        {name.slice(0, at)}
        <mark class="flow-mark">{name.slice(at, at + q.length)}</mark>
        {name.slice(at + q.length)}
      </>
    );
  };
  return (
    <div class="w-max select-none" style={{ "min-width": `${width()}px` }} data-flow-stairs="">
      <div class="sticky top-0 z-[3] flex bg-[var(--plc-surface)]" style={{ height: `${props.headH}px` }}>
        <div class="sticky left-0 z-[2] flex shrink-0 flex-col justify-between bg-[var(--plc-surface)] pb-1 pr-2 pt-2" style={{ width: `${props.nameW}px` }}>
          {props.search}
          <span class="text-[10.5px] font-semibold uppercase tracking-[0.06em] text-[var(--plc-on-muted)]">Call order</span>
        </div>
        <For each={props.cols}>
          {(c) => (
            <button
              type="button"
              class="flow-col relative h-full shrink-0"
              classList={{ "flow-col-picked": props.pickedCol === c, "flow-col-lit": !!props.lit && (props.members.get(c) ?? [c]).some((f) => props.lit!.has(f)) }}
              style={{ width: `${CELL}px` }}
              aria-pressed={props.pickedCol === c}
              aria-label={`Pick ${(props.members.get(c) ?? [c]).map(stem).join(" + ")}`}
              data-stair-col={c}
              data-stair-merged={merged(c) ? "true" : undefined}
              onClick={() => props.onPickCol(c)}
              onPointerEnter={(e) => colCard.enter(e.currentTarget, c)}
              onPointerLeave={colCard.leave}
              onFocus={(e) => colCard.focus(e.currentTarget, c)}
              onBlur={colCard.leave}
            >
              <span
                class="absolute bottom-1 left-1/2 origin-bottom-left truncate whitespace-nowrap text-left font-mono text-[10px] leading-[11px]"
                style={{
                  width: `${props.headH - 6}px`,
                  transform: "translateX(4px) rotate(-90deg)",
                  color: merged(c) ? "var(--plc-chart-6)" : props.shared(c) ? "var(--plc-on-disabled)" : "var(--plc-on-muted)",
                  "font-weight": merged(c) ? "600" : undefined,
                }}
              >
                {(props.members.get(c) ?? [c]).map(stem).join("+")}
              </span>
            </button>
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
                class="flow-stair flow-stair-row text-[11.5px] text-[var(--plc-on-subtle)]"
                classList={{ "flow-dim": s.rows.every((r) => dim(r.file)) }}
                style={{ height: `${STAIR_ROW}px` }}
                data-stair-fold={String(s.i)}
                onClick={() => props.onFold(s.i)}
              >
                <span class="flow-stair-name" style={{ width: `${props.nameW}px`, "padding-left": `${s.depth * INDENT + 4}px` }}>
                  <span class="truncate">
                    +{s.rows.length} calls{" "}
                    <span class="text-[var(--plc-on-disabled)]">{STATE_WORD[s.rows[0].state] && s.rows.every((r) => r.state === s.rows[0].state) ? STATE_WORD[s.rows[0].state] : "read elsewhere"}</span>
                  </span>
                </span>
              </button>
            );
          }
          const r = s.row;
          const open = r.state === "open";
          const picked = () => props.picked !== null && props.target(s.i) === props.picked && open;
          const spy = () => props.spy === s.i;
          const lit = () => !!props.lit?.has(r.file);
          return (
            <button
              type="button"
              class="flow-stair flow-stair-row"
              classList={{ "flow-stair-picked": picked(), "flow-stair-lit": lit() && !picked(), "flow-dim": dim(r.file) }}
              style={{ height: `${STAIR_ROW}px` }}
              data-stair-row={r.id}
              data-stair-index={String(s.i)}
              data-stair-state={r.state}
              data-picked={picked() ? "true" : undefined}
              data-spy={spy() ? "true" : undefined}
              aria-disabled={props.target(s.i) === undefined && r.state !== "cut" ? "true" : undefined}
              onClick={() => props.onPick(s.i)}
              onPointerEnter={(e) => rowCard.enter(nameOf(e.currentTarget), s.i)}
              onPointerLeave={rowCard.leave}
              onFocus={(e) => rowCard.focus(e.currentTarget, s.i, nameOf(e.currentTarget))}
              onBlur={rowCard.leave}
            >
              <span class="flow-stair-name text-[12px]" style={{ width: `${props.nameW}px`, "padding-left": `${r.depth * INDENT + 4}px` }}>
                <Show when={spy()}>
                  <span class="absolute inset-y-[3px] left-0 w-[2px] rounded-full bg-[var(--plc-accent)]" />
                </Show>
                <span class="min-w-[24px] truncate" classList={{ "text-[var(--plc-on-subtle)]": !open, "text-[var(--plc-accent)]": open && spy(), "font-medium": open && spy() }}>
                  {marked(label(r))}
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
      <Show when={colCard.card()}>
        {(c) => (
          <HoverCard anchor={c().el} width={320} title={<span class="font-mono text-[13px]">{(props.members.get(c().at) ?? [c().at]).map(stem).join(" + ")}</span>} foot={props.pickedCol === c().at ? "Click: clear the pick" : "Click: pick this file"} data-stair-card="col">
            {props.colCard(c().at)}
          </HoverCard>
        )}
      </Show>
      <Show when={rowCard.card()}>
        {(c) => (
          <HoverCard anchor={c().el} width={360} title={<span class="font-mono text-[13px]">{(() => { const it = props.items.find((x) => x.kind === "row" && x.i === c().at); return it?.kind === "row" ? label(it.row) : ""; })()}</span>} data-stair-card="row">
            {props.rowCard(c().at)}
          </HoverCard>
        )}
      </Show>
    </div>
  );
}
