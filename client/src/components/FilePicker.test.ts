// @vitest-environment jsdom
import { createComponent, render } from "solid-js/web";
import { afterEach, expect, it, vi } from "vitest";
import FilePicker from "./FilePicker";

// Icons ship .jsx that Vitest cannot load.
vi.mock("lucide-solid", () => ({ File: () => null, Folder: () => null }));
Element.prototype.animate = (() => ({ cancel() {}, finished: Promise.resolve() })) as never; // jsdom has none

afterEach(() => vi.unstubAllGlobals());

const tick = () => new Promise((r) => setTimeout(r, 5));

/** Types `/a` then `/ab`, answers the requests in `order`, and reads the panel after each answer. */
async function pick(order: string[]) {
  const open = new Map<string, () => void>();
  vi.stubGlobal("fetch", (url: string) => new Promise((done) => {
    const path = new URL(url, "http://x").searchParams.get("path")!;
    open.set(path, () => done({ ok: true, json: async () => ({ items: [{ name: `for ${path}`, path, type: "folder" }] }) }));
  }));
  const host = document.body.appendChild(document.createElement("div"));
  const stop = render(() => createComponent(FilePicker, { onSelect: () => {} }), host);
  for (const value of ["/a", "/ab"]) {
    const el = document.body.querySelector("input")!;
    el.value = value;
    el.dispatchEvent(new InputEvent("input", { bubbles: true }));
    await tick();
  }
  const seen: { shown: (string | null)[]; loading: boolean }[] = [];
  for (const path of order) {
    open.get(path)!();
    await tick();
    seen.push({ shown: [...document.body.querySelectorAll("span.truncate")].map((x) => x.textContent), loading: document.body.textContent!.includes("Loading…") });
  }
  stop();
  host.remove();
  return seen;
}

it("shows the newest path's folders when an older answer arrives last", async () => {
  expect((await pick(["/ab", "/a"])).at(-1)).toEqual({ shown: ["for /ab"], loading: false });
});

it("keeps loading until the newest answer when an older one arrives first", async () => {
  expect(await pick(["/a", "/ab"])).toEqual([{ shown: [], loading: true }, { shown: ["for /ab"], loading: false }]);
});
