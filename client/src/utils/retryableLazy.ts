import { createComponent, createMemo, createResource, untrack, type Component, type JSX } from "solid-js";

/**
 * `lazy()` that forgets a failed import. Solid's `lazy` keeps the first promise forever, so a chunk that failed
 * while the server was away stays failed until a reload. Here the next mount (an error boundary's reset) imports
 * again. Client-only: no hydration context.
 */
export function retryableLazy<P extends object>(load: () => Promise<{ default: Component<P> }>): Component<P> & { preload: () => Promise<Component<P>> } {
  let loaded: Component<P> | undefined;
  let pending: Promise<Component<P>> | undefined;
  const get = () =>
    (pending ??= load().then(
      (m) => (loaded = m.default),
      (e) => {
        pending = undefined;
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
