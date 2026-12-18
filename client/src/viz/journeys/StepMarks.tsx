import { For } from "solid-js";
import type { PathFacts, Step } from "./model";

// One mark per step under a path's result in the scorecard. The server's facts place the markers (outcome_step,
// biggest_loss, unscored_steps; one-based); the authored step says whether it is a checkpoint or proposed. A
// terminal failure is a red ×, else the largest positive loss an amber ◆; shape carries it as well as color.
// The strip is one image to a screen reader and never a tab stop; the row stays the control.

export type Kind = "step" | "proposed" | "fail" | "loss" | "unscored" | "check";

export function markKinds(f: PathFacts, steps: Step[] | undefined, isProposed: (s: Step) => boolean): Kind[] {
  const terminal = f.outcome === "blocked" || f.outcome === "wrong-result";
  const lossAt = !terminal && f.biggest_loss && f.biggest_loss.lost > 0 ? f.biggest_loss.step : null;
  return Array.from({ length: f.steps }, (_, i) => {
    const n = i + 1;
    const s = steps?.[i];
    if (terminal && f.outcome_step === n) return "fail";
    if (lossAt === n) return "loss";
    if (f.unscored_steps.includes(n)) return "unscored";
    if (s?.check) return "check";
    return s && isProposed(s) ? "proposed" : "step";
  });
}

export function describeMarks(f: PathFacts, kinds: Kind[]): string {
  const n = f.steps;
  const out = [`${n} step${n === 1 ? "" : "s"}`];
  const at = (k: Kind) => kinds.flatMap((x, i) => (x === k ? [i + 1] : []));
  const fail = at("fail")[0];
  if (fail) out.push(`${f.outcome === "blocked" ? "Not possible" : "Wrong result"} at step ${fail} of ${n}`);
  const loss = at("loss")[0];
  if (loss) out.push(`Largest drop at step ${loss} of ${n}`);
  const un = at("unscored");
  if (un.length) out.push(`${un.length === 1 ? "Step" : "Steps"} ${un.join(", ")} not estimated`);
  const ck = at("check");
  if (ck.length) out.push(`${ck.length === 1 ? "Checkpoint" : "Checkpoints"} at ${ck.join(", ")}`);
  return out.join(". ") + ".";
}

export default function StepMarks(props: { facts: PathFacts; steps?: Step[]; isProposed: (s: Step) => boolean }) {
  const kinds = () => markKinds(props.facts, props.steps, props.isProposed);
  return (
    <span class="jr-marks" role="img" aria-label={describeMarks(props.facts, kinds())} data-journey-marks={props.facts.id} data-count={props.facts.steps}>
      <For each={kinds()}>
        {(k, i) => <Mark kind={k} step={i() + 1} />}
      </For>
    </span>
  );
}

// One mark: the strip, the key above the table and the path card all draw it here, so they always look alike.
export function Mark(props: { kind: Kind; step?: number }) {
  return (
    <span class={`jr-mark jr-mark-${props.kind}`} data-mark={props.kind} data-step={props.step} aria-hidden="true">
      {props.kind === "fail" ? (
        <svg viewBox="0 0 12 8"><path d="M3.5 1.5l5 5M8.5 1.5l-5 5" /></svg>
      ) : props.kind === "loss" ? (
        <svg viewBox="0 0 12 8"><path d="M6 0.5L9.5 4 6 7.5 2.5 4z" /></svg>
      ) : null}
    </span>
  );
}
