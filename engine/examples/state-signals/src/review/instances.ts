// Rule B keeps receivers apart: two instances of one class share declarations,
// not state. `work` sets `panel.busy`, but its stale branch clears
// `preview.busy`: `panel.busy` stays on when `cancelPanel` supersedes it. STUCK.
// `cancelPreview` bumps the other instance's token, so it supersedes nothing here.
class Request {
  token = 0;
  busy = false;
}

const panel = new Request();
const preview = new Request();

export async function work(get: () => Promise<void>) {
  const id = panel.token;
  panel.busy = true;
  await get();
  if (id !== panel.token) {
    preview.busy = false;
    return;
  }
  panel.busy = false;
}

export function cancelPanel() {
  panel.token++;
}

export function cancelPreview() {
  preview.token++;
}
