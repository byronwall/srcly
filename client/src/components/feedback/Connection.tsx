// What the page says about the server it depends on: a header chip and card for an outage or a slow request
// (ConnectionStatus), a named wait in place of a view (PendingView), and an error boundary that retries a part
// of the page when the server comes back (Recoverable). State lives in services/connection.ts.
import { Check, Copy, Hourglass, RotateCw, Unplug, Wifi, X } from "lucide-solid";
import { ErrorBoundary, For, Show, createEffect, createMemo, createSignal, on, onCleanup, onMount, type JSX } from "solid-js";
import {
  SLOW_MS,
  buildChanged,
  checkNow,
  clockTime,
  formatAgo,
  inflight,
  info,
  isNetworkError,
  explainByOutage,
  lastOkAt,
  liveness,
  nextCheckAt,
  now,
  phase,
  reconnectedAt,
  recoveries,
  registerWaiting,
  retried,
  waiting,
} from "../../services/connection";
import { location as navLocation } from "../../navigation/store";
import { failedChunk } from "../../utils/retryableLazy";

const sq = (s: string) => (/^[\w./@:=-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`);

/** The server's own address as it reported it (behind a dev proxy that differs from the page's), else the page's. */
function serverAddress(): string {
  return info()?.listen ?? location.host;
}

const ago = (t: number) => (now() - t < 1500 ? "just now" : `${formatAgo(now() - t)} ago`);

function restart(): { command: string; basis: string } {
  const known = info()?.restart;
  if (known) return known;
  const repo = navLocation().repo;
  const port = location.port || (location.protocol === "https:" ? "443" : "80");
  return {
    command: `srcly${repo ? ` ${sq(repo)}` : ""} --port ${port}`,
    basis: "Worked out from this tab's address (repo and port): the tab never learned how the server was started.",
  };
}

function CopyCommand(props: { command: string }) {
  const [copied, setCopied] = createSignal(false);
  let t: number | undefined;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(props.command);
      setCopied(true);
      window.clearTimeout(t);
      t = window.setTimeout(() => setCopied(false), 1400);
    } catch {
      /* clipboard refused: the command is selectable */
    }
  };
  onCleanup(() => window.clearTimeout(t));
  return (
    <div class="cx-cmd" data-restart-command>
      <code class="cx-cmd-text">{props.command}</code>
      <button type="button" class="cx-icon-btn" aria-label="Copy restart command" title="Copy" onClick={copy} data-copy-restart>
        <Show when={copied()} fallback={<Copy size={13} aria-hidden="true" />}>
          <Check size={13} aria-hidden="true" class="cx-copied" />
        </Show>
      </button>
    </div>
  );
}

function slowRequests() {
  return inflight().filter((r) => now() - r.start >= SLOW_MS);
}

function LivenessLine() {
  return (
    <Show when={liveness()} fallback={<p class="cx-muted">Asking the server whether it is still answering…</p>}>
      {(l) => (
        <p class="cx-muted" data-liveness={l().state}>
          <Show
            when={l().state === "answering"}
            fallback={
              l().state === "no-answer"
                ? `The server hasn't answered a status check in 4 s (asked ${ago(l().at)}). It may be busy or stuck.`
                : `Nothing answered a status check (asked ${ago(l().at)}).`
            }
          >
            The server answered a status check {ago(l().at)} ({l().ms} ms): it is up and still working on this.
          </Show>
        </p>
      )}
    </Show>
  );
}

const CHIP_TITLE = { lost: "Server unreachable", back: "Reconnected", slow: "Waiting on server" };

/** Header status: nothing while all is well, a chip for an outage, a reconnect, or a request that is taking long. */
export function ConnectionStatus() {
  const [open, setOpen] = createSignal(false);
  const kind = createMemo<"lost" | "back" | "slow" | null>(() => {
    if (phase() === "lost") return "lost";
    if (reconnectedAt()) return "back";
    if (slowRequests().length) return "slow";
    return null;
  });
  // An outage opens the card once, so it is seen; a slow request only shows the chip.
  createEffect(on(phase, (p, prev) => p === "lost" && prev !== "lost" && setOpen(true)));
  createEffect(on(kind, (k) => k === null && setOpen(false), { defer: true }));

  let root!: HTMLDivElement;
  const onDoc = (e: PointerEvent) => open() && !root.contains(e.target as Node) && setOpen(false);
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || !open()) return;
    e.stopPropagation(); // The view underneath keeps its selection.
    setOpen(false);
  };
  onMount(() => {
    document.addEventListener("pointerdown", onDoc);
    document.addEventListener("keydown", onKey);
  });
  onCleanup(() => {
    document.removeEventListener("pointerdown", onDoc);
    document.removeEventListener("keydown", onKey);
  });

  const longest = () => Math.max(0, ...slowRequests().map((r) => now() - r.start));

  return (
    <div ref={root} class="cx-slot" data-connection={kind() ?? "ok"}>
      <div class="cx-anchor">
        <Show when={kind()}>
          {(k) => (
            <button type="button" class={`cx-chip cx-chip-${k()}`} aria-expanded={open()} title={CHIP_TITLE[k()]} onClick={() => setOpen(!open())} data-connection-chip>
              <Show when={k() === "lost"}>
                <Unplug size={13} aria-hidden="true" />
                <span class="cx-chip-label">Server unreachable</span>
                <span class="cx-num cx-chip-time">{formatAgo(now() - lastOkAt())}</span>
              </Show>
              <Show when={k() === "back"}>
                <Wifi size={13} aria-hidden="true" />
                <span class="cx-chip-label">Reconnected</span>
              </Show>
              <Show when={k() === "slow"}>
                <Hourglass size={13} aria-hidden="true" />
                <span class="cx-chip-label">Waiting on server</span>
                <span class="cx-num cx-chip-time">{formatAgo(longest())}</span>
              </Show>
            </button>
          )}
        </Show>
        <Show when={open() && kind()}>
          <div class="cx-card plc-floating" role="dialog" aria-label="Server connection" data-connection-card>
            <button type="button" class="cx-icon-btn cx-close" aria-label="Close" onClick={() => setOpen(false)}>
              <X size={14} aria-hidden="true" />
            </button>
            <Show when={kind() === "lost"}>
              <h2 class="cx-title cx-title-lost">The Srcly server stopped answering</h2>
              <p>
                <Show
                  when={liveness()?.state === "no-answer"}
                  fallback={<>Nothing answers at <b>{serverAddress()}</b> since {clockTime(lastOkAt())}.</>}
                >
                  <b>{serverAddress()}</b> takes connections but hasn't answered since {clockTime(lastOkAt())}. It may be stuck.
                </Show>{" "}
                The page keeps what it showed then.
              </p>
              <h3 class="cx-label">Start it again</h3>
              <CopyCommand command={restart().command} />
              <p class="cx-muted cx-basis">{restart().basis}</p>
              <Show when={waiting().length}>
                <p class="cx-muted" data-waiting>Opens when it's back: {waiting().join(", ")}.</p>
              </Show>
              <div class="cx-row">
                <span class="cx-muted cx-num" data-next-check>
                  {nextCheckAt() ? `Checks again in ${formatAgo(Math.max(0, nextCheckAt()! - now()))}` : "Checking…"}
                </span>
                <button type="button" class="cx-btn" onClick={() => checkNow()} data-check-now>
                  <RotateCw size={12} aria-hidden="true" /> Check now
                </button>
              </div>
            </Show>
            <Show when={kind() === "back"}>
              <h2 class="cx-title cx-title-back">Reconnected at {clockTime(reconnectedAt()!)}</h2>
              <p class="cx-muted">
                <Show when={retried().length} fallback="Nothing was waiting on it.">
                  Loading again: {retried().join(", ")}.
                </Show>
              </p>
            </Show>
            <Show when={kind() === "slow"}>
              <h2 class="cx-title">Waiting on the server</h2>
              <ul class="cx-list">
                <For each={slowRequests()}>
                  {(r) => (
                    <li>
                      <span>{r.label}</span>
                      <span class="cx-num cx-muted">{formatAgo(now() - r.start)}</span>
                    </li>
                  )}
                </For>
              </ul>
              <LivenessLine />
            </Show>
          </div>
        </Show>
      </div>
    </div>
  );
}

/**
 * In place of a view that is loading: what it waits for and for how long, and whether the server is still there.
 * `resumes` says the view's request survives switching away (its fetch is shared), so the hint may promise that.
 */
export function PendingView(props: { what: string; match: RegExp; resumes?: boolean }) {
  const mounted = Date.now();
  const mine = () => inflight().filter((r) => props.match.test(r.path));
  const since = () => Math.min(mounted, ...mine().map((r) => r.start));
  const elapsed = () => now() - since();
  return (
    <div class="cx-pending" data-pending-view={props.what}>
      <p class="cx-pending-head">
        <span>Loading {props.what}</span>
        <Show when={elapsed() >= 1000}>
          <span class="cx-num cx-muted">{formatAgo(elapsed())}</span>
        </Show>
      </p>
      <Show
        when={mine().length}
        fallback={<p class="cx-muted">{phase() === "lost" ? "The Srcly server stopped answering; this loads when it's back." : `Loading the ${props.what} view…`}</p>}
      >
        <ul class="cx-list">
          <For each={mine()}>
            {(r) => (
              <li data-pending-request={r.path}>
                <span>{r.label}</span>
                <span class="cx-num cx-muted">{formatAgo(now() - r.start)}</span>
              </li>
            )}
          </For>
        </ul>
        <Show when={elapsed() >= SLOW_MS && phase() === "online"}>
          <LivenessLine />
        </Show>
        <Show when={elapsed() >= 10000}>
          <p class="cx-muted">
            Other views work meanwhile.{props.resumes ? ` The request keeps running, and ${props.what} picks it up when you come back.` : ""}
          </p>
        </Show>
      </Show>
    </div>
  );
}

const lastAutoRetry = new Map<string, number>();

function RecoverNotice(props: { name: string; err: unknown; reset: () => void; overlay?: { onCancel: () => void } }) {
  // Decided once, by the server's own answer: null while a status check is out, then true (it is away) or false
  // (it answered, so the error is real). A later phase change must not turn a real error into an outage or back.
  const [network, setNetwork] = createSignal<boolean | null>(null);
  let unlist: (() => void) | undefined;
  let gone = false;
  void explainByOutage(props.err).then((outage) => {
    if (gone) return;
    setNetwork(outage);
    if (outage) unlist = registerWaiting(props.name);
  });
  onCleanup(() => {
    gone = true;
    unlist?.();
  });
  // An old chunk that no longer exists on a rebuilt server: retrying cannot help, a reload does.
  const stale = () => isNetworkError(props.err) && buildChanged();
  // The server answers, yet this tab still can't load the code for it: some browsers keep a failed download until
  // the page reloads. A reload fixes it, and the address keeps the place.
  const stuck = () => network() === false && !!failedChunk(props.err);
  const needsReload = () => stale() || stuck();
  // Retry when the server answers again. Never in a loop: something that fails while the server is up waits for a click.
  createEffect(
    on(
      recoveries,
      () => {
        if (!network() || Date.now() - (lastAutoRetry.get(props.name) ?? 0) < 10000) return;
        lastAutoRetry.set(props.name, Date.now());
        props.reset();
      },
      { defer: true },
    ),
  );
  const message = (): JSX.Element => {
    if (network() && phase() !== "online")
      return <>Couldn't load {props.name}: the Srcly server isn't answering. It loads by itself when the server is back.</>;
    if (stale())
      return <>Srcly was updated since this tab opened, so this tab's copy of {props.name} is gone. Reload to get the new one; the address keeps your place.</>;
    if (stuck())
      return <>Couldn't load {props.name}: the server is answering, but this tab can't load the code for it again. Reload to get it; the address keeps your place.</>;
    if (network() === null) return <>Couldn't load {props.name}. Checking whether the Srcly server is answering…</>;
    return <>Couldn't load {props.name}: {props.err instanceof Error ? props.err.message : String(props.err)}</>;
  };
  const actions = () => (
    <div class="cx-row">
      <Show when={network() !== null && phase() === "online"}>
        <Show
          when={needsReload()}
          fallback={
            <button type="button" class="cx-btn" onClick={() => props.reset()} data-retry>
              <RotateCw size={12} aria-hidden="true" /> Try again
            </button>
          }
        >
          <button type="button" class="cx-btn" onClick={() => window.location.reload()} data-reload>
            <RotateCw size={12} aria-hidden="true" /> Reload
          </button>
        </Show>
      </Show>
      <Show when={props.overlay}>
        {(o) => (
          <button type="button" class="cx-btn" onClick={() => o().onCancel()}>
            Cancel
          </button>
        )}
      </Show>
    </div>
  );
  return (
    <Show
      when={props.overlay}
      fallback={
        <div class="cx-pending" data-recover={props.name}>
          <p>{message()}</p>
          {actions()}
        </div>
      }
    >
      <div class="cx-toast plc-floating" role="status" data-recover={props.name}>
        <p>{message()}</p>
        {actions()}
      </div>
    </Show>
  );
}

/** An error boundary for one part of the page that loads from the server. */
export function Recoverable(props: { name: string; children: JSX.Element; overlay?: { onCancel: () => void } }) {
  return (
    <ErrorBoundary fallback={(err, reset) => <RecoverNotice name={props.name} err={err} reset={reset} overlay={props.overlay} />}>
      {props.children}
    </ErrorBoundary>
  );
}

/** A floating "opening…" note for an overlay (the code viewer) whose code or data is on its way. Waits 400 ms. */
export function OpeningNote(props: { what: string }) {
  const [show, setShow] = createSignal(false);
  const t = window.setTimeout(() => setShow(true), 400);
  onCleanup(() => window.clearTimeout(t));
  return (
    <Show when={show()}>
      <div class="cx-toast plc-floating" role="status" data-opening>
        <p>Opening {props.what}…</p>
      </div>
    </Show>
  );
}
