// Each cancel call targets the worker's instance unless noted.
class Request {
  token = 0;
  busy = false;

  async work() {
    const id = this.token;
    this.busy = true;
    await Promise.resolve();
    if (id !== this.token) return;
    this.busy = false;
  }
}

const panel = new Request();
const preview = new Request();
export const start = () => panel.work();

export function external() {
  panel.token++;
  panel.busy = false;
}

function cancel(request: Request, clear: boolean) {
  request.token++;
  if (clear) request.busy = false;
}

export function viaParameter() {
  cancel(panel, false);
  cancel(preview, true);
}

function finish(request: Request) {
  request.busy = false;
}

export function viaHelper() {
  panel.token++;
  finish(panel);
}

export function wrongReceiver() {
  panel.token++;
  finish(preview);
}

export function shadow() {
  panel.token++;
  function finish() {
    preview.busy = false;
  }
  finish();
}

export function conditional(clear = false) {
  panel.token++;
  if (clear) panel.busy = false;
}

export function makeAbort() {
  return () => { panel.token++; };
}

export const isBusy = () => panel.busy;
