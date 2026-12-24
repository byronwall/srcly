import { Show, createResource, type JSX } from "solid-js";
import { lens, type Box } from "./lens";
import { MarkLayer, openLightbox, type Marks } from "./shots";
import { assetUrl, type JourneyMap, type ViewState } from "./model";
import { reading } from "./viewport";
import { Gesture, onWhat } from "./ViewportMarks";

// A move as a person makes it: the window before, with where the click lands, then the window after, with what
// changed boxed. Both are srcly's drawing: the boxes come from comparing the two screenshots pixel by pixel, the ring
// from the state's `click`. A map that does not say where the click lands gets words, never a guessed ring.

const W = 880;

/** One picture with its marks; a click opens it full size with the same marks. */
function Picture(p: { canvas: HTMLCanvasElement; marks: Marks; full: string | null; label: string }) {
  const c = (<canvas width={W} height={W / 1.6} aria-hidden="true" />) as HTMLCanvasElement;
  c.getContext("2d")!.drawImage(p.canvas, 0, 0);
  return (
    <button type="button" class="vp-move-pic" onClick={() => p.full && openLightbox(p.full, p.marks)} title={`${p.label}: open full size`} data-journey-move-pic="">
      {c}
      <MarkLayer marks={p.marks} />
    </button>
  );
}

const Step = (p: { r: ReturnType<typeof reading>; s: ViewState; kind: string }) => (
  <p class="vp-move-step">
    <span class="vp-move-kind">{p.kind}</span>
    <span class="vp-no">{p.r.no.get(p.s.id)}</span>
    <span class="vp-cut" title={p.s.title}>{p.s.title}</span>
  </p>
);

/**
 * The move into a state: the window it comes from with the click and the parts about to change, the gesture, then the
 * state with what changed. The first state, and a state without a picture, show what there is and say what is not.
 */
export default function JourneyMove(props: { map: JourneyMap; rootPath: string; state: ViewState; fallback: JSX.Element; only?: boolean }) {
  const r = () => reading(props.map);
  const from = () => r().byId.get(props.state.from ?? "");
  const src = (s: ViewState | undefined) => s?.shots[0]?.src;
  const url = (s: ViewState | undefined) => (src(s) ? assetUrl(props.rootPath, props.map.file, src(s)!) : null);
  const fullUrl = (s: ViewState | undefined) => (s?.shots[0] ? assetUrl(props.rootPath, props.map.file, s.shots[0].full ?? s.shots[0].src) : null);
  const [made] = createResource(() => (url(props.state) ? { url: url(props.state)!, before: url(from()) } : null), (k) => lens(k.url, k.before));
  const got = () => (made.error ? undefined : made());
  const into = () => r().wayIn(props.state);
  const boxes = (): Box[] => got()?.boxes ?? [];
  return (
    <Show when={url(props.state) && !made.error} fallback={props.fallback}>
      <figure class="vp-move" data-journey-move={props.state.id}>
        <Show when={got()} fallback={<div class="vp-move-pic vp-move-wait" />}>
          {(l) => (
            <>
              <Show when={!props.only && from() && l().before}>
                <Step r={r()} s={from()!} kind="Before" />
                <Picture canvas={l().before!} marks={{ boxes: boxes(), soon: true, click: props.state.click, aspect: l().beforeAspect ?? l().aspect }} full={fullUrl(from())} label={from()!.title} />
              </Show>
              <Show when={!props.only && from()}>
                <p class="vp-move-do" data-journey-move-do="">
                  <Show when={into()} fallback={<span class="vp-quiet">The map has no move from {r().no.get(from()!.id)} to {r().no.get(props.state.id)}.</span>}>
                    {(w) => (
                      <>
                        <span class="vp-quiet">↓</span>
                        <Gesture do={w().action.do} />
                        <span>
                          {[w().action.do, onWhat(w().action) ? null : w().action.object].filter(Boolean).join(" ")} {onWhat(w().action)}
                          <Show when={w().action.in}><span class="vp-quiet"> in {r().name(w().action.in)}</span></Show>
                        </span>
                      </>
                    )}
                  </Show>
                </p>
                <Show when={into() && !into()!.action.do.startsWith("key ") && !props.state.click}>
                  <p class="vp-move-unsaid" data-journey-click-unsaid="">The map does not say where the click lands, so no ring is drawn.</p>
                </Show>
                <Show when={!l().before}>
                  <p class="vp-move-unsaid">No screenshot of {r().no.get(from()!.id)} {from()!.title}.</p>
                </Show>
              </Show>
              <Show when={!props.only}><Step r={r()} s={props.state} kind={from() ? "After" : "Opens on"} /></Show>
              <Picture canvas={l().full} marks={{ boxes: boxes(), aspect: l().aspect }} full={fullUrl(props.state)} label={props.state.title} />
              <figcaption class="vp-move-key">
                <Show when={from()} fallback={props.only ? "" : "Where the app opens."}>
                  <span><i class="vp-key-box" /> changed between the two screenshots</span>
                  <Show when={!props.only && props.state.click}><span><i class="vp-key-click" /> where the click lands</span></Show>
                  <span class="vp-quiet">Drawn by srcly: the boxes from comparing the two screenshots{props.state.click && !props.only ? ", the ring from the map's click" : ""}.</span>
                </Show>
              </figcaption>
            </>
          )}
        </Show>
      </figure>
    </Show>
  );
}
