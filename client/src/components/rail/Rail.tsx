import { For, Show, createSignal, onMount, type JSX } from "solid-js";
import { Portal } from "solid-js/web";
import { X } from "lucide-solid";
import "./rail.css";

// The right-hand inspector, shared by the treemap and Capabilities so both read and behave the
// same: one panel, section heads, signal rows, list rows and hover cards.

/** The `data-*` props alone: reading every prop would build the children a second time. */
const dataOf = (props: object) => Object.fromEntries(Object.keys(props).filter((k) => k.startsWith("data-")).map((k) => [k, (props as Record<string, string | undefined>)[k]]));

/**
 * The persistent right panel. `over` lays it over the view (narrow windows). `close` puts a × at its
 * top right: with a selection it clears it at any width, so the way back needs no keyboard.
 */
export function RailPanel(props: { over?: boolean; close?: { label: string; onClick: () => void }; children: JSX.Element } & Record<`data-${string}`, string | undefined>) {
  const data = () => dataOf(props);
  return (
    <aside class="rail" classList={{ "rail-over": !!props.over }} {...data()}>
      <Show when={props.close}>
        <button type="button" class="rail-close" aria-label={props.close!.label} title={props.close!.label} onClick={() => props.close!.onClick()} data-rail-clear="">
          <X size={14} />
        </button>
      </Show>
      {props.children}
    </aside>
  );
}

/** A section: a head (with a quiet count when it says something the rows do not) over its rows. */
export function RailSection(props: { title: string; count?: number | string; children: JSX.Element } & Record<`data-${string}`, string | undefined>) {
  const data = () => dataOf(props);
  return (
    <section {...data()}>
      <h3 class="rail-h">
        {props.title}
        <Show when={props.count !== undefined}>
          {" "}
          <span class="rail-h-count">{props.count}</span>
        </Show>
      </h3>
      {props.children}
    </section>
  );
}

export type Signal = { label: string; value: JSX.Element; title?: string };

/** Label · value rows: what a selection is and how it measures. */
export function Signals(props: { rows: Signal[] }) {
  return (
    <dl class="rail-signals" data-rail-signals>
      <For each={props.rows}>
        {(r) => (
          <>
            <dt>{r.label}</dt>
            <dd title={r.title}>{r.value}</dd>
          </>
        )}
      </For>
    </dl>
  );
}

/**
 * A row that selects what it names: a title (and a quiet line under it), a value on the right.
 * The rail then shows the new selection, so a row has no double-click: ⌘/Ctrl-click acts.
 */
export function RailRow(props: {
  title: JSX.Element;
  sub?: JSX.Element;
  right?: JSX.Element;
  lead?: JSX.Element;
  current?: boolean;
  /** Put `sub` after the title on one line, muted. */
  inline?: boolean;
  onClick: (e: MouseEvent) => void;
  onPointerEnter?: (e: PointerEvent & { currentTarget: HTMLButtonElement }) => void;
  onPointerLeave?: () => void;
  class?: string;
} & Record<`data-${string}`, string | undefined>) {
  const data = () => dataOf(props);
  return (
    <button
      type="button"
      class={`rail-row ${props.class ?? ""}`}
      classList={{ "rail-row-current": !!props.current }}
      aria-current={props.current ? "true" : undefined}
      onClick={(e) => props.onClick(e)}
      onPointerEnter={(e) => props.onPointerEnter?.(e)}
      onPointerLeave={() => props.onPointerLeave?.()}
      {...data()}
    >
      <span class="flex min-w-0 items-center gap-2">
        {props.lead}
        <span class="min-w-0" classList={{ "flex items-baseline gap-2": !!props.inline }}>
          <span class="block truncate">{props.title}</span>
          <Show when={props.sub}>
            <span class="block truncate text-[11.5px] text-[var(--plc-on-subtle)]" classList={{ "shrink-0": !!props.inline }}>{props.sub}</span>
          </Show>
        </span>
      </span>
      <Show when={props.right}>
        <span class="flex shrink-0 items-end gap-1" classList={{ "flex-col": !props.inline }}>{props.right}</span>
      </Show>
    </button>
  );
}

export { CLICK_HINT } from "./hints";

/**
 * A hover card beside an element (or at a point): a crumb line, a title, the body, and a foot line.
 * It flips left of the anchor when the right side has no room.
 */
export function HoverCard(props: {
  anchor: HTMLElement | { x: number; y: number };
  crumb?: JSX.Element;
  title: JSX.Element;
  foot?: JSX.Element;
  width?: number;
  children?: JSX.Element;
} & Record<`data-${string}`, string | undefined>) {
  const data = () => dataOf(props);
  let card: HTMLDivElement | undefined;
  const [cardH, setCardH] = createSignal(220);
  onMount(() => card && setCardH(card.offsetHeight));
  const w = () => props.width ?? 380;
  const pos = (): JSX.CSSProperties => {
    const a = props.anchor;
    const r = a instanceof HTMLElement ? a.getBoundingClientRect() : { left: a.x - 4, right: a.x + 12, top: a.y + 12 };
    const right = r.right + 10 + w() < window.innerWidth;
    const left = right ? r.right + 10 : Math.max(8, r.left - 10 - w());
    const top = Math.max(8, Math.min(r.top, window.innerHeight - cardH() - 8));
    return { left: `${left}px`, top: `${top}px`, width: `${w()}px` };
  };
  return (
    <Portal>
      <div ref={card} class="rail-card" style={pos()} role="tooltip" {...data()}>
        <Show when={props.crumb}>
          <div class="rail-card-crumb">{props.crumb}</div>
        </Show>
        <div class="rail-card-title">{props.title}</div>
        {props.children}
        <Show when={props.foot}>
          <div class="rail-card-foot">{props.foot}</div>
        </Show>
      </div>
    </Portal>
  );
}
