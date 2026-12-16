import { Show, type JSX } from "solid-js";
import { ChevronLeft, ChevronRight } from "lucide-solid";
import type { Scenario } from "./model";

// Where you are inside a scenario, the same bar over the step lanes and over the graph: back to every scenario,
// the previous and next scenario in map order (k and j), and the scenario's number, ID and title. The graph adds
// the lit path after the title (detail) and its step stepper at the right (children). "N of M" keeps room for the
// widest count, so stepping through scenarios never moves the bar.

export default function JourneyScenarioNav(props: {
  scenario: Scenario;
  number: number | null;
  total: number;
  onClose: () => void;
  onScenarioStep: (delta: 1 | -1) => void;
  class?: string;
  /** A quiet note after the title, cut with it (the graph names the lit path). */
  detail?: string;
  children?: JSX.Element;
}) {
  const n = () => props.number ?? 0;
  const width = () => `${String(props.total).length * 2 + 4}ch`;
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
        <span class="jr-muted tabular-nums jr-scen-of" style={{ "min-width": width() }}>
          {n()} of {props.total}
        </span>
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
    </nav>
  );
}
