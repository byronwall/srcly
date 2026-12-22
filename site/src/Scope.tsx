import type { JSX } from 'solid-js';

/** A page section: its title, an optional lead, then the content. */
export function Scope(props: { id: string; title: string; lead?: JSX.Element; class?: string; children: JSX.Element }) {
  return <section class={`scope ${props.class ?? ''}`} id={props.id} aria-labelledby={`${props.id}-title`}>
    <div class="scope-head">
      <h2 id={`${props.id}-title`}>{props.title}</h2>
      {props.lead ? <p class="lead">{props.lead}</p> : null}
    </div>
    {props.children}
  </section>;
}
