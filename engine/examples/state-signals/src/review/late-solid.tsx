// Rule D in Solid. `@late` marks each write that an older answer can reach; every other write is safe, for the reason beside it.
// The shapes are the hand-labelled sites of the rule's corpus.
import { batch, createEffect, createMemo, createSignal, on, onCleanup, onMount, untrack } from "solid-js";
import { createStore, produce } from "solid-js/store";

declare function api(path: string, options?: { signal?: AbortSignal }): Promise<string>;
declare function settings(): Promise<string>;

/** One request for each keystroke, no check (a folder picker). */
export function Picker(props: { root: string }) {
  const [query, setQuery] = createSignal("");
  const [rows, setRows] = createSignal<string[]>([]);
  const [error, setError] = createSignal("");
  const [loading, setLoading] = createSignal(false);
  const load = async (q: string) => {
    setLoading(true);
    try {
      const text = await api(`${props.root}/${q}`);
      setRows([text]); // @late
    } catch (e) {
      setError(String(e)); // the error of one action
    } finally {
      setLoading(false); // a constant
    }
  };
  createEffect(() => {
    void load(query());
  });
  return <input value={query()} onInput={(e) => setQuery(e.currentTarget.value)} title={rows().join() + error() + loading()} />;
}

/** Ways to say which run is current. */
export function Checked(props: { id: string }) {
  const [query] = createSignal("");
  const [a, setA] = createSignal("");
  const [b, setB] = createSignal("");
  const key = createMemo(() => query().trim());
  let run = 0;
  createEffect(async () => {
    const mine = ++run;
    const text = await api(query());
    if (mine !== run) return;
    setA(text);
    await settings();
    setB(text); // @late: the check was before this wait
  });
  createEffect(() => {
    let live = true;
    onCleanup(() => (live = false));
    void api(key()).then((text) => live && setA(text));
  });
  createEffect(() => {
    const id = props.id;
    const same = () => id === props.id;
    void api(id).then((text) => {
      if (!same()) return;
      batch(() => {
        setA(text);
        setB(text);
      });
    });
  });
  // A flag the timer turns over says nothing about a newer run.
  createEffect(() => {
    let slow = false;
    setTimeout(() => (slow = true), 1000);
    void api(query()).then((text) => {
      if (slow) return;
      setA(text); // @late
    });
  });
  // One flag for the whole component: it is still mounted when a newer run starts.
  let mounted = true;
  onCleanup(() => (mounted = false));
  createEffect(() => {
    void api(query()).then((text) => mounted && setB(text)); // @late
  });
  return <p>{a() + b()}</p>;
}

/** The trigger put in a value first, and a flag that the next run turns over. */
export function Built() {
  const [query] = createSignal("");
  const [a, setA] = createSignal("");
  let cancel: (() => void) | undefined;
  createEffect(() => {
    const url = new URL("/find", "https://example.test");
    url.searchParams.set("q", query());
    void api(url.href).then(setA); // @late
  });
  createEffect(() => {
    let live = true;
    cancel?.();
    cancel = () => {
      live = false;
    };
    void api(query()).then((text) => live && setA(text));
  });
  createEffect(() => {
    let live = true;
    const stop = () => (live = false);
    onCleanup(stop);
    void api(query()).then((text) => live && setA(text));
  });
  createEffect(() => {
    let live = true;
    void api(query()).then((text) => live && setA(text)); // @late: Solid does not run a returned function
    return () => (live = false);
  });
  createEffect(() => {
    const timer = setTimeout(() => void api(query()).then(setA), 100); // read later, so it starts no new run
    onCleanup(() => clearTimeout(timer));
  });
  createEffect(() => {
    if (!query()) return;
    const timer = setTimeout(() => void api(query()).then(setA), 100); // @late: the first read starts the runs
    onCleanup(() => clearTimeout(timer));
  });
  const [totals, setTotals] = createStore<{ rows: Record<string, string> }>({ rows: {} });
  createEffect(() => {
    void api(query()).then((text) => setTotals(produce((s) => void (s.rows["first"] = text)))); // @late: every run writes one row
  });
  const [list, setList] = createStore({ rows: [""] });
  createEffect(() => {
    void api(query()).then((text) =>
      setList( // @late: an upsert writes the same rows on every run
        produce((s) => {
          const at = s.rows.indexOf(text);
          if (at >= 0) s.rows[at] = text;
          else s.rows.push(text);
        }),
      ),
    );
  });
  createEffect(() => {
    const key = query();
    void api(key).then((text) => setTotals(produce((s) => void (s.rows[key] = text)))); // its own row
  });
  return <p>{a() + JSON.stringify([totals.rows, list.rows])}</p>;
}

/** A check on one way out and not on the other (a report page, a canvas). */
export function HalfChecked() {
  const [problem, setProblem] = createSignal("");
  const [choice, setChoice] = createSignal("");
  let ticket = 0;
  const take = async (name: string) => {
    const mine = ++ticket;
    try {
      const text = await api(name);
      if (mine !== ticket) return;
      setChoice(text);
    } catch (e) {
      setProblem(String(e)); // @late: this function checks its other write
    }
  };
  return <input onChange={(e) => void take(e.currentTarget.value)} title={problem() + choice()} />;
}

/** The trigger in `on`, and work behind a timer. */
export function Sources(props: { map: { root: string; file: string } }) {
  const [query] = createSignal("");
  const [a, setA] = createSignal("");
  const [b, setB] = createSignal("");
  let timer = 0;
  createEffect(on(query, (q) => {
    clearTimeout(timer);
    timer = window.setTimeout(() => void api(q).then(setA), 150); // @late: the timer stops a wait, not a request
  }));
  createEffect(on(() => props.map.file, async () => {
    const text = await api(props.map.file);
    setB(text); // @late
  }));
  onMount(async () => setA(await api(query()))); // runs once
  createEffect(() => {
    void api(untrack(query)).then(setB); // nothing it reads runs it again
  });
  createEffect(async () => {
    const root = props.map.root;
    const text = await settings();
    setA(root + text); // the request asks the same thing every time
  });
  return <p>{a() + b()}</p>;
}

/** Work that does not overlap, and writes that hold other runs' answers. */
export function Apart() {
  const [page] = createSignal(0);
  const [busy, setBusy] = createSignal(false);
  const [rows, setRows] = createSignal<string[]>([]);
  const [files, setFiles] = createSignal<Record<string, string>>({});
  const [form, setForm] = createStore({ stage: "" });
  const more = async (at: number) => {
    if (busy()) return;
    setBusy(true);
    const text = await api(String(at));
    setRows([text]); // a second run never starts
    setBusy(false);
  };
  createEffect(() => void more(page()));
  createEffect(() => {
    const name = String(page());
    void api(name).then((text) => setFiles((old) => ({ ...old, [name]: text }))); // its own entry
  });
  const update = async (next: string) => {
    const previous = form.stage;
    setForm("stage", next);
    try {
      const saved = await api(next);
      setForm("stage", saved); // @late
    } catch {
      setForm("stage", previous); // @late: puts back what the newer choice replaced
    }
  };
  return (
    <select onChange={(e) => void update(e.currentTarget.value)} title={rows().join() + JSON.stringify(files())}>
      <option>{form.stage}</option>
    </select>
  );
}

/** A read or a row that a local helper or a lookup stands for. */
export function Helpers(props: { id: number }) {
  const [query] = createSignal("");
  const [page] = createSignal(0);
  const [a, setA] = createSignal("");
  const [store, setStore] = createStore<{ rows: { id: number; text: string }[]; total: string }>({ rows: [], total: "" });
  const hasQuery = () => query().length > 0;
  function readQuery(prefix: string) {
    const text = query();
    return prefix + text;
  }
  const readPage = () => String(page());
  const trimmed = createMemo(() => query().trim());
  createEffect(() => {
    if (!hasQuery()) return;
    const timer = setTimeout(() => void api(query()).then(setA), 100); // @late: the helper reads the query
    onCleanup(() => clearTimeout(timer));
  });
  createEffect(() => {
    if (!query()) return;
    const timer = setTimeout(() => void api(readQuery("q=")).then(setA), 100); // @late
    onCleanup(() => clearTimeout(timer));
  });
  createEffect(() => {
    if (!trimmed()) return;
    setTimeout(() => void api(query()).then(setA), 100); // @late
  });
  createEffect(on(query, () => void setTimeout(() => void api(readQuery("")).then(setA), 100))); // @late
  createEffect(on(hasQuery, () => void setTimeout(() => void api(query()).then(setA), 100))); // @late
  const makeRead = () => () => query();
  createEffect(() => {
    makeRead();
    setTimeout(() => void api(query()).then(setA), 100); // making a function reads nothing
  });
  createEffect(() => {
    if (!hasQuery()) return;
    setTimeout(() => void api(readPage()).then(setA), 100); // the page starts no run
  });
  createEffect(() => {
    const key = page();
    void api(String(key)).then((text) =>
      setStore(produce((s) => {
        const at = s.rows.findIndex((r) => r.id === key);
        if (at >= 0) s.rows[at] = { id: key, text }; // its own row
        else s.rows.push({ id: key, text });
      })),
    );
    void api(String(key)).then((text) =>
      setStore(produce((s) => {
        const mine = s.rows.find((r) => key === r.id && !!r.text);
        if (mine) mine.text = text; // its own row
      })),
    );
    void api(String(key)).then((text) => setStore("rows", (r) => r.id === key, "text", text)); // its own row
  });
  createEffect(() => {
    const key = page();
    void api(String(key)).then((text) =>
      setStore(produce((s) => { // @late: the first row with text is the same for every run
        const at = s.rows.findIndex((r) => r.id === key || !!r.text);
        s.rows[at] = { id: key, text };
      })),
    );
    void api(String(key)).then((text) =>
      setStore(produce((s) => { // @late: one total for all rows
        s.rows[s.rows.findIndex((r) => r.id === key)].text = text;
        s.total = text;
      })),
    );
  });
  createEffect(() => {
    void api(String(props.id)).then((text) =>
      setStore(produce((s) => { // @late: the row selected by now, not the one asked for
        s.rows[s.rows.findIndex((r) => r.id === props.id)].text = text;
      })),
    );
  });
  return <p>{a() + store.total}</p>;
}

/** Rows that look like the reply's own, and are not. */
export function NotOwn(props: { id: number; filter: string }) {
  const [store, setStore] = createStore<{ rows: { id: number; text: string }[]; total: { text: string } }>({ rows: [], total: { text: "" } });
  createEffect(async () => {
    const key = props.id;
    const before = store.rows.findIndex((r) => r.id === key);
    const matches = (r: { id: number; text: string }) => r.id === key || !r.text;
    const mine = (r: { id: number }) => r.id === key;
    const text = await api(String(key));
    setStore("rows", before, "text", text); // @late: the rows can move while it waits
    const at = store.rows.findIndex((r) => r.id === key);
    setStore("rows", at, "text", text); // its own row
    setStore("rows", matches, "text", text); // @late: rows with no text match every run
    setStore("rows", mine, "text", text); // its own row
    const now = props.id;
    setStore("rows", (r) => r.id === now, "text", text); // @late: the row selected by now
    setStore(produce((s) => { // @late: an alias of a total for all rows
      s.rows[s.rows.findIndex(mine)].text = text;
      const total = s.total;
      total.text = text;
    }));
  });
  createEffect(async () => {
    const key = props.id;
    const text = await api(key + props.filter);
    setStore("rows", (r) => r.id === key, "text", text); // @late: two filters share the row
  });
  return <p>{store.total.text}</p>;
}

/** The reply's own rows and entries, written in other ways. */
export function StillOwn(props: { id: number; other: number }) {
  const [query] = createSignal("");
  const trimmed = createMemo(() => query().trim());
  const [store, setStore] = createStore<{ rows: { id: number; text: string }[]; texts: Record<string, string> }>({ rows: [], texts: {} });
  createEffect(async () => {
    const key = props.id;
    const text = await api(String(key));
    const at = store.rows.findIndex((r) => r.id === key);
    batch(() => setStore("rows", at, "text", text)); // `batch` runs at once
    setTimeout(() => setStore("rows", at, "text", text), 100); // @late: the rows can move before the timer
    setStore(produce((s) => void (s.rows.find((r) => r.id === key)!.text = text))); // its own row
  });
  createEffect(async () => {
    const a = props.id;
    const b = props.other;
    const [x, y] = await Promise.all([api(String(a)), api(String(b))]);
    setStore(produce((s) => void (s.texts[a] = x))); // each answer under its own key
    setStore(produce((s) => void (s.texts[b] = y)));
  });
  createEffect(async () => {
    const q = query();
    const text = await api(trimmed());
    setStore(produce((s) => void (s.texts[q] = text))); // @late: known false alarm, the memo holds nothing but the query
  });
  createEffect(async () => {
    const key = props.id;
    const text = await api(String(key) + query());
    setStore(produce((s) => void (s.texts[key] = text))); // @late: two queries share the entry
  });
  const [selection] = createSignal({ id: "", filter: "" });
  const id = createMemo(() => selection().id);
  const filter = createMemo(() => selection().filter);
  createEffect(async () => {
    const key = id();
    const text = await api(key + filter());
    setStore(produce((s) => void (s.texts[key] = text))); // @late: the filter can change under one id
  });
  return <p>{store.rows.length}</p>;
}
