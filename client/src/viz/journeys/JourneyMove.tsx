import { For, Show, createEffect, createResource, type JSX } from "solid-js";
import { lens, type Box } from "./lens";
import { MarkLayer, openLightbox, type Marks } from "./shots";
import { assetUrl, type JourneyMap, type ViewState } from "./model";
import { reading } from "./viewport";
import { Gesture, onWhat } from "./ViewportMarks";

// A move as a person makes it: the window before, with where the click lands, then the window after, with what
// changed boxed. Both are srcly's drawing: the boxes come from comparing the two screenshots pixel by pixel, the ring
// from the state's `click`. A map that does not say where the click lands gets words, never a guessed ring, and so
// does a screenshot that is not the window's shape: `click` is a place in the window, and a cropped picture moves it.

const W = 880;

/** One picture with its marks; a click opens it full size with the same marks. */
function Picture(p: { canvas: HTMLCanvasElement; marks: Marks; full: string | null; label: string }) {
  const c = (<canvas width={W} height={W / 1.6} aria-hidden="true" />) as HTMLCanvasElement;
  // Drawn again when the window changes: the panel keeps this element when another window opens.
  createEffect(() => {
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, c.width, c.height);
    g.drawImage(p.canvas, 0, 0);
  });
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
export default function JourneyMove(props: { map: JourneyMap; rootPath: string; state: ViewState; fallback: JSX.Element; only?: boolean; after?: string }) {
  const r = () => reading(props.map);
  // The window the move is made in, which need not be the one the state inherits from. A finding's picture is
  // compared with the picture before it when the move runs from there.
  const source = () => {
    const into = r().v.actions.filter((a) => a.to === props.state.id);
    if (props.after && into.some((a) => a.states.includes(props.after!))) return props.after;
    return r().wayIn(props.state)?.from ?? props.state.from ?? "";
  };
  const from = () => r().byId.get(source());
  const src = (s: ViewState | undefined) => s?.shots[0]?.src;
  const url = (s: ViewState | undefined) => (src(s) ? assetUrl(props.rootPath, props.map.file, src(s)!) : null);
  const fullUrl = (s: ViewState | undefined) => (s?.shots[0] ? assetUrl(props.rootPath, props.map.file, s.shots[0].full ?? s.shots[0].src) : null);
  const [made] = createResource(() => (url(props.state) ? { url: url(props.state)!, before: url(from()) } : null), (k) => lens(k.url, k.before));
  const got = () => (made.error ? undefined : made());
  /** Every gesture that makes this move from that window: two objects can open the same menu. */
  const ways = () => r().v.actions.filter((a) => a.to === props.state.id && a.states.includes(source()));
  const verb = (d: string) => d.replace(/^((?:(?:cmd|ctrl|alt|shift)-)*(?:double-|right-)?click|drag|key \S+) .*$/, "$1");
  const boxes = (): Box[] => got()?.boxes ?? [];
  /** The picture the ring goes on is the whole window: a resize keeps the window's shape, a crop does not. */
  const wholeWindow = () => {
    const l = got();
    const [w, h] = (props.map.viewport?.window ?? "").split("x").map(Number);
    return !l || Math.abs(((l.beforeAspect ?? l.aspect) * w) / h - 1) < 0.01;
  };
  const ring = () => (wholeWindow() ? props.state.click : null);
  return (
    <Show when={url(props.state) && !made.error} fallback={props.fallback}>
      <figure class="vp-move" data-journey-move={props.state.id}>
        <Show when={got()} fallback={<div class="vp-move-pic vp-move-wait" />}>
          {(l) => (
            <>
              <Show when={!props.only && from() && l().before}>
                <Step r={r()} s={from()!} kind="Before" />
                <Picture canvas={l().before!} marks={{ boxes: boxes(), soon: true, click: ring(), aspect: l().beforeAspect ?? l().aspect }} full={fullUrl(from())} label={from()!.title} />
              </Show>
              <Show when={!props.only && from()}>
                <p class="vp-move-do" data-journey-move-do="">
                  <Show when={ways().length} fallback={<span class="vp-quiet">The map has no move from {r().no.get(from()!.id)} to {r().no.get(props.state.id)}.</span>}>
                    <span class="vp-quiet">↓</span>
                    <For each={ways()}>
                      {(a, i) => (
                        <>
                          <Show when={i() > 0}><span class="vp-quiet"> or </span></Show>
                          <Gesture do={a.do} />
                          <span>
                            {[verb(a.do), onWhat(a)].filter(Boolean).join(" ")}
                            <Show when={a.in}><span class="vp-quiet"> in {r().name(a.in)}</span></Show>
                          </span>
                        </>
                      )}
                    </For>
                  </Show>
                </p>
                <Show when={ways().some((a) => !a.do.startsWith("key ")) && !props.state.click}>
                  <p class="vp-move-unsaid" data-journey-click-unsaid="">The map does not say where the click lands, so no ring is drawn.</p>
                </Show>
                <Show when={props.state.click && l().before && !wholeWindow()}>
                  <p class="vp-move-unsaid" data-journey-click-cropped="">
                    The screenshot of {r().no.get(from()!.id)} is not the shape of the {props.map.viewport?.window} window, so no ring is drawn.
                  </p>
                </Show>
                <Show when={!l().before}>
                  <p class="vp-move-unsaid">No screenshot of {r().no.get(from()!.id)} {from()!.title}.</p>
                </Show>
              </Show>
              <Show when={!props.only}><Step r={r()} s={props.state} kind={from() ? "After" : "Opens on"} /></Show>
              <Picture canvas={l().full} marks={{ boxes: boxes(), aspect: l().aspect }} full={fullUrl(props.state)} label={props.state.title} />
              <figcaption class="vp-move-key">
                <Show when={from()} fallback={props.only ? "" : "Where the app opens."}>
                  <span><i class="vp-key-box" /> changed since {r().no.get(from()!.id)} {from()!.title}</span>
                  <Show when={!props.only && ring()}><span><i class="vp-key-click" /> where the click lands</span></Show>
                  <span class="vp-quiet">Drawn by srcly: the boxes from comparing the two screenshots{ring() && !props.only ? ", the ring from the map's click" : ""}.</span>
                </Show>
              </figcaption>
            </>
          )}
        </Show>
      </figure>
    </Show>
  );
}
