const timers = new WeakMap<HTMLElement, ReturnType<typeof setTimeout>>();

/** Copy text and show it on the button for a moment. A second click starts the moment again. */
export async function copy(button: HTMLElement, text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch { return; /* The text stays selectable when the clipboard is not available. */ }
  // One button at a time says "Copied".
  document.querySelectorAll<HTMLElement>('.is-copied').forEach(reset);
  button.dataset.label ??= button.textContent ?? '';
  button.textContent = 'Copied';
  button.classList.add('is-copied');
  timers.set(button, setTimeout(() => reset(button), 1300));
}
function reset(button: HTMLElement) {
  clearTimeout(timers.get(button));
  button.classList.remove('is-copied');
  button.textContent = button.dataset.label!;
}

export function CopyButton(props: { class: string; label: string; text: () => Promise<string> }) {
  return <button type="button" class={props.class} onClick={async event => { const button = event.currentTarget; await copy(button, await props.text()); }}>{props.label}</button>;
}
