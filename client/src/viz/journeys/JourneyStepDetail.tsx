import { For, Show } from "solid-js";
import { ScanSearch, TriangleAlert } from "lucide-solid";
import { assetUrl, cumulativeOdds, oddsTone, pct, stepProblems, stepText, stepTone, type JourneyMap, type JourneyPath, type LitPath, type Scenario, type Step } from "./model";
import { IntoLine, StepTags, Verbs, WrongTurnIcon } from "./JourneyRail";
import { ShotFigure } from "./shots";

// One step in full: what the person does and sees, how likely they are to get it right and why, what it costs when
// it goes wrong, the code it cites, and what a proposal adds. The same body under the selected step and in the
// preview a pointer opens on another step; the preview never selects anything.

/** The wrong turns a scenario names at one screen. */
export const wrongTurnsAt = (scenario: Scenario, surface?: string) => (surface ? (scenario.wrong_turns ?? []).filter((w) => w.at === surface) : []);

/** Whether a step has more to say than its card: a break, code, something to build or a wrong turn. */
export const stepHasMore = (scenario: Scenario, s: Step) => !!(s.outcome || s.cites?.length || s.adds || wrongTurnsAt(scenario, s.at).length);

export default function JourneyStepDetail(props: {
  map: JourneyMap;
  rootPath: string;
  scenario: Scenario;
  path: JourneyPath;
  /** 1-based, within the path's steps. */
  step: number;
  lit: LitPath;
  mode: "detail" | "preview";
  /** The screen open beside the detail, if any. */
  inspecting?: string | null;
  onSurface: (id: string | null) => void;
  onOpenCite: (file: string, line?: number) => void;
}) {
  const surfaces = () => new Map(props.map.surfaces.map((s) => [s.id, s]));
  const name = (id?: string) => (id ? surfaces().get(id)?.title ?? id : "–");
  const s = (): Step => props.path.steps[props.step - 1];
  const before = () => (props.step > 1 ? cumulativeOdds(props.path)[props.step - 2] : 1);
  const after = () => cumulativeOdds(props.path)[props.step - 1];
  const breaks = () => !!s().outcome && props.path.outcome_step === props.step;
  const problems = () => stepProblems(props.map, props.scenario.id, props.path.id).get(props.step) ?? [];
  // The linked files of a step's screen (and its via screens) that changed since the stamp.
  const changed = () => {
    const on = new Set([s().at, ...(s().via ?? [])]);
    return props.map.freshness.files.filter((f) => (f.state === "changed" || f.state === "missing") && f.surfaces.some((x) => on.has(x))).map((f) => f.path);
  };
  const url = (src: string) => assetUrl(props.rootPath, props.map.file, src);
  const inspectingOwn = () => !!s().at && props.inspecting === s().at;

  return (
    <div class="jr-sd" data-journey-step-detail={`${props.path.id}:${props.step}`}>
      <div class="jr-sd-head">
        <span class="jr-muted tabular-nums">
          Step {props.step} of {props.path.steps.length} · {props.path.name}
        </span>
        <Show when={props.mode === "detail" && s().at}>
          <button
            type="button"
            class="jr-tool"
            classList={{ "jr-tool-on": inspectingOwn() }}
            aria-pressed={inspectingOwn()}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => props.onSurface(inspectingOwn() ? null : s().at!)}
            title="Show this screen's controls, files and other scenarios beside the step (S)"
            data-journey-inspect-own
          >
            <ScanSearch size={13} /> {inspectingOwn() ? "Hide screen" : "Inspect screen"} <kbd class="jr-kbd">S</kbd>
          </button>
        </Show>
      </div>
      <p class="jr-sd-do">
        <Verbs verbs={s().verbs} table={props.map.verbs} docs={props.map.verb_docs} /> {s().do}
      </p>
      <Show when={s().see}>
        <p class="jr-sd-see">
          <span class="jr-muted">Sees </span>
          {s().see}
        </p>
      </Show>
      <Show when={breaks() || wrongTurnsAt(props.scenario, s().at).length}>
        <div class="jr-sd-out" data-journey-step-break={breaks() ? s().outcome! : undefined}>
          <Show when={breaks()}>
            <p>
              <b>{s().outcome === "blocked" ? "Not possible." : "A wrong result."}</b>{" "}
              {s().outcome === "blocked" ? "Nothing here gets the person to the expected result; the path stops at this step." : "The person finishes, but with the wrong result."}
            </p>
          </Show>
          <For each={wrongTurnsAt(props.scenario, s().at)}>
            {(w) => (
              <p class="jr-noted">
                <WrongTurnIcon />
                <span>
                  <b>Wrong turn</b> {w.turn}
                  <Show when={w.cost}>
                    <span class="jr-muted"> · {w.cost}</span>
                  </Show>
                </span>
              </p>
            )}
          </For>
        </div>
      </Show>
      <dl class="jr-sd-rows">
        <Show when={typeof s().p === "number" || s().why}>
          <dt>Estimate</dt>
          <dd>
            <span class={`jr-odds jr-odds-${stepTone(s())}`}>{stepText(s())}</span>
            <Show when={s().why}>
              <span class="jr-muted"> · {s().why}</span>
            </Show>
          </dd>
        </Show>
        {/* An unscored path has no share past its first unestimated step: say nothing rather than "– → –". */}
        <Show when={before() != null || after() != null}>
          <dt>Still on path</dt>
          <dd class="tabular-nums">
            {pct(before() ?? null)} <span class="jr-muted">→</span> <span class={`jr-odds jr-odds-${oddsTone(after() ?? null)}`}>{pct(after() ?? null)}</span>
            <span class="jr-muted"> · estimates</span>
          </dd>
        </Show>
        <dt>Screen</dt>
        <dd class="jr-sd-where">
          <IntoLine into={props.lit.into.get(props.step)} step={props.step} name={name} />
          <For each={[...(s().via ?? []), s().at].filter((x): x is string => !!x)}>
            {(id, i) => (
              <>
                <Show when={i() > 0}>
                  <span class="jr-muted"> › </span>
                </Show>
                <button type="button" class="jr-at" onMouseDown={(e) => e.preventDefault()} onClick={() => props.onSurface(props.inspecting === id ? null : id)} data-journey-at={id}>
                  {name(id)}
                </button>
              </>
            )}
          </For>
        </dd>
        <Show when={s().cites?.length}>
          <dt>Code</dt>
          <dd class="jr-sd-cites" data-journey-cites>
            <For each={s().cites}>
              {(c) => (
                <button
                  type="button"
                  class="jr-cite jr-cite-btn"
                  classList={{ "jr-cite-missing": c.found === false }}
                  disabled={!c.file || c.found === false}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => c.file && props.onOpenCite(c.file, c.line ?? undefined)}
                  title={c.found === false ? "Not found in the repo" : "Open the code at this line (O opens the first)"}
                  data-journey-cite={c.cite}
                >
                  {c.cite}
                  {c.found ? `:${c.line}` : c.found === false ? " (not found)" : ""}
                </button>
              )}
            </For>
          </dd>
        </Show>
        <Show when={s().adds}>
          <dt>To build</dt>
          <dd class="jr-adds">{s().adds}</dd>
        </Show>
      </dl>
      <StepTags step={s()} />
      <Show when={changed().length}>
        <p class="jr-warn jr-small" data-journey-step-stale>
          <TriangleAlert size={12} class="jr-inline-icon" /> {changed().map((f) => f.split("/").pop()).join(", ")} changed since the map was reviewed: recheck this step
        </p>
      </Show>
      <For each={problems()}>
        {(p) => (
          <p class="jr-warn jr-small">
            <TriangleAlert size={12} class="jr-inline-icon" /> {p.message.replace(/^[^:]*step \d+: /, "")}
          </p>
        )}
      </For>
      <Show when={props.mode === "detail" && s().shots.length}>
        <div class="jr-sd-shots">
          <For each={s().shots}>{(shot) => <ShotFigure shot={shot} alt={`Step ${props.step}`} url={url} />}</For>
        </div>
      </Show>
    </div>
  );
}
