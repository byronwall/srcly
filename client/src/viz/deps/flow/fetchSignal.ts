import { createEffect, createSignal, on } from "solid-js";

/**
 * A fetch keyed by `source`, kept in plain signals. Unlike `createResource`,
 * reading it never suspends: the graph view sits under the treemap's
 * Suspense, which would swap the whole view for its fallback.
 */
export function createFetch<S, T>(source: () => S | null | undefined, fetcher: (key: S) => Promise<T>, options: { keepPrevious?: boolean } = {}) {
  const [value, setValue] = createSignal<T | undefined>();
  // The key `value` answers. With `keepPrevious`, the value outlives its key while the next one loads.
  const [valueKey, setValueKey] = createSignal<S | undefined>();
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal<Error | null>(null);
  // Bumped by `retry` to ask again for the same key.
  const [attempt, setAttempt] = createSignal(0);
  let token = 0;
  createEffect(
    on([source, attempt], ([key]) => {
      const mine = ++token;
      setError(null);
      // Anchor requests must not present a previous graph as the new request.
      if (options.keepPrevious === false) setValue(undefined);
      if (key === null || key === undefined) {
        setValue(undefined);
        setLoading(false);
        return;
      }
      setLoading(true);
      fetcher(key).then(
        (v) => {
          if (mine !== token) return;
          setValue(() => v);
          setValueKey(() => key);
          setLoading(false);
        },
        (e) => {
          if (mine !== token) return;
          setError(e instanceof Error ? e : new Error(String(e)));
          setLoading(false);
        },
      );
    }),
  );
  return { value, valueKey, loading, error, retry: () => setAttempt((n) => n + 1) };
}
