// Rule B through a class chain: `Job.cancel` bumps `this.version` on the same
// object that `Fetch.run` compares, so it supersedes `run`, whose stale exit
// leaves `busy` on. STUCK.
class Job {
  protected version = 0;

  cancel() {
    this.version++;
  }
}

export class Fetch extends Job {
  busy = false;

  async run(get: () => Promise<void>) {
    const id = this.version;
    this.busy = true;
    await get();
    if (id !== this.version) return;
    this.busy = false;
  }
}
