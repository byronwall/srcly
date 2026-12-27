import type { Job } from "./known";
const inner: Job = { name: "a", run() {} };
const SET: Record<string, Job> = { inner, swapped: { name: "b", run() {} } };
const HOOK: { open(): void; shut(): void } = { open() {}, shut() {} };
export function go(open: () => void, shut: () => void) {
  SET.swapped = inner;
  SET.inner.run();
  SET.swapped.run();
  Object.assign(HOOK, { open }, { shut });
  HOOK.open = open;
  HOOK.open();
  HOOK.shut();
}
