// Rule D in React. `@late` marks each write that an older answer can reach (see late-solid.tsx).
import { useCallback, useEffect, useRef, useState } from "react";

declare function api(path: string, options?: { signal?: AbortSignal }): Promise<string>;
declare function layout(nodes: string[]): Promise<string>;
type Files = { config: () => Promise<string>; watch: (f: (path: string) => void) => () => void };

export function Profile({ id, files, ready, nodes }: { id: string; files: Files; ready: boolean; nodes: () => string[] }) {
  const [user, setUser] = useState("");
  const [name, setName] = useState("");
  const [theme, setTheme] = useState("");
  const [error, setError] = useState<string[]>([]);
  const mounted = useRef(true);
  useEffect(() => {
    void api(id).then((text) => setUser(text)); // @late
  }, [id]);
  useEffect(() => {
    let live = true;
    void Promise.all([api(id), files.config()]).then(([text]) => {
      if (!live) return;
      setUser(text);
    });
    return () => {
      live = false;
    };
  }, [id, files]);
  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      const text = await api(id, { signal: controller.signal });
      setUser(text); // a superseded request rejects
    };
    load().catch((e: unknown) => {
      if (e instanceof Error && e.name === "AbortError") return;
      setError([String(e)]);
    });
    return () => controller.abort();
  }, [id]);
  useEffect(() => {
    void api(id).then((text) => {
      if (mounted.current) setName(text); // @late: mounted is not current
    });
  }, [id]);
  useEffect(() => {
    void files.config().then((text) => setTheme(text)); // asks one thing, whatever starts it
  }, [files]);
  useEffect(() => {
    if (!ready) return;
    void layout(nodes()).then((text) => setName(text)); // `ready` is not in the question
  }, [ready]);
  useEffect(() => files.watch((path) => void api(path).then(setTheme)), [files]); // an event starts it, not the effect
  const load = useCallback(async () => setUser(await api("all")), []); // @late
  // The change goes out in a function `act` is handed, and `load` answers after it (a role menu).
  const act = async (run: () => Promise<unknown>) => {
    await run();
    await load();
  };
  const read = async (file: File | undefined) => {
    try {
      await api(String(file));
    } catch {
      setError(["Could not read this file."]); // a constant
    }
  };
  return (
    <form title={user + name + theme + error.join()}>
      <input onChange={(e) => void act(() => api(e.target.value))} />
      <input type="file" onChange={(e) => void read(e.target.files?.[0])} />
    </form>
  );
}

export function List({ project }: { project: string }) {
  const [members, setMembers] = useState("");
  const [copied, setCopied] = useState("");
  const load = async () => {
    setMembers(await api(project)); // @late
  };
  const act = async (run: () => Promise<unknown>) => {
    await run();
    await load();
  };
  const copy = async (row: string) => {
    await api(row);
    setCopied(row); // every click counts: no choice to replace
  };
  return (
    <div title={members + copied}>
      <select onChange={(e) => void act(() => api(e.target.value))} />
      <button onClick={(e) => void copy(e.currentTarget.value)} />
    </div>
  );
}

/** Refs that say which run is current. */
export function Refs({ id }: { id: string }) {
  const [text, setText] = useState("");
  const run = useRef(0);
  const wanted = useRef(id);
  wanted.current = id;
  useEffect(() => {
    const mine = ++run.current;
    void api(id).then((t) => {
      if (mine === run.current) setText(t);
    });
  }, [id]);
  useEffect(() => {
    void api(id).then((t) => {
      if (wanted.current !== id) return;
      setText(t);
    });
  }, [id]);
  useEffect(() => {
    const state = { live: true };
    void api(id).then((t) => state.live && setText(t));
    return () => {
      state.live = false;
    };
  }, [id]);
  return <p>{text}</p>;
}

/** The list names a function, which changes with its own list. */
export function Loader({ id }: { id: string }) {
  const [text, setText] = useState("");
  const load = useCallback(async () => {
    setText(await api(id)); // @late
  }, [id]);
  useEffect(() => {
    void load();
  }, [load]);
  return <p>{text}</p>;
}

/** What a signal proves, and what it does not. */
export function Signals({ id }: { id: string }) {
  const [text, setText] = useState("");
  useEffect(() => {
    void api(id, { signal: AbortSignal.timeout(5000) }).then(setText); // @late: a timeout is no newer run
  }, [id]);
  useEffect(() => {
    const controller = new AbortController();
    void fetch(`/items/${id}`, { signal: controller.signal })
      .then((r) => r.text()) // the body read rejects too
      .then(setText);
    return () => controller.abort();
  }, [id]);
  useEffect(() => {
    const controller = new AbortController();
    void api(id, { signal: controller.signal }).then(async (raw) => {
      const view = await layout([raw]);
      setText(view); // @late: this wait takes no signal
    });
    return () => controller.abort();
  }, [id]);
  useEffect(() => {
    const controller = new AbortController();
    void api(id, { signal: controller.signal })
      .then(setText)
      .catch(() => setText(`none for ${id}`)); // @late: an aborted run gets here
    return () => controller.abort();
  }, [id]);
  return <p>{text}</p>;
}

/** A helper that hands its request back, a cleanup with a name, and values made from the answer. */
export function Shapes({ id }: { id: string }) {
  const [text, setText] = useState("");
  const [view, setView] = useState({ rows: [""], open: true });
  const [status, setStatus] = useState("");
  const ask = async (key: string) => {
    return api(key);
  };
  useEffect(() => {
    void ask(id).then(setText); // @late
  }, [id]);
  useEffect(() => {
    let live = true;
    void api(id).then((t) => live && setText(t));
    const stop = () => {
      live = false;
    };
    return stop;
  }, [id]);
  useEffect(() => {
    void api(id).then((t) => setView((old) => ({ ...old, rows: t.split(",").map((x) => x.trim()) }))); // @late: every row is replaced
  }, [id]);
  useEffect(() => {
    void fetch(`/items/${id}`).then((r) => setStatus(r.ok ? "ready" : "failed")); // @late
  }, [id]);
  return <p title={status}>{text + view.rows.join()}</p>;
}
