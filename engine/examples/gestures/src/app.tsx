import { moved } from "./helpers";
import { Untyped, createSignal } from "./runtime";
import { useStore } from "./store";

const STEP: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1 };
const JUMP = new Set(["Home"]);

type Item = { id: string; folder: boolean };

function Button(props: { label: string; onClick: () => void }) {
  return <button onClick={props.onClick}>{props.label}</button>;
}

function Link(props: { label: string; onGo?: () => void }) {
  return <a onClick={() => props.onGo?.()}>{props.label}</a>;
}

function Row(props: { item: Item; onPick: (item: Item) => void; onOpen: (item: Item) => void }) {
  const hide = useStore((state) => state.hide);
  const press = (event: MouseEvent) => {
    if (event.altKey) {
      hide(props.item.id);
      return;
    }
    if (event.metaKey || event.ctrlKey) return props.onOpen(props.item);
    props.onPick(props.item);
  };
  return (
    // @gesture click -> picked
    // @gesture alt-click -> set
    // @gesture cmd-click -> opened
    // @gesture double-click -> opened
    // @gesture right-click -> nothing read
    <li onClick={press} onDblClick={() => props.item.folder && props.onOpen(props.item)} onContextMenu={(event) => event.preventDefault()} title="Click picks, Cmd-click opens">
      {props.item.id}
    </li>
  );
}

export function List(props: { items: Item[] }) {
  const [picked, setPicked] = createSignal<string | null>(null);
  const [opened, setOpened] = createSignal<string | null>(null);
  const [index, setIndex] = createSignal(0);
  const reset = useStore((state) => state.reset);
  const go = (at: { to: string }) => {
    const next = at.to;
    setOpened(next);
  };

  const pick = (item: Item) => {
    if (picked() === item.id) setPicked(null);
    else setPicked(item.id);
  };
  const open = (item: Item) => setOpened(item.id);
  // An optional part of the event, handed on.
  const jump = (to: number, keys?: { shiftKey?: boolean }) => setIndex(keys?.shiftKey ? to * 2 : to);
  const onKey = (event: KeyboardEvent) => {
    const key = event.key;
    if (key === "ArrowDown") setIndex(moved(index(), 1));
    else if (key === "ArrowUp") setIndex(moved(index(), -1));
    if (key === "Escape") {
      if (event.shiftKey) reset();
      else setOpened(null);
    }
  };
  // @gesture key ArrowDown -> index
  // @gesture key ArrowUp -> index
  // @gesture key Escape -> opened
  // @gesture key shift-Escape -> set
  window.addEventListener("keydown", onKey);

  return (
    <section>
      <ul>
        {props.items.map((item) => (
          <Row item={item} onPick={pick} onOpen={open} />
        ))}
      </ul>
      {
        // @gesture click -> set
        <Button label="Show all" onClick={reset} />
      }
      {
        // @gesture click -> opened
        <Button label="Close" onClick={() => setOpened(null)} />
      }
      {
        // @gesture click -> picked
        <Link label="Unpick" onGo={() => setPicked(null)} />
      }
      {
        // @gesture click -> index
        // @gesture shift-click -> index
        <a onClick={(event) => jump(1, event)}>first</a>
      }
      {
        // JSX with no type for the event: the names still say what is read.
        // @gesture key Enter -> index
        <Untyped onKeyDown={(event) => event.key === "Enter" && jump(0)} />
      }
      {
        // The keys of a table, and a write that only its caller explains.
        // @gesture key ArrowLeft -> opened
        // @gesture key ArrowRight -> opened
        // @gesture key Home -> opened
        <ol onKeyDown={(event: KeyboardEvent) => (event.key in STEP || JUMP.has(event.key)) && go({ to: "next" })} />
      }
      <p>{opened()}</p>
    </section>
  );
}
