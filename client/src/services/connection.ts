// Is the Srcly server there, and what is this tab waiting on?
//
// Every same-origin `/api` fetch passes through `installConnectionWatch()`, which only observes it: the request,
// its response and its error reach the caller unchanged. A network error (or a 5xx, which is what a dev proxy
// answers when the API is gone) is a *suspicion*, never a verdict: the monitor asks `/api-status` itself.
//
//   online ──failure──▶ checking ──status answers──▶ online          (a transient blip: nothing is shown)
//                          │
//                          └─ still failing after LOST_AFTER_MS ──▶ lost ──status answers──▶ online (+ reconnected)
//
// While lost it checks with backoff (1s doubling to 15s), at once when the tab regains focus, and on demand.
// A request that is merely slow is a different thing: it stays "online", and `liveness` says whether the
// server still answers a status check while that request waits. The two never mix.

import { createSignal } from "solid-js";

export type Phase = "online" | "checking" | "lost";
export type Liveness = { at: number; ms: number | null; state: "answering" | "no-answer" | "refused" };
export interface Inflight {
  id: number;
  path: string;
  label: string;
  start: number;
}
export interface ServerInfo {
  version: string;
  pid: number;
  started_at: number;
  listen?: string | null;
  client_build: string | null;
  restart: { kind: string; command: string; basis: string };
}

const LOST_AFTER_MS = 3000;
const PROBE_TIMEOUT_MS = 4000;
const BACKOFF_MAX_MS = 15000;
/** A request pending this long counts as slow: the status chip and pending views start saying so. */
export const SLOW_MS = 3000;
/** While a request is slow, re-ask the server's status this often. */
const LIVENESS_EVERY_MS = 5000;

const [phase, setPhase] = createSignal<Phase>("online");
const [lastOkAt, setLastOkAt] = createSignal(Date.now());
const [nextCheckAt, setNextCheckAt] = createSignal<number | null>(null);
const [liveness, setLiveness] = createSignal<Liveness | null>(null);
const [inflight, setInflight] = createSignal<Inflight[]>([]);
const [now, setNow] = createSignal(Date.now());
/** Bumps each time the server answers again after a failure: retry what failed. */
const [recoveries, setRecoveries] = createSignal(0);
const [reconnectedAt, setReconnectedAt] = createSignal<number | null>(null);
const [waiting, setWaiting] = createSignal<string[]>([]);
const [retried, setRetried] = createSignal<string[]>([]);

const INFO_KEY = `srcly.serverInfo@${typeof location === "undefined" ? "" : location.origin}`;
const [info, setInfo] = createSignal<ServerInfo | null>(readCachedInfo());

export { phase, lastOkAt, nextCheckAt, liveness, inflight, now, recoveries, reconnectedAt, waiting, retried, info };

let nativeFetch: typeof fetch = (...a) => fetch(...a);
let failures = 0;
let firstFailAt = 0;
let checkTimer: number | undefined;
let probing: Promise<void> | null = null;
let seq = 0;

function readCachedInfo(): ServerInfo | null {
  try {
    const raw = localStorage.getItem(INFO_KEY);
    return raw ? (JSON.parse(raw) as ServerInfo) : null;
  } catch {
    return null;
  }
}

function apiPath(input: RequestInfo | URL): string | null {
  try {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, location.href);
    return url.origin === location.origin && url.pathname.startsWith("/api") ? url.pathname : null;
  } catch {
    return null;
  }
}

/** What a pending request is for, in the words the views use. Falls back to its path. */
export function describeRequest(path: string): string {
  const rules: [RegExp, string][] = [
    [/^\/api\/journeys\/files/, "Journeys index for the code viewer"],
    [/^\/api\/journeys\/map/, "journey map"],
    [/^\/api\/journeys\/version/, "journey map version check"],
    [/^\/api\/journeys$/, "list of journey maps"],
    [/^\/api\/capabilities$/, "capability map"],
    [/^\/api\/capabilities\//, "capability details"],
    [/^\/api\/analysis\/dependency-graph/, "dependency graph"],
    [/^\/api\/analysis\/context/, "analysis context"],
    [/^\/api\/scans\/[^/]+\/result/, "scan result"],
    [/^\/api\/scans\/[^/]+\/findings/, "scan findings"],
    [/^\/api\/files/, "file contents"],
    [/^\/api\/dataflow/, "data-flow analysis"],
    [/^\/api\/compare/, "comparison"],
    [/^\/api\/changelens/, "change history"],
  ];
  return rules.find(([re]) => re.test(path))?.[1] ?? path;
}

/** The caller gave up (an abort, or `AbortSignal.timeout`): says nothing about the server. */
const isAbort = (e: unknown) => e instanceof DOMException && (e.name === "AbortError" || e.name === "TimeoutError");
const signalOf = (input: RequestInfo | URL, init?: RequestInit) => init?.signal ?? (input instanceof Request ? input.signal : null);

/** Wrap `fetch` once, at startup. Idempotent. */
export function installConnectionWatch() {
  if ((window.fetch as { __srclyWatch?: true }).__srclyWatch) return;
  nativeFetch = window.fetch.bind(window);
  const watched = async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = apiPath(input);
    if (!path) return nativeFetch(input, init);
    const entry: Inflight = { id: ++seq, path, label: describeRequest(path), start: Date.now() };
    setInflight((list) => [...list, entry]);
    try {
      const res = await nativeFetch(input, init);
      if (res.status >= 500) suspect("status");
      else noteAnswer();
      return res;
    } catch (e) {
      if (!isAbort(e) && !signalOf(input, init)?.aborted) suspect("network");
      throw e;
    } finally {
      setInflight((list) => list.filter((r) => r !== entry));
    }
  };
  (watched as { __srclyWatch?: true }).__srclyWatch = true;
  window.fetch = watched as typeof fetch;

  // A lazy view's chunk is fetched by the module loader, not `fetch`: Vite reports a failed preload here.
  window.addEventListener("vite:preloadError", () => suspect("network"));
  const wake = () => {
    if (phase() === "lost" && !document.hidden) checkNow();
  };
  window.addEventListener("focus", wake);
  document.addEventListener("visibilitychange", wake);
  window.setInterval(tick, 1000);
  void refreshInfo();
}

/** A real answer from the server: whatever was suspected is over. */
function noteAnswer() {
  setLastOkAt(Date.now());
  if (phase() !== "online") recover();
}

// What started the current check. A 5xx that the status check then contradicts was a real error from a live
// server: nothing to retry. A network error that clears was a blip: what failed in it is worth one retry.
let suspicion: "network" | "status" = "network";
// A status check failed in this episode: the server really was away, however briefly.
let downSeen = false;

/** Something failed in a way the server being gone would explain. Ask the server before saying anything. */
export function suspect(kind: "network" | "status" = "network") {
  if (phase() !== "online") {
    if (kind === "network") suspicion = "network";
    return;
  }
  suspicion = kind;
  downSeen = false;
  failures = 0;
  firstFailAt = Date.now();
  setPhase("checking");
  schedule(250);
}

export function checkNow() {
  schedule(0);
}

function schedule(ms: number) {
  window.clearTimeout(checkTimer);
  setNextCheckAt(Date.now() + ms);
  checkTimer = window.setTimeout(() => void probe(), ms);
}

async function probe(): Promise<void> {
  if (probing) return probing;
  probing = (async () => {
    setNextCheckAt(null);
    const t0 = performance.now();
    const ctl = new AbortController();
    let timedOut = false;
    const timer = window.setTimeout(() => {
      timedOut = true;
      ctl.abort();
    }, PROBE_TIMEOUT_MS);
    let ok = false;
    try {
      ok = (await nativeFetch("/api-status", { cache: "no-store", signal: ctl.signal })).ok;
    } catch {
      ok = false;
    } finally {
      window.clearTimeout(timer);
    }
    const at = Date.now();
    setLiveness({ at, ms: ok ? Math.round(performance.now() - t0) : null, state: ok ? "answering" : timedOut ? "no-answer" : "refused" });
    if (ok) {
      setLastOkAt(at);
      if (phase() !== "online") recover();
      return;
    }
    if (phase() === "online") {
      // A liveness check for a slow request found nothing: that is a failure like any other.
      suspicion = "network";
      downSeen = false;
      failures = 0;
      firstFailAt = at;
      setPhase("checking");
    }
    failures++;
    downSeen = true;
    if (phase() === "checking" && at - firstFailAt >= LOST_AFTER_MS) setPhase("lost");
    const wait = phase() === "lost" ? Math.min(1000 * 2 ** Math.max(0, failures - 2), BACKOFF_MAX_MS) : 1000;
    schedule(wait);
  })().finally(() => {
    probing = null;
  });
  return probing;
}

function recover() {
  const wasLost = phase() === "lost";
  window.clearTimeout(checkTimer);
  setNextCheckAt(null);
  setPhase("online");
  if (wasLost) setReconnectedAt(Date.now());
  if (wasLost || downSeen || suspicion === "network") {
    setRetried(waiting());
    setRecoveries((n) => n + 1);
  }
  void refreshInfo();
}

function tick() {
  const t = Date.now();
  if (phase() !== "online" || inflight().length || reconnectedAt()) setNow(t);
  if (reconnectedAt() && t - reconnectedAt()! > 6000) {
    setReconnectedAt(null);
    setRetried([]);
  }
  // Slow requests: keep a fresh answer to "is the server itself still answering?".
  const slow = inflight().some((r) => t - r.start >= SLOW_MS);
  const last = liveness()?.at ?? 0;
  if (slow && phase() === "online" && !probing && t - last >= LIVENESS_EVERY_MS) void probe();
}

async function refreshInfo() {
  try {
    const res = await nativeFetch("/api/server-info", { cache: "no-store" });
    if (!res.ok) return;
    const body = (await res.json()) as ServerInfo;
    setInfo(body);
    localStorage.setItem(INFO_KEY, JSON.stringify(body));
  } catch {
    /* an older server has no such route; the card says it does not know the command */
  }
}

/** A part of the page (a view, the code viewer) failed while the server was away: name it until it retries. */
export function registerWaiting(name: string): () => void {
  setWaiting((w) => (w.includes(name) ? w : [...w, name]));
  return () => setWaiting((w) => w.filter((n) => n !== name));
}

/**
 * Did this error happen because the server is away? Asks the server before answering: a status check that
 * answers means the error is real and is shown as it is; one that fails means it waits for the server.
 * Callers that wait (`registerWaiting`) are retried when the server answers again, however short the outage.
 */
export async function explainByOutage(e: unknown): Promise<boolean> {
  if (isAbort(e)) return false;
  if (phase() === "lost") return true;
  if (phase() === "online") {
    if (!isNetworkError(e)) return false;
    suspect("network"); // a failed module import or other request the fetch wrapper never saw
  }
  window.clearTimeout(checkTimer);
  await probe();
  return phase() !== "online";
}

/** Errors that mean "the request never got an answer", as opposed to an answer that was an error. */
export function isNetworkError(e: unknown): boolean {
  const msg = e instanceof Error ? e.message : String(e);
  return (
    e instanceof TypeError ||
    /Failed to fetch|NetworkError|Load failed|dynamically imported module|Importing a module script failed|error loading dynamically/i.test(msg)
  );
}

/**
 * An error that the server being away explains: no answer at all, or any error while the server is in doubt
 * (behind the dev proxy a stopped API answers 500, which puts the monitor in doubt before the caller sees it).
 */
export function isOutageError(e: unknown): boolean {
  return isNetworkError(e) || phase() !== "online";
}

/** The client build this tab runs (`assets/index-<hash>.js`); null in the dev server. */
export function tabBuild(): string | null {
  const src = document.querySelector<HTMLScriptElement>('script[type="module"][src*="/assets/index-"]')?.src;
  return src ? new URL(src).pathname.replace(/^\//, "") : null;
}

/** The server now serves a different client build than this tab loaded: old lazy chunks may be gone. */
export function buildChanged(): boolean {
  const mine = tabBuild();
  const theirs = info()?.client_build;
  return !!mine && !!theirs && mine !== theirs;
}

export function formatAgo(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

export const clockTime = (t: number) => new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
