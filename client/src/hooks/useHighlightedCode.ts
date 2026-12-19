import { createEffect, createSignal, onCleanup } from "solid-js";
import { guessLangFromPath } from "../utils/guessLangFromPath";

export function useHighlightedCode(args: {
  rawCode: () => string;
  filePath: () => string | null;
  lineFilterEnabled: () => boolean;
  lineOffset: () => number;
  targetStart: () => number | null;
  targetEnd: () => number | null;
  reduceIndentation: () => boolean;
}) {
  const [highlightedHtml, setHighlightedHtml] = createSignal("");
  const [displayStartLine, setDisplayStartLine] = createSignal<number | null>(null);
  const [displayEndLine, setDisplayEndLine] = createSignal<number | null>(null);
  const [wasIndentationReduced, setWasIndentationReduced] = createSignal(false);
  const [highlightError, setHighlightError] = createSignal<string | null>(null);
  let worker: Worker | undefined;
  let requestId = 0;

  // The last whole-file result. Going back to Whole file with the same text shows
  // it again instead of highlighting the file once more (#893).
  type WholeKey = { text: string; language: string; reduce: boolean };
  type Result = { html: string; start: number | null; end: number | null; reduced: boolean };
  let wholeRequest: (WholeKey & { id: number }) | null = null;
  let whole: (WholeKey & { result: Result }) | null = null;
  const apply = (r: Result) => {
    setHighlightedHtml(r.html);
    setDisplayStartLine(r.start);
    setDisplayEndLine(r.end);
    setWasIndentationReduced(r.reduced);
  };

  const getWorker = () => {
    if (worker) return worker;
    worker = new Worker(new URL("../workers/highlight.worker.ts", import.meta.url), {
      type: "module",
    });
    worker.onmessage = (event: MessageEvent<{
      id: number;
      html?: string;
      start?: number;
      end?: number;
      wasIndentationReduced?: boolean;
      /** The top of a whole file, sent before the rest is highlighted. */
      partial?: boolean;
      error?: string;
    }>) => {
      const result = event.data;
      if (result.id !== requestId) return;
      if (result.error) {
        setHighlightError(`Could not highlight this file: ${result.error}`);
        setHighlightedHtml("");
        return;
      }
      setHighlightError(null);
      performance.mark("highlight:apply", { detail: { id: result.id } });
      const r: Result = {
        html: result.html ?? "",
        start: result.start ?? null,
        end: result.end ?? null,
        reduced: Boolean(result.wasIndentationReduced),
      };
      if (result.partial) {
        apply(r);
        return;
      }
      if (wholeRequest?.id === result.id) whole = { ...wholeRequest, result: r };
      apply(r);
    };
    worker.onerror = (event) => {
      requestId++;
      worker?.terminate();
      worker = undefined;
      setHighlightError(`Syntax highlighting failed: ${event.message}`);
      setHighlightedHtml("");
    };
    return worker;
  };

  createEffect(() => {
    const text = args.rawCode();
    const path = args.filePath();
    const useLineFilter = args.lineFilterEnabled();
    const offset = args.lineOffset();
    const shouldReduceIndent = args.reduceIndentation();
    const tStart = args.targetStart();
    const tEnd = args.targetEnd();
    const id = ++requestId;
    setHighlightError(null);

    if (!text || !path) {
      setHighlightedHtml("");
      setDisplayStartLine(null);
      setDisplayEndLine(null);
      setWasIndentationReduced(false);
      return;
    }

    const target =
      typeof tStart === "number" && typeof tEnd === "number"
        ? { start: tStart, end: tEnd }
        : null;

    const language = guessLangFromPath(path);
    const isWhole = !useLineFilter || !target;
    if (isWhole && whole && whole.text === text && whole.language === language && whole.reduce === shouldReduceIndent) {
      apply(whole.result);
      return;
    }
    wholeRequest = isWhole ? { id, text, language, reduce: shouldReduceIndent } : null;

    try {
      // A mark per job, so a measurement can count them (e2e/viewer-latency.spec.ts).
      performance.mark("highlight:post", { detail: { id, useLineFilter } });
      getWorker().postMessage({
        id,
        text,
        language,
        useLineFilter,
        offset,
        target,
        reduceIndentation: shouldReduceIndent,
      });
    } catch (error) {
      setHighlightError(`Could not start syntax highlighting: ${String(error)}`);
    }
  });

  onCleanup(() => {
    requestId++;
    worker?.terminate();
  });

  return {
    highlightedHtml,
    displayStartLine,
    displayEndLine,
    wasIndentationReduced,
    highlightError,
  };
}
