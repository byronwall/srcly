// Rule B review cases (Codex round 3 on #517): a stale path that leaves before
// it clears the busy flag keeps it on, even when a later stale branch clears it.
// - `load` returns at an earlier await checkpoint: `loading` stays on. STUCK.
// - `save` returns on `disposed` before its stale branch clears: STUCK.
// - `sync` clears on its only stale exit: not stuck.
export class Loader {
  private request = 0;
  private disposed = false;
  loading = false;
  saving = false;
  syncing = false;

  async load(first: () => Promise<void>, second: () => Promise<void>) {
    const request = this.request;
    this.loading = true;
    await first();
    if (request !== this.request) return;
    await second();
    if (request !== this.request) {
      this.loading = false;
      return;
    }
    this.loading = false;
  }

  async save(send: () => Promise<void>) {
    const request = this.request;
    this.saving = true;
    await send();
    if (this.disposed) return;
    if (request !== this.request) {
      this.saving = false;
      return;
    }
    this.saving = false;
  }

  async sync(send: () => Promise<void>) {
    const request = this.request;
    this.syncing = true;
    try {
      await send();
    } catch {
      this.syncing = false;
      return;
    }
    if (request !== this.request) {
      this.syncing = false;
      return;
    }
    this.syncing = false;
  }

  cancel() {
    this.request++;
  }

  close() {
    this.disposed = true;
  }
}
