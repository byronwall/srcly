import { For, Show, createEffect, createMemo, createSignal, on, type JSX } from "solid-js";
import { Check, ChevronDown, Search } from "lucide-solid";
import Popover from "../../components/Popover";

// The toolbar's pickers (which map, which proposal): a fixed-width button that names the choice, and a popover of
// rows that each say what the choice is. The highlighted row is the selection the keyboard moves: arrows move it,
// Enter picks it, Esc closes; the pointer moves it too, so there is one highlight, never a second focus ring.

export interface PickerItem {
  id: string;
  title: string;
  /** One muted line under the title: a summary, or where the item lives. */
  sub?: string | null;
  /** A short tag after the title (a folder, "inline"). */
  tag?: string | null;
  /** Facts in the row's right-hand columns; they line up with the section's `columns`. */
  facts?: JSX.Element;
  /** The section the row belongs to; a head is drawn wherever the group changes, filtered or not. */
  group?: string;
  /** The group's column heads, over `facts`. */
  columns?: string[];
  /** An action rather than a choice (opens a page); drawn with its icon and never marked current. */
  action?: JSX.Element;
  disabled?: boolean;
  /** Extra text the filter matches. */
  search?: string;
}

export default function JourneyPicker(props: {
  /** Names the picker on the trigger, before the choice ("Map", "Read with"). */
  kicker: string;
  label: string;
  current: string | null;
  currentTitle: string;
  items: PickerItem[];
  onPick: (id: string) => void;
  /** The trigger's fixed width, so a long choice never moves the toolbar. */
  width: number;
  panelWidth: number;
  /** Show a filter from this many items up. */
  filterFrom?: number;
  filterPlaceholder?: string;
  disabled?: boolean;
  title?: string;
  /** A note under the list (how to add one). */
  footer?: JSX.Element;
  data: Record<`data-${string}`, string>;
}) {
  const [open, setOpen] = createSignal(false);
  const [query, setQuery] = createSignal("");
  const [active, setActive] = createSignal<string | null>(null);
  let list: HTMLDivElement | undefined;
  let filter: HTMLInputElement | undefined;
  const showFilter = () => props.items.length >= (props.filterFrom ?? 8);

  const shown = createMemo(() => {
    const q = query().trim().toLowerCase();
    if (!q) return props.items;
    return props.items.filter((it) => [it.title, it.sub, it.tag, it.search].some((x) => x?.toLowerCase().includes(q)));
  });
  const pickable = createMemo(() => shown().filter((it) => !it.disabled));

  // On open: highlight the current choice and put the keyboard in the filter (or the list).
  createEffect(
    on(open, (o) => {
      if (!o) return;
      setQuery("");
      setActive(props.items.find((it) => it.id === props.current && !it.disabled)?.id ?? pickable()[0]?.id ?? null);
      // After the shared Popover has placed and shown its content (a hidden element cannot take focus).
      setTimeout(() => {
        (showFilter() ? filter : list)?.focus({ preventScroll: true });
        scrollToActive();
      });
    }),
  );
  // A filter that hides the highlighted row moves the highlight to the first match.
  createEffect(
    on(pickable, (p) => {
      if (open() && !p.some((it) => it.id === active())) setActive(p[0]?.id ?? null);
    }),
  );

  const scrollToActive = () => list?.querySelector<HTMLElement>(`[data-pick-id="${CSS.escape(active() ?? "")}"]`)?.scrollIntoView({ block: "nearest" });
  const pick = (id: string) => {
    setOpen(false);
    props.onPick(id);
  };
  const onKey = (e: KeyboardEvent) => {
    const p = pickable();
    if (!p.length) return;
    const i = p.findIndex((it) => it.id === active());
    let next = -1;
    if (e.key === "ArrowDown") next = (i + 1) % p.length;
    else if (e.key === "ArrowUp") next = (i - 1 + p.length) % p.length;
    else if (e.key === "Home" && !showFilter()) next = 0;
    else if (e.key === "End" && !showFilter()) next = p.length - 1;
    else if (e.key === "Enter" && i >= 0) {
      e.preventDefault();
      pick(p[i].id);
      return;
    } else if (e.key === "Tab") {
      setOpen(false);
      return;
    } else return;
    e.preventDefault();
    setActive(p[next].id);
    scrollToActive();
  };
  const optionId = (id: string) => `jr-pick-${props.label.replace(/\W/g, "")}-${id.replace(/\W/g, "_")}`;

  return (
    <Popover
      isOpen={open()}
      onOpenChange={setOpen}
      placement="bottom-start"
      offset={{ x: 0, y: 4 }}
      trigger={(t) => (
        <button
          type="button"
          ref={t.ref}
          class="jr-pick"
          classList={{ "jr-pick-open": open() }}
          style={{ width: `${props.width}px` }}
          disabled={props.disabled}
          aria-haspopup="listbox"
          aria-expanded={open()}
          aria-label={`${props.label}: ${props.currentTitle}`}
          title={props.title}
          onClick={(e) => t.onClick(e)}
          onKeyDown={(e) => {
            if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !open()) {
              e.preventDefault();
              setOpen(true);
            }
          }}
          data-value={props.current ?? ""}
          {...props.data}
        >
          <span class="jr-pick-kicker">{props.kicker}</span>
          <span class="jr-pick-value">{props.currentTitle}</span>
          <ChevronDown size={14} class="jr-pick-chev" aria-hidden="true" />
        </button>
      )}
    >
      <div class="jr-pick-panel" style={{ width: `${props.panelWidth}px` }} onKeyDown={onKey} data-journey-pick-panel={props.label}>
        <Show when={showFilter()}>
          <label class="jr-pick-filter">
            <Search size={13} aria-hidden="true" />
            <input
              ref={filter}
              type="text"
              value={query()}
              placeholder={props.filterPlaceholder ?? "Filter"}
              aria-label={`Filter ${props.label.toLowerCase()}`}
              aria-controls={`${optionId("list")}`}
              aria-activedescendant={active() ? optionId(active()!) : undefined}
              onInput={(e) => setQuery(e.currentTarget.value)}
              data-journey-pick-filter
            />
          </label>
        </Show>
        <div
          ref={list}
          id={optionId("list")}
          class="jr-pick-list"
          role="listbox"
          aria-label={props.label}
          tabIndex={showFilter() ? -1 : 0}
          aria-activedescendant={!showFilter() && active() ? optionId(active()!) : undefined}
        >
          <Show when={shown().length} fallback={<p class="jr-pick-none">Nothing matches “{query()}”.</p>}>
            <For each={shown()}>
              {(it, i) => {
                const current = () => !it.action && it.id === props.current;
                const head = () => (it.group && it.group !== shown()[i() - 1]?.group ? it.group : null);
                return (
                  <>
                    <Show when={head()}>
                      <div class="jr-pick-section" role="presentation">
                        <span>{head()}</span>
                        <Show when={it.columns}>
                          <span class="jr-pick-cols">
                            <For each={it.columns}>{(c) => <span class="jr-pick-fact">{c}</span>}</For>
                          </span>
                        </Show>
                      </div>
                    </Show>
                    <button
                      type="button"
                      id={optionId(it.id)}
                      class="jr-pick-row"
                      classList={{ "jr-pick-on": active() === it.id, "jr-pick-current": current(), "jr-pick-action": !!it.action }}
                      role="option"
                      aria-selected={current()}
                      tabIndex={-1}
                      disabled={it.disabled}
                      onPointerMove={() => !it.disabled && active() !== it.id && setActive(it.id)}
                      onClick={() => pick(it.id)}
                      data-pick-id={it.id}
                    >
                      <span class="jr-pick-mark">
                        <Show when={it.action} fallback={<Show when={current()}><Check size={13} aria-hidden="true" /></Show>}>
                          {it.action}
                        </Show>
                      </span>
                      <span class="jr-pick-main">
                        <span class="jr-pick-title">
                          {it.title}
                          <Show when={it.tag}>
                            <span class="jr-pick-tag"> {it.tag}</span>
                          </Show>
                        </span>
                        <Show when={it.sub}>
                          <span class="jr-pick-sub">{it.sub}</span>
                        </Show>
                      </span>
                      <Show when={it.facts}>
                        <span class="jr-pick-cols">{it.facts}</span>
                      </Show>
                    </button>
                  </>
                );
              }}
            </For>
          </Show>
        </div>
        <Show when={props.footer}>
          <div class="jr-pick-footer">{props.footer}</div>
        </Show>
      </div>
    </Popover>
  );
}
