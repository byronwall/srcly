import { For, Show } from "solid-js";
import { HoverCard } from "../../components/rail/Rail";
import { Mark, markKinds } from "./StepMarks";
import { oddsText, pct, type PathFacts, type Step } from "./model";

// The hover card on a scorecard result: the path step by step, so a reader sees which screen each mark stands for
// and where people drop off without opening the scenario. One row per step: its mark, the screen, the estimate
// and the share still on the path after it. The marked step (failure or largest drop) is the bold row.
export default function PathCard(props: {
  anchor: HTMLElement;
  scenario: string;
  facts: PathFacts;
  steps?: Step[];
  via?: string | null;
  title: (id?: string) => string;
  isProposed: (s: Step) => boolean;
}) {
  const kinds = () => markKinds(props.facts, props.steps, props.isProposed);
  const kindLabel = () => (props.facts.kind === "proposed" ? "Proposed" : props.facts.kind[0].toUpperCase() + props.facts.kind.slice(1));
  return (
    <HoverCard
      anchor={props.anchor}
      width={340}
      crumb={props.scenario}
      title={
        <>
          {kindLabel()} · {props.facts.name}
          <Show when={props.via}>
            <span class="jr-pathcard-via"> · {props.via}</span>
          </Show>
        </>
      }
      foot="Click: open the scenario"
      data-journey-pathcard={props.facts.id}
    >
      <div class="jr-pathcard-sum">
        {oddsText(props.facts.odds, props.facts.outcome, props.facts.unscored_steps)}{props.facts.outcome ? "" : " get there"} · {props.facts.steps} step{props.facts.steps === 1 ? "" : "s"}
      </div>
      <ol class="jr-pathcard-steps">
        <For each={kinds()}>
          {(k, i) => {
            const st = () => props.steps?.[i()];
            const left = () => props.facts.survival[i()];
            return (
              <li classList={{ "jr-pathcard-hit": k === "fail" || k === "loss" }} data-step={i() + 1}>
                <span class="jr-pathcard-n">{i() + 1}</span>
                <Mark kind={k} />
                <span class="jr-pathcard-at">{props.title(st()?.at) || st()?.do || "–"}</span>
                <span class="jr-pathcard-p">
                  {k === "fail" ? (props.facts.outcome === "blocked" ? "Not possible" : "Wrong result") : k === "check" ? "check" : st()?.p != null ? pct(st()!.p!) : k === "unscored" ? "no estimate" : ""}
                </span>
                <span class="jr-pathcard-left">{left() != null ? `${Math.round(left()! * 100)} left` : ""}</span>
              </li>
            );
          }}
        </For>
      </ol>
    </HoverCard>
  );
}
