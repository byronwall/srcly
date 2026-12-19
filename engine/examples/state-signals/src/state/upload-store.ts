// Review cases for the checker binding (TASK-0102 layer 2, Codex round 1):
// - Class fields are one slot each, shared by a base class, a subclass and reads through an instance.
// - A busy flag that the superseded path always clears is not stuck; one it clears only sometimes is.
// - Fields of a fresh instance that never leaves its function are no shared state.
class Transfer {
  protected sending = false;
  protected sent = 0;
  protected failed: string | null = null;

  begin() {
    this.sending = true;
    this.sent = 0;
    this.failed = null;
  }
}

export class Upload extends Transfer {
  private request = 0;
  busy = false;

  finish(error: string | null) {
    this.sending = false;
    this.failed = error;
    this.sent += 1;
  }

  async retry(send: () => Promise<void>) {
    const request = this.request;
    this.busy = true;
    try {
      await send();
    } catch {
      this.busy = false;
      return;
    }
    if (request !== this.request) {
      this.busy = false;
      return;
    }
    this.busy = false;
  }

  holding = false;

  async hold(send: () => Promise<void>, release: boolean) {
    const request = this.request;
    this.holding = true;
    await send();
    if (request !== this.request) {
      if (release) this.holding = false;
      return;
    }
    this.holding = false;
  }

  cancel() {
    this.request++;
  }

  get state() {
    return { sending: this.sending, failed: this.failed };
  }
}

export const upload = new Upload();

class Draft {
  title = "";
  body = "";
  tags: string[] = [];
}

export function draftFrom(title: string) {
  const d = new Draft();
  d.title = title;
  d.body = "";
  d.tags = [];
  return JSON.stringify(d);
}

export function emptyDraft() {
  const d = new Draft();
  d.title = "";
  d.body = "";
  d.tags = [];
  return JSON.stringify(d);
}
