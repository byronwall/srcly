import { createEffect, createRoot, createSignal, on } from "solid-js";
import {
  cancelScan,
  emptySnapshot,
  fetchCheck,
  fetchScanFindings,
  fetchScanResult,
  startScan,
  watchScan,
  type ScanSnapshot,
} from "../services/scanJobs";
import { explainByOutage, phase, recoveries, registerWaiting } from "../services/connection";
import type { ClientStage } from "../utils/scanProgress";
import { defaultActivityWindow, type FindingsInfo } from "../utils/metricsStore";
import { nameScanRoot } from "../utils/explorerScope";

const FINDINGS_POLL_MS = 2000;
const CHECK_POLL_MS = 1000;

const ACTIVITY_WINDOW_KEY = "srcly.activityWindow";

function storedActivityWindow(): string | null {
  try {
    return localStorage.getItem(ACTIVITY_WINDOW_KEY);
  } catch {
    return null;
  }
}

// The analyzed repo lives here, outside any component, so switching to compare
// mode or stepping through history can never drop it. `AppContent` drives it
// and draws it; nothing here touches the DOM except waiting for a frame.

/** Resolves after the browser has painted a frame (or 100ms in a hidden tab). */
const nextFrame = () =>
  new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, 100);
    requestAnimationFrame(() =>
      setTimeout(() => {
        clearTimeout(timer);
        resolve();
      }, 0)
    );
  });

export interface StartOptions {
  force?: boolean;
  /** Shown in the progress panel before the server reports the real root. */
  displayPath?: string;
  /** Resolves once the view has painted the new tree (keeps the progress panel up until then). */
  waitForPaint?: () => Promise<void>;
  /** Called after a completed scan is on screen. */
  onComplete?: (snapshot: ScanSnapshot) => void;
}

export function createScanStore() {
  const [data, setData] = createSignal<any>(null);
  const [loading, setLoading] = createSignal(false);
  const [error, setError] = createSignal<string | null>(null);
  const [scan, setScan] = createSignal<ScanSnapshot | null>(null);
  const [cancelling, setCancelling] = createSignal(false);
  const [clientStage, setClientStage] = createSignal<ClientStage | null>(null);
  // Path of the last requested analysis ("" = server's current directory).
  const [scannedPath, setScannedPath] = createSignal<string | null>(null);
  // Git history window for commit_count / churn_lines. Changing it refetches
  // the finished result (the server re-lays activity over its cached tree);
  // it never rescans.
  const [activityWindow, setActivityWindowSignal] = createSignal<string | null>(storedActivityWindow());
  const [activityLoading, setActivityLoading] = createSignal(false);
  let completedScanId: string | null = null;
  const [scanId, setScanId] = createSignal<string | null>(null);
  // Identifies the newest request so late responses from a superseded scan are ignored.
  let activeRequest = 0;
  let stopWatching: (() => void) | null = null;
  let findingsTimer: ReturnType<typeof setTimeout> | null = null;

  let checkTimer: ReturnType<typeof setTimeout> | null = null;

  const stopPolls = () => {
    if (findingsTimer) clearTimeout(findingsTimer);
    findingsTimer = null;
    if (checkTimer) clearTimeout(checkTimer);
    checkTimer = null;
  };

  // Lint/type checks run beside the scan and can outlast it (tsc on a big
  // project). The first result says "running"; poll until they finish, then
  // refetch so the counts land without a rescan.
  const pollFindings = (request: number, id: string) => {
    // Only its own timer: this runs on each tick while the checks run, beside a pending `checkTimer`.
    if (findingsTimer) clearTimeout(findingsTimer);
    findingsTimer = null;
    if ((data()?.findings as FindingsInfo | undefined)?.status !== "running") return;
    findingsTimer = setTimeout(async () => {
      findingsTimer = null;
      if (request !== activeRequest || completedScanId !== id) return;
      // While the server is unreachable the connection monitor checks for it; ask again once it answers.
      if (phase() !== "online") return pollFindings(request, id);
      try {
        const info = await fetchScanFindings<FindingsInfo>(id);
        if (request !== activeRequest || completedScanId !== id) return;
        if (info.status === "running") return pollFindings(request, id);
        const result = await fetchScanResult<any>(id, currentActivityWindow());
        if (request === activeRequest && completedScanId === id) {
          setData(nameScanRoot(result));
          pollCheck(request, id);
        }
      } catch (err) {
        // The tree is still good without counts; try again shortly.
        console.warn("Couldn't read the checks' status", err);
        if (request === activeRequest) pollFindings(request, id);
      }
    }, FINDINGS_POLL_MS);
  };

  // The app runs the data-flow check after each scan. While the tree says it runs, poll it and fetch the
  // tree again when it ends, so the treemap fills in. Same request and scan-id guards as pollFindings.
  const pollCheck = (request: number, id: string) => {
    if (checkTimer) clearTimeout(checkTimer);
    checkTimer = null;
    if (data()?.dataflow_check?.status !== "running") return;
    checkTimer = setTimeout(async () => {
      checkTimer = null;
      if (request !== activeRequest || completedScanId !== id) return;
      if (phase() !== "online") return pollCheck(request, id);
      try {
        const check = await fetchCheck(id);
        if (request !== activeRequest || completedScanId !== id) return;
        if (check.status === "running") return pollCheck(request, id);
        const result = await fetchScanResult<any>(id, currentActivityWindow());
        if (request === activeRequest && completedScanId === id) {
          setData(nameScanRoot(result));
          pollCheck(request, id);
        }
      } catch (err) {
        console.warn("Couldn't read the data-flow check's status", err);
        if (request === activeRequest) pollCheck(request, id);
      }
    }, CHECK_POLL_MS);
  };

  /** Fetch the finished tree again: a data-flow check saved new values for the same scan (#877). */
  const reloadResult = async () => {
    const id = completedScanId;
    if (!id) return;
    const request = activeRequest;
    const result = await fetchScanResult<any>(id, currentActivityWindow());
    if (request === activeRequest && completedScanId === id) setData(nameScanRoot(result));
  };

  const currentActivityWindow = () => activityWindow() ?? defaultActivityWindow();

  /** Pick the activity window; refetches the current result with it. */
  const setActivityWindow = async (next: string) => {
    setActivityWindowSignal(next);
    try {
      localStorage.setItem(ACTIVITY_WINDOW_KEY, next);
    } catch {
      // Per-viewer convenience only.
    }
    const id = completedScanId;
    if (!id || !data()) return;
    const request = activeRequest;
    setActivityLoading(true);
    try {
      const result = await fetchScanResult<any>(id, next);
      if (request === activeRequest && completedScanId === id) {
        setData(nameScanRoot(result));
        pollFindings(request, id);
        pollCheck(request, id);
      }
    } catch (err) {
      if (request === activeRequest) setError(String(err instanceof Error ? err.message : err));
    } finally {
      if (request === activeRequest) setActivityLoading(false);
    }
  };

  const finish = async (request: number, snapshot: ScanSnapshot, options: StartOptions) => {
    if (request !== activeRequest) return;
    try {
      if (snapshot.phase === "complete") {
        // Keep the progress panel up through download, parse and the first
        // paint: on large repos those take seconds after the scan ends.
        setClientStage("loading");
        const result = await fetchScanResult<any>(snapshot.id, currentActivityWindow());
        if (request !== activeRequest) return;
        setClientStage("rendering");
        // Let the browser show "Drawing treemap" before the layout work
        // below holds the main thread.
        await nextFrame();
        if (request !== activeRequest) return;
        const painted = options.waitForPaint?.();
        completedScanId = snapshot.id;
        setScanId(snapshot.id);
        setData(nameScanRoot(result));
        pollFindings(request, snapshot.id);
        pollCheck(request, snapshot.id);
        await painted;
        if (request !== activeRequest) return;
        options.onComplete?.(snapshot);
      } else if (snapshot.phase === "failed") {
        setError(snapshot.error || "The scan failed.");
      }
      // "cancelled" needs no message: the user asked for it.
    } catch (err) {
      if (request !== activeRequest) return;
      console.error(err);
      const outage = await explainByOutage(err);
      if (request !== activeRequest) return;
      if (outage) waitForServer(request, scannedPath() ?? "", options);
      else setError(String(err));
    } finally {
      if (request === activeRequest) {
        setLoading(false);
        setScan(null);
        setCancelling(false);
        setClientStage(null);
      }
    }
  };

  /** Analyze `path` ("" = the server's directory), superseding any running scan. */
  const start = async (path: string, options: StartOptions = {}) => {
    const request = ++activeRequest;
    stopPolls();
    stopWatching?.();
    stopWatching = null;
    const previous = scan();
    if (previous) void cancelScan(previous.id);

    // Clear existing analysis data immediately so we don't show stale visuals
    completedScanId = null;
    setScanId(null);
    setData(null);
    setLoading(true);
    setCancelling(false);
    setClientStage(null);
    setError(null);

    const trimmed = path?.trim() || null;
    setScannedPath(trimmed ?? "");
    setScan(emptySnapshot("", trimmed ?? options.displayPath ?? ""));
    try {
      const started = await startScan(trimmed, { force: options.force });
      if (request !== activeRequest) {
        void cancelScan(started.id);
        return;
      }
      setScan(started);
      stopWatching = watchScan(started.id, {
        onUpdate: (snapshot) => {
          if (request === activeRequest) setScan(snapshot);
        },
        onDone: (snapshot) => void finish(request, snapshot, options),
      });
    } catch (err) {
      if (request !== activeRequest) return;
      console.error(err);
      const outage = await explainByOutage(err);
      if (request !== activeRequest) return;
      if (outage) waitForServer(request, trimmed ?? "", options);
      else setError(String(err instanceof Error ? err.message : err));
      setLoading(false);
      setScan(null);
    }
  };

  // A scan that could not start or finish because the server was away starts again when it answers.
  let retryScan: (() => void) | null = null;
  let unlistWaiting: (() => void) | null = null;
  const waitForServer = (request: number, path: string, options: StartOptions) => {
    const name = `the scan of ${(options.displayPath || path || "this folder").split("/").pop()}`;
    setError(`Couldn't run ${name}: the Srcly server isn't answering. It starts again by itself when the server is back.`);
    unlistWaiting?.();
    unlistWaiting = registerWaiting(name);
    retryScan = () => {
      if (request === activeRequest) void start(path, options);
    };
  };
  createRoot(() =>
    createEffect(
      on(
        recoveries,
        () => {
          const retry = retryScan;
          retryScan = null;
          unlistWaiting?.();
          unlistWaiting = null;
          retry?.();
        },
        { defer: true },
      ),
    ),
  );

  const cancel = () => {
    const current = scan();
    if (!current?.id) return;
    setCancelling(true);
    void cancelScan(current.id);
  };

  /** Stop watching and forget everything (tests, HMR). */
  const dispose = () => {
    activeRequest++;
    stopPolls();
    stopWatching?.();
    stopWatching = null;
    setData(null);
    setLoading(false);
    setScan(null);
    setScannedPath(null);
  };

  return {
    data,
    loading,
    error,
    setError,
    scan,
    cancelling,
    clientStage,
    scannedPath,
    activityWindow: currentActivityWindow,
    scanId,
    reloadResult,
    activityLoading,
    setActivityWindow,
    start,
    cancel,
    dispose,
  };
}

/** The app's one scan. */
export const scanStore = createScanStore();

if (import.meta.hot) import.meta.hot.dispose(() => scanStore.dispose());
