import { Show, batch, createEffect, createMemo, createResource, createSignal, on, onCleanup, onMount } from "solid-js";
import { useAutoScrollSelection } from "../../hooks/useAutoScrollSelection";
import { useFileContent } from "../../hooks/useFileContent";
import { useHighlightedCode } from "../../hooks/useHighlightedCode";
import { useMetricMarkers } from "../../hooks/useMetricMarkers";
import { guessLangFromPath } from "../../utils/guessLangFromPath";
import { getEffectiveChildren } from "../../utils/structureTree";
import { groupHits, hasMarkers, hitsInRange, markMetric, stepHit, type ScopeSpan } from "../../utils/metricMarkers";
import { metricDef, useMetricsStore } from "../../utils/metricsStore";
import { languageForPath } from "../../utils/metricApplicability";
import { witnessOf } from "../../utils/explorerColumns";
import { CodeModalHeader } from "./CodeModalHeader";
import { CodePane, type CodeOverlay } from "./CodePane";
import { DialogShell } from "../dialog/DialogShell";
import { MarkdownPane } from "./MarkdownPane";
import { MetricsSidebar } from "./MetricsSidebar";
import { InspectMenu } from "./InspectMenu";
import { fetchFileSymbols, fetchSymbolAt } from "../../symbols/api";
import type { OutlineSymbols } from "./OutlinePopover";
import { identifierRangeAt } from "../../symbols/identifier";
import { refsPatch, traceAnchorPatch } from "../../navigation/nodeActions";
import { ValueFlowLedger } from "./ValueFlowLedger";
import { createEffectsQuery, EffectsPanel } from "../../dataflow/EffectsPanel";
import { createValueFlowInspector } from "../../investigation/valueFlowInspector";
import { atFromTreePath } from "../../navigation/location";
import { go } from "../../navigation/store";
import { caretColumn, caretOffsetIn } from "../../investigation/selectionSpan";

interface CodeModalProps {
  isOpen: boolean;
  filePath: string | null;
  startLine?: number | null;
  endLine?: number | null;
  onClose: () => void;
  fileNode?: any;
  scopeNode?: any;
  /** Read the file from this Git revision instead of the disk. */
  gitRef?: string | null;
  /** The side selected in Changes, shown beside the source path. */
  revisionSide?: "base" | "head";
  /** Scan root for live source; the exact Git worktree root for a historical revision. */
  rootPath?: string;
  /** The saved implicit-state run behind the scan's tree (`state_snapshot` on its root): the viewer marks from it. */
  stateSnapshot?: string;
  /** The saved data-flow facts run behind the scan's tree (`facts_snapshot` on its root). */
  factsSnapshot?: string;
  /** Open another file of the scan at a line (a ledger row elsewhere); the viewer keeps its ledger. */
  onOpenSource?: (absPath: string, line: number) => void;
}

const coerceLine = (v: unknown): number | null => {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim()) {
    const n = Number(v);
    if (Number.isFinite(n)) return n;
  }
  return null;
};

const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));

export default function CodeModal(props: CodeModalProps) {
  const [targetStartLine, setTargetStartLine] = createSignal<number | null>(
    props.startLine ?? null
  );
  const [targetEndLine, setTargetEndLine] = createSignal<number | null>(
    props.endLine ?? null
  );
  const [selectedScopeNode, setSelectedScopeNode] = createSignal<any | null>(
    null
  );
  const [lineFilterEnabled, setLineFilterEnabled] = createSignal(false);
  const [lineOffset, setLineOffset] = createSignal(4);
  const [reduceIndentation, setReduceIndentation] = createSignal(true);
  const [viewMode, setViewMode] = createSignal<"code" | "preview">("code");
  const [outlineOpen, setOutlineOpen] = createSignal(false);
  const [activeMetric, setActiveMetric] = createSignal<string | null>(null);
  const [cursorLine, setCursorLine] = createSignal<number | null>(null);

  let contentScrollRef: HTMLDivElement | undefined;
  const contentContainerEl = () => contentScrollRef;

  const { rawCode, loading, error, totalLines } = useFileContent({
    isOpen: () => props.isOpen,
    filePath: () => props.filePath,
    gitRef: () => props.gitRef,
    repoRoot: () => props.rootPath,
  });

  const markers = useMetricMarkers({
    filePath: () => (props.isOpen ? props.filePath : null),
    gitRef: () => props.gitRef,
    repoRoot: () => props.rootPath,
    stateSnapshot: () => props.stateSnapshot,
    factsSnapshot: () => props.factsSnapshot,
  });

  const {
    highlightedHtml,
    displayStartLine,
    displayEndLine,
    highlightError,
  } = useHighlightedCode({
    rawCode,
    filePath: () => props.filePath,
    lineFilterEnabled,
    lineOffset,
    targetStart: targetStartLine,
    targetEnd: targetEndLine,
    reduceIndentation,
  });

  // Sync internal selection state from external props (treemap/graph selection).
  // Only when what was asked for changes: the tree is read again when a background
  // check ends, and that must not drop the function the reader picked.
  const asked = createMemo(() => [props.filePath, props.startLine, props.endLine, props.scopeNode?.name].join("\n"));
  createEffect(on(asked, () => {
    const s = props.startLine ?? null;
    const e = props.endLine ?? null;
    const scope = props.scopeNode ?? null;

    batch(() => {
      setTargetStartLine(s);
      setTargetEndLine(e);
      setSelectedScopeNode(scope);
    });
  }));

  createEffect(() => {
    if (!props.isOpen || !props.filePath) return;
    const sLine = targetStartLine();
    const eLine = targetEndLine();
    const hasRange =
      typeof sLine === "number" &&
      typeof eLine === "number" &&
      sLine > 0 &&
      eLine >= sLine;
    setLineFilterEnabled(hasRange);

    if (guessLangFromPath(props.filePath) === "md" && !props.revisionSide) {
      setViewMode("preview");
    } else {
      setViewMode("code");
    }
  });

  const hasSelection = () =>
    lineFilterEnabled() &&
    typeof targetStartLine() === "number" &&
    typeof targetEndLine() === "number";

  const { resetAutoScroll } = useAutoScrollSelection({
    isOpen: () => props.isOpen,
    viewMode,
    hasSelection,
    loading,
    contentContainerEl,
    contentKey: () => rawCode(),
  });

  const displayStart = () => displayStartLine() ?? 1;
  const displayEnd = () => displayEndLine() ?? totalLines() ?? 1;

  /** Scroll a file line to the middle of the code view and flash it. */
  const scrollToLine = (line: number, flash = true) => {
    const container = contentScrollRef;
    if (!container) return;
    const lineEls = container.querySelectorAll<HTMLElement>("span.line");
    const el = lineEls[line - displayStart()];
    if (!el) return;
    // Stepping between hits glides; a re-sliced view just lands.
    el.scrollIntoView({ block: "center", behavior: flash ? "smooth" : "auto" });
    if (flash) {
      el.classList.remove("line-flash");
      void el.offsetWidth; // restart the animation
      el.classList.add("line-flash");
    }
  };

  // Lines to bring into view once the next highlight lands (a new slice
  // re-renders asynchronously in the worker).
  let pendingScroll: { line: number; flash: boolean } | null = null;
  const scrollAfterRender = (line: number, flash = false) => {
    const target = { line, flash };
    pendingScroll = target;
    // An unchanged slice never re-renders; scroll anyway.
    setTimeout(() => {
      if (pendingScroll !== target) return;
      pendingScroll = null;
      scrollToLine(line, flash);
    }, 400);
  };
  createEffect(
    on(highlightedHtml, () => {
      const target = pendingScroll;
      if (!target) return;
      pendingScroll = null;
      queueMicrotask(() => scrollToLine(target.line, target.flash));
    })
  );

  /** Selection ↔ whole file, keeping the selected scope (or the cursor hit) in view. */
  const setShowSelection = (next: boolean) => {
    const anchor = cursorLine() ?? targetStartLine();
    if (anchor !== null) scrollAfterRender(anchor);
    setLineFilterEnabled(next);
  };

  // --- Outline symbols: exports and incoming references -----------------

  // Fetched the first time the outline opens for this file, never on file open:
  // a cold index can take seconds, and the outline never waits for it.
  const [outlineSeen, setOutlineSeen] = createSignal(false);
  createEffect(on(() => props.filePath, () => setOutlineSeen(false)));
  createEffect(() => outlineOpen() && setOutlineSeen(true));
  const [fileSymbolsRes] = createResource(
    () => {
      if (!outlineSeen() || props.gitRef || !props.rootPath || !props.filePath) return false;
      const file = atFromTreePath(props.filePath, props.rootPath);
      return file ? { path: props.rootPath, file } : false;
    },
    (req) => fetchFileSymbols(req).then(
      (res): OutlineSymbols => ({ state: "ok", hits: res.hits, binder: res.index.binder, binderReason: res.index.binderReason }),
      (err): OutlineSymbols => ({ state: "error", reason: err instanceof Error ? err.message : String(err) })
    )
  );
  const outlineSymbols = (): OutlineSymbols => {
    if (props.gitRef) return { state: "error", reason: "Exports and references are indexed for the working tree only" };
    return fileSymbolsRes.loading ? { state: "loading" } : fileSymbolsRes() ?? { state: "loading" };
  };

  // --- Metric overlay ---------------------------------------------------

  // --- Value flow (right-click → Inspect value flow) ----------------------

  const inspector = createValueFlowInspector({
    root: () => (props.gitRef ? undefined : props.rootPath),
    file: () => props.filePath,
    // Trace from here: the graph view anchored at the expression, in that direction.
    onTrace: (candidate, direction) => {
      const at = props.rootPath && props.filePath ? atFromTreePath(props.filePath, props.rootPath) : null;
      if (at === null) return;
      // Go first: the graph is a new place, so the app's code view is already closed and its onClose adds no Back step.
      go(traceAnchorPatch({ file: at, span: candidate.span }, direction));
      props.onClose();
    },
    // Show references: the symbol the index binds at the caret's position, never a search by name.
    onReferences: async ({ line, column }) => {
      const at = props.rootPath && props.filePath ? atFromTreePath(props.filePath, props.rootPath) : null;
      const text = (rawCode() ?? "").split("\n")[line - 1] ?? "";
      // The identifier's first column: a caret just past its last letter still names it.
      const word = identifierRangeAt(text, column);
      if (at === null || !word || !props.rootPath) return "No name here";
      const name = word.name;
      const res = await fetchSymbolAt({ path: props.rootPath, file: at, line, column: word.column, name });
      if (!res.id) return res.candidates.length ? `"${name}" could be ${res.candidates.length} symbols here` : `No symbol is bound to "${name}" here`;
      go(refsPatch({ symbol: res.id }));
      props.onClose();
      return null;
    },
  });
  /** The ledger's rows are marked through the metric overlay while this is on. */
  const [ledgerMarked, setLedgerMarked] = createSignal(false);
  // What the selected scope touches (M6): keyed on the scope's start line; nothing at a git ref.
  // With no scope picked, use the function enclosing an explicit source line.
  // A whole-file selection has no position (file nodes use a start line of 0).
  const effectsLine = () => {
    const scope = selectedScopeNode();
    return [scope?.type === "file" ? null : coerceLine(scope?.start_line), targetStartLine(), cursorLine()]
      .find((line): line is number => line !== null && Number.isInteger(line) && line > 0);
  };
  const effectsFile = () => !props.gitRef && props.rootPath && props.filePath && /\.(tsx?|mts|cts|jsx?)$/.test(props.filePath);
  const effects = createEffectsQuery(() => {
    const line = effectsLine();
    if (!effectsFile() || line === undefined || !props.rootPath || !props.filePath) return null;
    return { root: props.rootPath, file: props.filePath, line };
  });
  const ledgerRows = createMemo(() => {
    const state = inspector.ledger();
    return state?.phase === "done" ? state.ledger.rows.filter((row) => row.absPath === props.filePath) : [];
  });
  createEffect(
    on(inspector.ledger, (state) => {
      if (state?.phase !== "done") return;
      setActiveMetric(null);
      setLedgerMarked(true);
      const first = ledgerRows()[0];
      if (first) jumpToLedgerRow(first.line);
    })
  );

  const onCodeContextMenu = (event: MouseEvent) => {
    if (viewMode() !== "code" || props.gitRef || !props.rootPath || !contentScrollRef) return;
    const lineEl = event.target instanceof Element ? event.target.closest<HTMLElement>("span.line") : null;
    if (!lineEl) return;
    const index = [...contentScrollRef.querySelectorAll<HTMLElement>("span.line")].indexOf(lineEl);
    if (index < 0) return;
    const line = displayStart() + index;
    const raw = (rawCode() ?? "").split("\n")[line - 1] ?? "";
    const offset = caretOffsetIn(lineEl, event.clientX, event.clientY);
    const column = (offset !== null ? caretColumn(raw, lineEl.textContent ?? "", offset) : null) ?? raw.length - raw.trimStart().length + 1;
    event.preventDefault();
    inspector.openMenu({ x: event.clientX, y: event.clientY, line, column });
  };

  const KIND_WORD: Record<string, string> = { input: "Input", transfer: "Transfer", fallback: "Fallback", branch: "Branch", transform: "Transform", terminal: "Terminal", boundary: "Boundary" };
  const ledgerHits = createMemo(() =>
    groupHits(ledgerRows().map((row) => ({ line: row.span.startLine, end_line: row.span.endLine, note: `${KIND_WORD[row.kind]} (${row.status}): ${row.note ?? row.label}` })))
  );
  const showLedger = () => ledgerMarked() && !activeMetric() && ledgerRows().length > 0;

  // Selection attributes each mark to the selected scope; the whole file to the function it counts for.
  const selectionScope = (): ScopeSpan | null => {
    const node = selectedScopeNode();
    const line = coerceLine(node?.start_line);
    const end = coerceLine(node?.end_line);
    if (!hasSelection() || !node || node.type === "file" || line === null || end === null) return null;
    return { name: String(node.name ?? ""), line, end_line: end };
  };
  const markView = (scope: ScopeSpan | null) => {
    const w = props.fileNode ? witnessOf(props.fileNode, "complexity") : null;
    return { scope, witness: w ? { name: w.name, line: w.start_line, end_line: w.end_line } : null, language: languageForPath(props.filePath ?? "") };
  };
  const fileMarks = createMemo(() => markMetric(markers(), activeMetric() ?? "", markView(null)));
  const shownMarks = createMemo(() => {
    const scope = selectionScope();
    if (!scope) return fileMarks();
    return markMetric(markers(), activeMetric() ?? "", { ...markView(scope), range: { start: displayStart(), end: displayEnd() } });
  });
  const allHits = createMemo(() => (showLedger() ? ledgerHits() : fileMarks().hits));
  const visibleHits = createMemo(() =>
    hitsInRange(showLedger() ? ledgerHits() : shownMarks().hits, displayStart(), displayEnd())
  );
  const outsideHits = () => allHits().length - hitsInRange(allHits(), displayStart(), displayEnd()).length;
  const markSummary = () => (activeMetric() && !showLedger() ? shownMarks().summary : null);

  const overlay = createMemo<CodeOverlay | null>(() => {
    if (showLedger()) {
      return { label: "Value flow", tone: "good", hits: visibleHits(), outside: outsideHits(), cursorLine: cursorLine() };
    }
    const id = activeMetric();
    if (!id) return null;
    const def = metricDef(id);
    return {
      label: def?.viewer_label ?? def?.label ?? id,
      tone: "hot",
      hits: visibleHits(),
      outside: outsideHits(),
      cursorLine: cursorLine(),
    };
  });

  const goToHit = (line: number) => {
    setCursorLine(line);
    scrollToLine(line);
  };

  const step = (direction: 1 | -1) => {
    const next = stepHit(visibleHits(), cursorLine(), direction);
    if (next) goToHit(next.line);
  };

  /** From the findings list: mark every finding and put the cursor on this one. */
  const jumpToFinding = (line: number) => {
    setViewMode("code");
    if (line < displayStart() || line > displayEnd()) setLineFilterEnabled(false);
    if (activeMetric() !== "finding_count") setActiveMetric("finding_count");
    // After the metric effect lands on the first hit, move to this one.
    queueMicrotask(() => {
      setCursorLine(line);
      scrollAfterRender(line, true);
    });
  };

  /** From the ledger: go to a row's line, keeping the ledger's marks. */
  const jumpToLedgerRow = (line: number) => {
    setViewMode("code");
    if (line < displayStart() || line > displayEnd()) setLineFilterEnabled(false);
    queueMicrotask(() => {
      setCursorLine(line);
      scrollAfterRender(line, true);
    });
  };

  const toggleMetric = (id: string) => {
    setLedgerMarked(false);
    setViewMode("code");
    setCursorLine(null);
    setActiveMetric(activeMetric() === id ? null : id);
  };

  // Opening a file marks the map's color metric by default, as picking it in the list would.
  const { metric: colorMetric } = useMetricsStore();
  let autoMarkedFor: string | null = null;
  let autoId: string | null = null;
  let autoMarked = false;
  createEffect(() => {
    const m = markers();
    const path = props.filePath ?? null;
    if (!m || !path || autoMarkedFor === path) return;
    autoMarkedFor = path;
    const id = colorMetric();
    if (!hasMarkers(m, id) || activeMetric() || ledgerMarked()) return;
    autoMarked = true;
    autoId = id;
    setActiveMetric(id);
  });

  // Picking a metric lands on its first hit once the lines are marked.
  createEffect(
    on(activeMetric, (id) => {
      if (!id) return;
      // The default mark keeps a line the viewer was opened at, and only scrolls:
      // moving the cursor would pick a function for Effects before the user does.
      const auto = autoMarked;
      if (auto) {
        autoMarked = false;
        if (targetStartLine() !== null) return;
      }
      queueMicrotask(() => {
        const first = visibleHits().find((h) => !h.context) ?? visibleHits()[0];
        if (first && auto) scrollToLine(first.line);
        else if (first) goToHit(first.line);
      });
    })
  );

  // A new slice (scope change, whole file) drops a cursor it no longer shows.
  createEffect(
    on(visibleHits, (hits) => {
      const c = cursorLine();
      // While the file loads the shown range is line 1 only, so every hit looks out of range.
      if (totalLines() === null) return;
      if (c !== null && !hits.some((h) => h.line === c)) setCursorLine(null);
    })
  );

  // --- Keyboard -----------------------------------------------------------

  const handleKeyDown = (event: KeyboardEvent) => {
    if (!props.isOpen) return;
    if (event.key === "Escape") {
      event.stopPropagation();
      // Taken here: the view under the code view must not step up on the same key.
      event.preventDefault();
      // The default mark is not a choice: Escape still closes the viewer.
      if (activeMetric() && activeMetric() !== autoId) setActiveMetric(null);
      else if (showLedger()) setLedgerMarked(false);
      else props.onClose();
      return;
    }
    if (isTyping(event.target) || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === "/" && getEffectiveChildren(props.fileNode).length && viewMode() === "code") {
      event.preventDefault();
      setOutlineOpen(true);
    } else if ((event.key === "]" || event.key === "[") && (activeMetric() || showLedger())) {
      event.preventDefault();
      step(event.key === "]" ? 1 : -1);
    }
  };

  onMount(() => {
    window.addEventListener("keydown", handleKeyDown);
    onCleanup(() => {
      window.removeEventListener("keydown", handleKeyDown);
    });
  });

  // --- Selection ------------------------------------------------------------

  const applySelectionFromNode = (node: any) => {
    const s = coerceLine(node?.start_line);
    const e = coerceLine(node?.end_line);
    if (s === null || e === null) return;
    // One write, so the highlighter posts one job: a write at a time posted a
    // whole-file job first, and the selection's job waited behind it (#893).
    batch(() => {
      setTargetStartLine(s);
      setTargetEndLine(e);
      setLineFilterEnabled(true);
      setSelectedScopeNode(node);
    });
  };

  const clearSelection = () =>
    batch(() => {
      setTargetStartLine(null);
      setTargetEndLine(null);
      setLineFilterEnabled(false);
      setSelectedScopeNode(null);
    });

  const selectScope = (node: any | null) => {
    resetAutoScroll();
    if (!node) {
      clearSelection();
      scrollAfterRender(1);
      return;
    }
    applySelectionFromNode(node);
    const s = coerceLine(node?.start_line);
    if (s !== null) scrollAfterRender(s);
  };

  const baseName = () => {
    if (!props.filePath) return "";
    const parts = props.filePath.split(/[\\/]/);
    return parts[parts.length - 1] || props.filePath;
  };

  const hasLineRange = () =>
    typeof targetStartLine() === "number" &&
    typeof targetEndLine() === "number" &&
    targetStartLine()! > 0 &&
    targetEndLine()! >= targetStartLine()!;

  return (
    // Keyed so switching `filePath` remounts the modal content and avoids a one-frame
    // flash of stale highlighted HTML before the async loaders reset state.
    <Show when={props.isOpen && props.filePath} keyed>
      <DialogShell
        open={Boolean(props.isOpen && props.filePath)}
        onClose={props.onClose}
        size="xl"
      >
          <CodeModalHeader
            filePath={props.filePath!}
            rootPath={props.rootPath}
            baseName={baseName()}
            gitRef={props.gitRef}
            revisionSide={props.revisionSide}
            onClose={props.onClose}
            rawCode={rawCode}
            hasLineRange={hasLineRange}
            isMarkdown={() => guessLangFromPath(props.filePath!) === "md"}
            viewMode={viewMode}
            setViewMode={setViewMode}
            reduceIndentation={reduceIndentation}
            setReduceIndentation={setReduceIndentation}
            lineFilterEnabled={lineFilterEnabled}
            setLineFilterEnabled={setShowSelection}
            lineOffset={lineOffset}
            setLineOffset={(n) => setLineOffset(Math.max(0, Math.floor(n)))}
          />

          <main class="relative flex flex-1 overflow-hidden bg-[var(--plc-surface)]" data-code-file={props.filePath ?? undefined} data-code-start={props.startLine ?? undefined}>
            <MetricsSidebar
              fileNode={props.fileNode}
              scopeNode={selectedScopeNode()}
              scopeName={() => selectedScopeNode()?.name ?? null}
              canLocate={(id) => hasMarkers(markers(), id)}
              activeMetric={activeMetric}
              onToggleMetric={toggleMetric}
              markSummary={markSummary}
              onSelectNode={selectScope}
              filePath={props.filePath}
              gitRef={props.gitRef}
              onJumpToFinding={jumpToFinding}
              effects={
                <Show when={effects()} fallback={
                  <Show when={effectsFile() && effectsLine() === undefined}>
                    <section aria-label="Function effects" data-effects-state="unselected" class="mt-3 text-[12px]">
                      <h3 class="pb-0.5 pt-2 text-[10.5px] font-semibold uppercase tracking-wide text-[var(--plc-on-subtle)]">Effects</h3>
                      <p class="pl-1.5 text-[11px] text-[var(--plc-on-muted)]">Choose a function from the outline to see what it touches.</p>
                    </section>
                  </Show>
                }>
                  {(state) => (
                    <div class="mt-3">
                      <EffectsPanel state={state()} title={selectedScopeNode()?.name ? `Effects of ${selectedScopeNode().name}` : `Effects of the function at line ${effectsLine()}`} onOpen={(absPath, line) => { if (absPath === props.filePath) jumpToLedgerRow(line); }} />
                    </div>
                  )}
                </Show>
              }
              ledger={
                <Show when={inspector.ledger()}>
                  {(state) => (
                    <ValueFlowLedger
                      state={state()}
                      filePath={props.filePath}
                      marked={showLedger()}
                      onToggleMarks={() => {
                        if (showLedger()) setLedgerMarked(false);
                        else {
                          setActiveMetric(null);
                          setLedgerMarked(true);
                        }
                      }}
                      onJump={jumpToLedgerRow}
                      onOpen={props.onOpenSource && ((absPath, line) => {
                        props.onOpenSource!(absPath, line);
                        setLedgerMarked(true);
                        setActiveMetric(null);
                        queueMicrotask(() => setCursorLine(line));
                      })}
                      onClose={() => {
                        inspector.clear();
                        setLedgerMarked(false);
                      }}
                    />
                  )}
                </Show>
              }
            />

            <div
              class="min-h-0 flex-1 bg-[var(--plc-surface-inset,var(--plc-surface-subtle))] p-2"
              classList={{
                "overflow-auto": viewMode() === "preview",
                "overflow-hidden": viewMode() !== "preview",
              }}
              ref={contentScrollRef}
              onContextMenu={onCodeContextMenu}
            >
              <Show
                when={viewMode() === "preview"}
                fallback={
                  <CodePane
                    loading={loading}
                    error={() => {
                      const failure = error();
                      if (failure && props.gitRef && props.revisionSide) {
                        return `Source unavailable at ${props.revisionSide} ${props.gitRef.slice(0, 7)}. ${failure}`;
                      }
                      return failure ?? highlightError();
                    }}
                    highlightedHtml={highlightedHtml}
                    filePath={() => props.filePath}
                    baseName={baseName()}
                    fileNode={() => props.fileNode ?? null}
                    selectedScopeNode={selectedScopeNode}
                    onSelectScope={selectScope}
                    displayStartLine={displayStart}
                    displayEndLine={displayEnd}
                    totalLines={totalLines}
                    targetStartLine={targetStartLine}
                    targetEndLine={targetEndLine}
                    outlineOpen={outlineOpen}
                    setOutlineOpen={setOutlineOpen}
                    outlineSymbols={outlineSymbols}
                    overlay={overlay}
                    onStep={step}
                    onJumpToHit={goToHit}
                    onClearOverlay={() => {
                      setActiveMetric(null);
                      setLedgerMarked(false);
                    }}
                    onShowWholeFile={() => setShowSelection(false)}
                  />
                }
              >
                <MarkdownPane
                  rawCode={rawCode}
                  filePath={() => props.filePath}
                  lineFilterEnabled={lineFilterEnabled}
                  targetStartLine={targetStartLine}
                  targetEndLine={targetEndLine}
                />
              </Show>
            </div>
          </main>
          <InspectMenu inspector={inspector} />
      </DialogShell>
    </Show>
  );
}
