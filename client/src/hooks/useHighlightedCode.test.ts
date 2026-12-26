// @vitest-environment jsdom
import { createRoot, createSignal } from "solid-js";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useHighlightedCode } from "./useHighlightedCode";
import { guessLangFromPath } from "../utils/guessLangFromPath";
import { stripShikiPreNewlines } from "../utils/shikiHtml";

// A big file shows its top lines before the rest is highlighted (#893).
class FakeWorker {
  static all: FakeWorker[] = [];
  posted: { id: number }[] = [];
  onmessage: ((e: { data: unknown }) => void) | null = null;
  onerror: unknown = null;
  constructor() {
    FakeWorker.all.push(this);
  }
  postMessage(m: { id: number }) {
    this.posted.push(m);
  }
  terminate() {}
  reply(data: unknown) {
    this.onmessage?.({ data });
  }
}

const mount = () =>
  createRoot((dispose) => {
    const [filter, setFilter] = createSignal(false);
    const h = useHighlightedCode({
      rawCode: () => "x",
      filePath: () => "a.ts",
      lineFilterEnabled: filter,
      lineOffset: () => 0,
      targetStart: () => 5,
      targetEnd: () => 6,
      reduceIndentation: () => false,
    });
    return { h, setFilter, dispose };
  });

describe("the highlighted code", () => {
  afterEach(() => {
    FakeWorker.all = [];
    vi.unstubAllGlobals();
  });

  it("paints a partial reply, then the full one, and reuses the full one for Whole file", () => {
    vi.stubGlobal("Worker", FakeWorker);
    const { h, setFilter, dispose } = mount();
    const w = FakeWorker.all[0];
    w.reply({ id: 1, html: "top", start: 1, end: 300, partial: true });
    expect(h.highlightedHtml()).toBe("top");
    w.reply({ id: 1, html: "all", start: 1, end: 6000 });
    expect(h.highlightedHtml()).toBe("all");
    setFilter(true);
    w.reply({ id: 2, html: "slice", start: 1, end: 9 });
    setFilter(false);
    expect(h.highlightedHtml()).toBe("all");
    expect(w.posted.length).toBe(2);
    dispose();
  });

  it("does not reuse a partial reply as the whole file", () => {
    vi.stubGlobal("Worker", FakeWorker);
    const { h, setFilter, dispose } = mount();
    const w = FakeWorker.all[0];
    w.reply({ id: 1, html: "top", start: 1, end: 300, partial: true });
    setFilter(true);
    w.reply({ id: 2, html: "slice", start: 1, end: 9 });
    setFilter(false);
    expect(w.posted.length).toBe(3); // a new whole-file job, not the partial
    expect(h.highlightedHtml()).toBe("slice");
    dispose();
  });
});

it("gives a plain-text blank line the empty line the styles size, and highlights .mjs and .cjs", () => {
  const blank = '<span class="line"><span></span></span>';
  expect(stripShikiPreNewlines(`<code>${blank}\n${blank}</code>`)).toBe('<code><span class="line"></span><span class="line"></span></code>');
  expect([guessLangFromPath("a.mjs"), guessLangFromPath("a.CJS")]).toEqual(["js", "js"]);
});
