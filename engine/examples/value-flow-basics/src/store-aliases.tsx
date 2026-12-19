import { createStore, unwrap } from "solid-js/store";

// A second store shares the branch it receives. The source's other branch stays separate.
export function SecondStore() {
  const [s] = createStore({
    a: { k: "OLD" }, // @produces store-second initialization proven @caveat store-second mutable
    b: { k: "B" }, // @produces store-sibling initialization proven @no-caveat store-sibling
  });
  const [, set] = createStore(s.a);
  set("k", "NEW");
  return [s.a.k, s.b.k]; // @trace store-second backward s.a.k @trace store-sibling backward s.b.k
}

export function DestructuredStore() {
  const [s] = createStore({ a: { k: "OLD" } }); // @produces store-destructure initialization proven @caveat store-destructure mutable
  const { a } = s;
  const raw = unwrap(a);
  raw.k = "NEW";
  return s.a.k; // @trace store-destructure backward s.a.k
}

// A read through the plain object cannot change the store.
export function ReadStoreAlias() {
  const [s] = createStore({ a: { k: "OLD" } }); // @produces store-alias-read initialization proven @no-caveat store-alias-read
  const { a: branch } = s;
  return [unwrap(branch).k, s.a.k]; // @trace store-alias-read backward s.a.k
}

export function AliasMoved() {
  const [s] = createStore({ a: { k: "A" }, b: { k: "B" } }); // @produces store-reassigned initialization proven @caveat store-reassigned mutable
  let branch = s.a;
  branch = s.b;
  const raw = unwrap(branch);
  raw.k = "NEW";
  return s.b.k; // @trace store-reassigned backward s.b.k
}
