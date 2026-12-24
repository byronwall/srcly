import { Box, LIMIT as limit } from "./shapes-lib";
import * as lib from "./shapes-lib";
import { createSignal, useReducer, useRef } from "./runtime";

// Each component is one way for a handler to reach code; `test/srcly/gestures.test.ts` edits each and expects its gesture to change.

const reduce = (total: number, step: number) => total + step * 2;
export function Reducer() {
  const [total, add] = useReducer(reduce, 0);
  // @gesture click -> total
  return <b onClick={() => add(1)}>{total}</b>;
}

function useSaved(key: string) {
  const [value, setValue] = createSignal("");
  const save = (next: string) => setValue(`${key}:${next}`);
  return [value, save] as const;
}
export function OwnHook() {
  const [note, setNote] = useSaved("k");
  // @gesture click -> note
  return <b onClick={() => setNote("x")}>{note()}</b>;
}

export function Namespace() {
  const [size, setSize] = createSignal(limit);
  // @gesture click -> size
  return <b onClick={() => setSize(lib.LARGE)}>{size()}</b>;
}

export function Method() {
  const box = new Box();
  // @gesture click -> nothing read
  return <b onClick={() => box.grow()}>grow</b>;
}

export function Static() {
  // @gesture click -> location.assign
  return <b onClick={() => Box.open("a")}>open</b>;
}

export function Ref() {
  const latest = useRef(() => {});
  latest.current = () => location.assign("/ref");
  const place = useRef({ href: "" });
  place.current = { href: limit > 5 ? "/far" : "/near" };
  return (
    <p>
      {
        // @gesture click -> location.assign
        <b onClick={() => latest.current()}>ref</b>
      }
      {
        // @gesture click -> location.assign
        <i onClick={() => location.assign(place.current.href)}>place</i>
      }
    </p>
  );
}

export function Default({ onGo = () => location.assign("/default") }: { onGo?: () => void }) {
  // @gesture click -> location.assign
  return <b onClick={onGo}>go</b>;
}

const TABS = [{ id: "one", href: "/one" }];
export function Tabs() {
  return (
    <p>
      {TABS.filter((tab) => tab.id).map((tab) => (
        // @gesture click -> location.assign
        <b onClick={() => location.assign(tab.href)}>{tab.id}</b>
      ))}
    </p>
  );
}

function Pick(props: { onPick: (to: string) => void }) {
  const home = "/home";
  // The argument is the child's own, so the gesture is the child's too.
  // @gesture click -> location.assign
  return <b onClick={() => props.onPick(home)}>pick</b>;
}
export const Picker = () => <Pick onPick={(to) => location.assign(to)} />;

export function Ctrl() {
  // @gesture click -> location.assign
  // @gesture cmd-click -> location.assign
  return <b onClick={(event) => (event.metaKey || event.ctrlKey ? location.assign("/new") : location.assign("/here"))}>ctrl</b>;
}

export function NotCommand() {
  // Command does nothing here, and Control acts as the plain click.
  // @gesture click -> location.assign
  // @gesture cmd-click -> nothing read
  return <b onClick={(event) => !event.metaKey && location.assign("/plain")}>not command</b>;
}
