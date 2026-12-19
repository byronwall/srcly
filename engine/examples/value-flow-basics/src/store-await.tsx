import { createStore } from "solid-js/store";

export async function AwaitedStoreValue() {
  const [store, set] = createStore({ k: "OLD" }); // @produces store-await initialization proven @no-caveat store-await
  const promise = Promise.resolve("NEW");
  set("k", (await promise) as string); // @produces store-await write partial "await promise" @no-caveat store-await
  return store.k; // @trace store-await backward store.k
}

// A settled function is an updater. Its return may change the field.
export async function AwaitedStoreUpdater() {
  const [store, set] = createStore({ k: "OLD" }); // @produces store-await-updater initialization proven @caveat store-await-updater write
  const promise = Promise.resolve(() => "NEW");
  set("k", await promise);
  return store.k; // @trace store-await-updater backward store.k
}
