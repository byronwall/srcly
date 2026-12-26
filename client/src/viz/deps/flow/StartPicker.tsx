import { createEffect, createMemo, createSignal, For, on, Show, type JSX } from "solid-js";
import { DialogShell } from "../../../components/dialog/DialogShell";
import { filterStarts, startKey, startLabel, type Start } from "./startPoints";

/** One section of the list: its true total, and whether it is still loading or failed. */
export type StartSection = { title: string; items: Start[]; loading?: boolean; error?: string | null };

/** A path with its folders cut short and its file name kept whole. */
function MiddlePath(props: { path: string; line?: number; class?: string }) {
  const cut = () => props.path.lastIndexOf("/") + 1;
  return (
    <span class={`flex min-w-0 ${props.class ?? ""}`} title={props.path}>
      <span class="min-w-0 truncate">{props.path.slice(0, cut())}</span>
      <span class="shrink-0">
        {props.path.slice(cut())}
        {props.line ? `:${props.line}` : ""}
      </span>
    </span>
  );
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
const countText = (s: Start) => (s.kind === "entry" ? plural(s.functions, "function", "functions") : s.kind === "file" ? plural(s.exports, "export", "exports") : "");

function Row(props: { start: Start; index: number; active: boolean; onHover: () => void; onPick: () => void }) {
  const s = () => props.start;
  return (
    <div
      data-row={props.index}
      role="option"
      aria-selected={props.active}
      class="flex cursor-pointer items-baseline gap-3 px-3 py-[3px] text-[12.5px] active:bg-[var(--plc-surface-selected)]"
      classList={{ "bg-[var(--plc-surface-selected)]": props.active }}
      onMouseMove={props.onHover}
      onClick={props.onPick}
    >
      <Show
        when={s().kind !== "file"}
        fallback={<MiddlePath path={s().file} class="flex-1 font-medium text-[var(--plc-on-surface)]" />}
      >
        <span class="max-w-[45%] shrink-0 truncate font-medium text-[var(--plc-on-surface)]">
          {startLabel(s())}
        </span>
        <MiddlePath path={s().file} line={s().kind === "entry" ? (s() as { line: number }).line : undefined} class="flex-1 text-[11.5px] text-[var(--plc-on-subtle)]" />
      </Show>
      <span class="w-[5.5rem] shrink-0 text-right text-[11.5px] tabular-nums text-[var(--plc-on-subtle)]">{countText(s())}</span>
    </div>
  );
}

/**
 * Where a data-flow trace starts: routes, entry points and files with
 * exports, one searchable list. Inline it is the tab's first screen; in a
 * dialog it reopens over a drawn graph (`/`). Arrows move the selection, Enter
 * picks it, Escape closes the dialog or clears the search.
 */
export function StartPicker(props: {
  sections: StartSection[];
  /** `startKey` of the start now drawn, selected when the list opens. */
  current?: string;
  /** Inline fills its host; otherwise a dialog shown while `open`. */
  inline?: boolean;
  open?: boolean;
  onClose?: () => void;
  onPick: (start: Start) => void;
  aside?: JSX.Element;
}) {
  const [query, setQuery] = createSignal("");
  const [active, setActive] = createSignal(0);
  let input: HTMLInputElement | undefined;
  let list: HTMLDivElement | undefined;
  const shown = createMemo(() => Boolean(props.inline || props.open));

  const hits = createMemo(() => props.sections.map((s) => ({ ...s, hits: filterStarts(s.items, query()) })));
  const flat = createMemo(() => hits().flatMap((s) => s.hits));
  const offsets = createMemo(() => {
    let n = 0;
    return hits().map((s) => {
      const at = n;
      n += s.hits.length;
      return at;
    });
  });
  // Only an open resets the query: a keystroke and a section that arrives both change `flat`.
  const selectCurrent = () => setActive(Math.max(0, flat().findIndex((s) => startKey(s) === props.current)));
  createEffect(
    on(shown, (open) => {
      if (!open) return;
      setQuery("");
      selectCurrent();
      queueMicrotask(() => input?.focus());
    }),
  );
  // The current start can arrive after the open: select it unless the reader has typed or moved.
  createEffect(
    on(flat, () => {
      if (shown() && !query() && active() === 0) selectCurrent();
    }),
  );
  createEffect(() => {
    list?.querySelector(`[data-row="${active()}"]`)?.scrollIntoView({ block: "nearest" });
  });
  const pick = (s: Start | undefined) => {
    if (!s) return;
    props.onClose?.();
    props.onPick(s);
  };
  const onKeyDown = (e: KeyboardEvent) => {
    const n = flat().length;
    if (e.key === "ArrowDown") setActive((i) => (n ? (i + 1) % n : 0));
    else if (e.key === "ArrowUp") setActive((i) => (n ? (i - 1 + n) % n : 0));
    else if (e.key === "Enter") pick(flat()[active()]);
    else if (e.key === "Escape") {
      if (props.inline) {
        if (!query()) return;
        setQuery("");
      } else props.onClose?.();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  };
  const total = () => props.sections.reduce((n, s) => n + s.items.length, 0);

  const body = (
    <>
      <div class="border-b border-[var(--plc-border)] px-3 py-2">
        <input
          ref={input}
          data-start-search
          value={query()}
          onInput={(e) => {
            setQuery(e.currentTarget.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
          placeholder="Start from a route, entry point or file…"
          aria-label="Start from a route, entry point or file"
          class="w-full bg-transparent text-[14px] text-[var(--plc-on-surface)] !shadow-none !outline-none !ring-0 placeholder:text-[var(--plc-on-disabled)]"
        />
      </div>
      <div ref={list} role="listbox" class="min-h-0 flex-1 overflow-auto py-1 [scrollbar-gutter:stable]">
        <For each={hits()}>
          {(section, si) => (
            <Show when={section.items.length > 0 || section.loading || section.error}>
              <div class="sticky top-0 z-10 bg-[var(--plc-surface)] px-3 pb-0.5 pt-1.5 text-[11px] font-medium text-[var(--plc-on-subtle)]">
                {section.title}
                {" · "}
                <span class="tabular-nums">
                  {section.loading ? "…" : query().trim() ? `${section.hits.length} of ${section.items.length}` : section.items.length}
                </span>
              </div>
              <Show when={section.error}>
                <div class="px-3 py-1 text-[12px] text-[var(--plc-error)]">{section.error}</div>
              </Show>
              <For each={section.hits}>
                {(start, i) => {
                  const index = () => offsets()[si()] + i();
                  return <Row start={start} index={index()} active={index() === active()} onHover={() => setActive(index())} onPick={() => pick(start)} />;
                }}
              </For>
            </Show>
          )}
        </For>
        <Show when={flat().length === 0 && !props.sections.some((s) => s.loading)}>
          <div class="px-3 py-3 text-[12px] text-[var(--plc-on-subtle)]">{query().trim() ? `Nothing matches “${query()}”.` : "Nothing to start from here."}</div>
        </Show>
      </div>
      <Show when={props.aside}>
        <div class="border-t border-[var(--plc-border)] px-3 py-1.5">{props.aside}</div>
      </Show>
      <div class="flex gap-4 whitespace-nowrap border-t border-[var(--plc-border)] px-3 py-1.5 text-[11px] text-[var(--plc-on-subtle)]">
        <span>
          <b class="font-medium text-[var(--plc-on-muted)]">Enter</b> draw its data flow
        </span>
        <span class="ml-auto tabular-nums">{`${flat().length} of ${total()}`}</span>
      </div>
    </>
  );

  return (
    <Show
      when={props.inline}
      fallback={
        <DialogShell open={Boolean(props.open)} onClose={() => props.onClose?.()} size="md" class="!h-[70vh] !w-[min(44rem,calc(100vw-2rem))] self-start mt-[12vh]" aria-label="Start a data flow">
          {body}
        </DialogShell>
      }
    >
      <div data-start-list class="absolute inset-0 flex justify-center">
        <div class="flex min-h-0 w-[min(44rem,100%)] flex-col border-x border-[var(--plc-border)]">{body}</div>
      </div>
    </Show>
  );
}
