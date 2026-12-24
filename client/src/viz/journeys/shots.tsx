import { For, Show, createSignal, onCleanup, onMount } from "solid-js";
import type { Shot } from "./model";
import type { Box } from "./lens";

// Screenshots a map names, shared by the step lanes and the rail: one look, one lightbox.

/** What srcly draws over a screenshot: the changed parts (dashed when they are about to change) and the click. */
export interface Marks {
  boxes: Box[];
  soon?: boolean;
  click?: { x: number; y: number } | null;
  /** Height over width of the screenshot. */
  aspect: number;
}
const [lightbox, setLightbox] = createSignal<{ url: string; marks?: Marks } | null>(null);
/** The full screenshot, with the marks its card draws, so the big picture says what the small one says. */
export const openLightbox = (url: string, marks?: Marks) => setLightbox({ url, marks });

/**
 * A picture that will not load (moved, or never captured) says so by name, so a reader knows a screenshot is
 * missing rather than wondering whether there was meant to be one.
 */
export function ShotFigure(props: { shot: Shot; alt: string; url: (src: string) => string; class?: string; caption?: boolean }) {
  const [broken, setBroken] = createSignal(false);
  return (
    <Show
      when={!broken()}
      fallback={
        <p class={`jr-shot-missing ${props.class ?? ""}`} data-journey-shot-missing={props.shot.src}>
          Screenshot not found: <code>{props.shot.src}</code>
        </p>
      }
    >
      <figure class={`jr-figure ${props.class ?? ""}`}>
        {/* A button, so the pointer and the keyboard both open the full picture. */}
        <button type="button" class="jr-shot-btn" onClick={() => openLightbox(props.url(props.shot.full ?? props.shot.src))} title="Open full size">
          <img
            class="jr-shot"
            src={props.url(props.shot.src)}
            alt={props.shot.label ?? props.alt}
            loading="lazy"
            onError={() => setBroken(true)}
            data-journey-shot={props.shot.src}
          />
        </button>
        <Show when={props.caption !== false && (props.shot.label || props.shot.below_fold)}>
          <figcaption class="jr-muted jr-small">
            {[props.shot.label, props.shot.below_fold ? "below the fold" : null].filter(Boolean).join(" · ")}
          </figcaption>
        </Show>
      </figure>
    </Show>
  );
}

const W = 880;

/** The marks over one picture, in the 880-wide frame the lens draws: boxes, and a ring where the click lands. */
export function MarkLayer(p: { marks: Marks; height?: number }) {
  return (
    <svg class="vp-changed" viewBox={`0 0 ${W} ${p.height ?? W / 1.6}`} preserveAspectRatio="xMidYMin slice" aria-hidden="true">
      <For each={p.marks.boxes}>
        {(b) => (
          <g classList={{ "vp-box-soon": !!p.marks.soon }}>
            <rect class="vp-changed-halo" x={b.x * W} y={b.y * (W / 1.6)} width={b.w * W} height={b.h * (W / 1.6)} rx="4" />
            <rect x={b.x * W} y={b.y * (W / 1.6)} width={b.w * W} height={b.h * (W / 1.6)} rx="4" />
          </g>
        )}
      </For>
      <Show when={p.marks.click}>
        {(c) => (
          <g class="vp-click" data-journey-click="">
            <circle cx={c().x * W} cy={c().y * W * p.marks.aspect} r="15" class="vp-click-halo" />
            <circle cx={c().x * W} cy={c().y * W * p.marks.aspect} r="15" />
            <circle cx={c().x * W} cy={c().y * W * p.marks.aspect} r="3.5" class="vp-click-dot" />
          </g>
        )}
      </Show>
    </svg>
  );
}

export function Lightbox() {
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" && lightbox()) {
      e.stopPropagation();
      setLightbox(null);
    }
  };
  onMount(() => window.addEventListener("keydown", onKey, true));
  onCleanup(() => window.removeEventListener("keydown", onKey, true));
  return (
    <Show when={lightbox()}>
      {(box) => (
        <div class="jr-lightbox" onClick={() => setLightbox(null)} data-journey-lightbox>
          <div class="jr-lightbox-pic">
            <img src={box().url} alt="" />
            <Show when={box().marks}>{(m) => <MarkLayer marks={m()} height={880 * m().aspect} />}</Show>
          </div>
        </div>
      )}
    </Show>
  );
}
