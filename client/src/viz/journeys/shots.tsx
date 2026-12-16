import { Show, createSignal, onCleanup, onMount } from "solid-js";
import type { Shot } from "./model";

// Screenshots a map names, shared by the step lanes and the rail: one look, one lightbox.

const [lightbox, setLightbox] = createSignal<string | null>(null);
export const openLightbox = (url: string) => setLightbox(url);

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
      {(src) => (
        <div class="jr-lightbox" onClick={() => setLightbox(null)} data-journey-lightbox>
          <img src={src()} alt="" />
        </div>
      )}
    </Show>
  );
}
