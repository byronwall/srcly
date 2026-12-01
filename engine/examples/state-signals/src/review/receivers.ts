// Rule B needs the receiver, not only the declaration:
// - `apply` compares a fresh editor's `draft.token`, which is not `this.token`.
// - `watch` compares the token inside a callback, which runs when `some` calls
//   it, not as the test's own comparison.
// Neither is a guard, so `busy` has no token finding.
export class Editor {
  token = 0;
  busy = false;

  bump() {
    this.token++;
  }

  apply() {
    const draft = new Editor();
    this.busy = true;
    if (draft.token === 0) this.busy = false;
  }

  watch(ids: number[]) {
    this.busy = true;
    if (ids.some((id) => id === this.token)) this.busy = false;
  }
}
