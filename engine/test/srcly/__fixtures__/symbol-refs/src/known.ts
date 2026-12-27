import { Store } from "./m";
export interface Job {
  name: string;
  run(): void;
  next?: Job;
}
export const JOB: Job = { name: "a", run() {}, next: { name: "b", run: () => {} } };
export const JOBS: Record<string, Job> = { first: { name: "c", run() {} }, again: JOB };
const made: { bump(): void } = new Store();
let later: Job = { name: "d", run() {} };
export function go(job: Job) {
  JOB.run();
  JOB["run"]();
  JOB.next!.run();
  JOBS.first.run();
  JOBS.again.run();
  made.bump();
  job.run();
  later.run();
  later = job;
  TABLE.run();
  SORT.compare("a", "b");
}
const TABLE: Record<string, () => void> = { run() {} };
const SORT: Intl.Collator = { compare: () => 0, resolvedOptions: () => new Intl.Collator().resolvedOptions() };
export interface Timed extends Job {
  at: number;
}
export class Alarm implements Timed {
  name = "e";
  at = 1;
  run() {}
}
export class Loud extends Alarm {
  run() {
    super.run();
  }
}
class Core {
  run() {}
}
export class Lazy extends Core implements Job {
  name = "f";
}
const HOOKS: { open(): void; close(): void; keep(): void } = { open() {}, close() {}, keep() {} };
export function install(open: () => void) {
  Object.assign(HOOKS, { open });
  HOOKS.close = open;
  HOOKS.open();
  HOOKS.close();
  HOOKS.keep();
}
interface Bumps {
  bump(): void;
}
export class Kept extends Store implements Bumps {}
