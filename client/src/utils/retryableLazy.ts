import { createComponent, createMemo, createResource, untrack, type Component, type JSX } from "solid-js";

/**
 * `lazy()` that forgets a failed import. Solid's `lazy` keeps the first promise forever, so a chunk that failed
 * while the server was away stays failed until a reload. Here the next mount (an error boundary's reset) imports
 * again. Client-only: no hydration context.
 */
export function retryableLazy<P extends object>(load: () => Promise<{ default: Component<P> }>): Component<P> & { preload: () => Promise<Component<P>> } {
  let loaded: Component<P> | undefined;
  let pending: Promise<Component<P>> | undefined;
  // Some browsers keep a failed module fetch for the page's life, so importing the same URL fails again even with
  // the server back. After a failure, ask for the chunk the error names under a fresh URL.
  let failed: string | undefined;
  let tries = 0;
  const attempt = () =>
    failed
      ? (import(/* @vite-ignore */ `${failed}?retry=${++tries}`) as Promise<{ default: Component<P> }>)
      : load();
  const get = () =>
    (pending ??= attempt().then(
      (m) => (loaded = m.default),
      (e) => {
        pending = undefined;
        failed = failedChunk(e) ?? failed;
        throw e;
      },
    ));
  const Wrapped = (props: P): JSX.Element => {
    if (loaded) return untrack(() => createComponent(loaded!, props));
    const [comp] = createResource(get);
    return createMemo(() => {
      const C = comp();
      return C ? untrack(() => createComponent(C, props)) : undefined;
    }) as unknown as JSX.Element;
  };
  return Object.assign(Wrapped, { preload: get });
}

/** The built chunk a failed dynamic import names (`…/assets/View-abc123.js`); none in the dev server. */
export function failedChunk(e: unknown): string | undefined {
  const msg = e instanceof Error ? e.message : String(e);
  return /(https?:\/\/[^\s'"]+\/assets\/[^\s'"?]+\.js)/.exec(msg)?.[1];
}
