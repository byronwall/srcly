// draftably src/state/session/file-session.ts at 70407997, trimmed (TASK-0102):
// Rule C, `status` set to 6 values by 7 functions. The values mix three concerns
// (save progress, a held conflict, the event stream), so one concern's write
// erases another's: D1 `acceptDisk` sets "saved" over a conflict, D3 `save` sets
// "saved" while the stream is offline. Bodies keep each write of `status` and
// `proposal` in its original place; the rest is cut.
import { batch, createSignal } from "solid-js";

type Info = { file: string; name: string; source: string; revision: string };
type Scene = { diagnostics: string[] };

export function createFileSession(compile: (source: string) => Promise<Scene>) {
  const state = (() => {
    const [info, setInfo] = createSignal<Info | null>(null);
    const [status, setStatus] = createSignal<"saved" | "saving" | "invalid" | "conflict" | "failed" | "offline">("saved");
    const [sourceError, setSourceError] = createSignal<{ message: string } | null>(null);
    /** An edit that could not be saved because the file changed first. */
    const [proposal, setProposal] = createSignal<string | null>(null);
    return { info, setInfo, status, setStatus, sourceError, setSourceError, proposal, setProposal };
  })();

  let localSource = "";
  let diskRevision = "";
  let showing = 0;
  let saving = false;
  let opening = 0;
  let fileEvents: EventSource | null = null;

  async function showSource(source: string): Promise<Scene | null> {
    const ticket = ++showing;
    try {
      return await compile(source);
    } catch (error) {
      if (ticket !== showing) return null;
      batch(() => {
        state.setSourceError({ message: String(error) });
        state.setStatus("invalid");
      });
      return null;
    }
  }

  /** Show a newer file from disk. */
  async function acceptDisk(source: string, revision: string) {
    localSource = source;
    diskRevision = revision;
    const scene = await showSource(source);
    if (!scene) return;
    state.setStatus("saved");
  }

  async function save() {
    if (saving) return;
    saving = true;
    state.setStatus("saving");
    try {
      const res = await fetch("./api/source", { method: "PUT", body: JSON.stringify({ source: localSource, base: diskRevision }) });
      const body = await res.json();
      if (res.status === 409) {
        enterConflict(body.source, body.revision);
        return;
      }
      if (!res.ok) {
        state.setStatus("failed");
        return;
      }
      diskRevision = body.revision;
      state.setStatus("saved");
    } catch {
      state.setStatus("failed");
    } finally {
      saving = false;
      if (state.status() === "saving") state.setStatus(state.sourceError() ? "invalid" : "saved");
    }
  }

  /** Keep the unsaved edit aside and show the newer file. */
  function enterConflict(source: string, revision: string) {
    const unsaved = localSource;
    localSource = source;
    diskRevision = revision;
    batch(() => {
      state.setProposal(unsaved);
      void showSource(source);
      state.setStatus("conflict");
    });
  }

  /** Discard the edit that could not be saved and keep the file as it is on disk. */
  function keepDiskVersion() {
    batch(() => {
      state.setProposal(null);
      state.setStatus(state.sourceError() ? "invalid" : "saved");
    });
  }

  async function typeSource(next: string) {
    if (state.proposal()) return;
    const scene = await showSource(next);
    if (!scene) return;
    localSource = next;
    if (state.status() === "invalid") state.setStatus("saved");
    void save();
  }

  /** D2: the guard reads `status` only, so a conflict that D1 hid lets another file open. */
  async function openFileSession(file: string): Promise<boolean | null> {
    const ticket = ++opening;
    const info: Info = { ...(await (await fetch(`./api/session?file=${file}`)).json()), file };
    if (ticket === opening && (state.status() === "failed" || state.status() === "conflict")) return null;
    if (ticket !== opening) return null;
    state.setInfo(info);
    await acceptDisk(info.source, info.revision);
    listen();
    return true;
  }

  function listen() {
    fileEvents?.close();
    const events = new EventSource("./api/events");
    fileEvents = events;
    events.addEventListener("error", () => {
      if (fileEvents === events) state.setStatus("offline");
    });
    events.addEventListener("open", async () => {
      try {
        const info: Info = await (await fetch("./api/session")).json();
        if (fileEvents !== events) return;
        if (info.revision !== diskRevision) void acceptDisk(info.source, info.revision);
        else if (state.status() === "offline") state.setStatus(state.sourceError() ? "invalid" : "saved");
      } catch {
        if (fileEvents === events) state.setStatus("offline");
      }
    });
  }

  return { state, save, typeSource, keepDiskVersion, openFileSession };
}
