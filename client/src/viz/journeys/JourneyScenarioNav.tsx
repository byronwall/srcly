import { For, Show, createSignal, onCleanup, type JSX } from "solid-js";
import { Portal } from "solid-js/web";
import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-solid";
import { oddsText, pathSummary, resultTone, type Scenario } from "./model";

// Where you are inside a scenario, the same bar over the step lanes and over the graph: back to every scenario,
// the previous and next scenario in map order (k and j), and the scenario's number, ID and title. The count opens
// a list of every scenario with today's odds, so a far scenario is one pick away. The graph adds the lit path after
// the title (detail) and its step stepper at the right (children). "N of M" keeps room for the widest count, so
// stepping through scenarios never moves the bar.

export default function JourneyScenarioNav(props: {
  scenario: Scenario;
  number: number | null;
  total: number;
  onClose: () => void;
  onScenarioStep: (delta: 1 | -1) => void;
  /** Every scenario in map order, for the list the count opens; without it the count is plain text. */
  scenarios?: Scenario[];
  onScenarioPick?: (id: string) => void;
  class?: string;
  /** A quiet note after the title, cut with it (the graph names the lit path). */
  detail?: string;
  children?: JSX.Element;
}) {
  const n = () => props.number ?? 0;
  const width = () => `${String(props.total).length * 2 + 4}ch`;
  let counter: HTMLButtonElement | undefined;
  let list: HTMLDivElement | undefined;
  const [open, setOpen] = createSignal<{ top: number; left: number } | null>(null);
  const [active, setActive] = createSignal(0);

  const close = () => {
    setOpen(null);
    window.removeEventListener("pointerdown", outside, true);
  };
  const outside = (e: PointerEvent) => {
    const t = e.target as Node;
    if (!list?.contains(t) && !counter?.contains(t)) close();
  };
  const toggle = () => {
    if (open()) return close();
    const r = counter!.getBoundingClientRect();
    setActive(Math.max(0, n() - 1));
    setOpen({ top: r.bottom + 4, left: r.left });
    window.addEventListener("pointerdown", outside, true);
    // Focus is the selection here: the list takes the keys, and its active row is the one highlight.
    queueMicrotask(() => {
      list?.focus({ preventScroll: true });
      list?.querySelector<HTMLElement>(`[data-journey-scenario-option-index="${active()}"]`)?.scrollIntoView({ block: "nearest" });
    });
  };
  onCleanup(() => window.removeEventListener("pointerdown", outside, true));
  const pick = (id: string) => {
    close();
    if (id !== props.scenario.id) props.onScenarioPick?.(id);
  };
  const onListKey = (e: KeyboardEvent) => {
    const all = props.scenarios ?? [];
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      setActive((i) => Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowDown" ? 1 : -1))));
      list?.querySelector<HTMLElement>(`[data-journey-scenario-option-index="${active()}"]`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      const s = all[active()];
      if (s) pick(s.id);
    } else if (e.key === "Escape" || e.key === "Tab") {
      close();
      if (e.key === "Tab") return;
    } else return;
    e.preventDefault();
    e.stopPropagation();
  };
  const today = (s: Scenario) => s.paths.find((p) => p.kind === "today") ?? s.paths[0];

  return (
    <nav class={`jr-crumbs jr-scen-nav ${props.class ?? ""}`} aria-label="Where you are" data-journey-scenario-nav={props.scenario.id}>
      <button type="button" class="jr-crumb" onClick={() => props.onClose()} title="Back to every scenario (Esc)" data-journey-crumb="scenarios">
        ‹ All scenarios
      </button>
      <span class="jr-crumb-sep">/</span>
      <span class="jr-scen-stepper">
        <button type="button" class="jr-tool jr-tool-icon" disabled={n() <= 1} onClick={() => props.onScenarioStep(-1)} title="Previous scenario (k)" data-journey-scenario-prev>
          <ChevronLeft size={13} />
        </button>
        <Show
          when={props.scenarios?.length && props.onScenarioPick}
          fallback={
            <span class="jr-muted tabular-nums jr-scen-of" style={{ "min-width": width() }}>
              {n()} of {props.total}
            </span>
          }
        >
          <button
            type="button"
            ref={counter}
            class="jr-scen-count tabular-nums"
            classList={{ "jr-scen-count-open": !!open() }}
            aria-haspopup="listbox"
            aria-expanded={!!open()}
            title="Every scenario"
            onMouseDown={(e) => e.preventDefault()}
            onClick={toggle}
            data-journey-scenario-count
          >
            <span style={{ "min-width": width() }}>
              {n()} of {props.total}
            </span>
            <ChevronDown size={12} aria-hidden="true" />
          </button>
        </Show>
        <button type="button" class="jr-tool jr-tool-icon" disabled={n() >= props.total} onClick={() => props.onScenarioStep(1)} title="Next scenario (j)" data-journey-scenario-next>
          <ChevronRight size={13} />
        </button>
      </span>
      <span class="jr-crumb-here">
        <Show when={props.number}>
          <span class="jr-scen-num">{props.number}</span>{" "}
        </Show>
        <span class="jr-scen-id">{props.scenario.id}</span> {props.scenario.title}
        <Show when={props.detail}>
          <span class="jr-muted jr-scen-detail"> · {props.detail}</span>
        </Show>
      </span>
      {props.children}
      <Show when={open()}>
        {(at) => (
          <Portal>
            <div
              ref={list}
              class="jr-scen-list"
              role="listbox"
              tabIndex={-1}
              aria-label="Scenarios"
              style={{ top: `${at().top}px`, left: `${at().left}px` }}
              onKeyDown={onListKey}
              data-journey-scenario-list
            >
              <For each={props.scenarios}>
                {(s, i) => {
                  const p = () => today(s);
                  const sum = () => (p() ? pathSummary(p()!) : null);
                  return (
                    <div
                      class="jr-scen-option"
                      role="option"
                      aria-selected={active() === i()}
                      aria-current={s.id === props.scenario.id ? "true" : undefined}
                      onPointerMove={() => setActive(i())}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => pick(s.id)}
                      data-journey-scenario-option={s.id}
                      data-journey-scenario-option-index={i()}
                    >
                      <span class="jr-scen-num">{i() + 1}</span>
                      <span class="jr-scen-option-title">{s.title}</span>
                      <Show when={sum()}>
                        {(x) => <span class={`jr-odds jr-odds-${resultTone(x().odds, x().outcome)}`}>{oddsText(x().odds, x().outcome)}</span>}
                      </Show>
                    </div>
                  );
                }}
              </For>
            </div>
          </Portal>
        )}
      </Show>
    </nav>
  );
}
