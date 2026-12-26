// @vitest-environment jsdom
import { createComponent } from "solid-js";
import { render } from "solid-js/web";
import { afterEach, expect, it, vi } from "vitest";
import { go, location, replace } from "../../navigation/store";
import FlowsView from "./FlowsView";

// Every icon draws nothing ("then" stays undefined: the mock is not a promise).
vi.mock("lucide-solid", () => new Proxy({}, { get: (_, name) => (name === "then" ? undefined : () => null), has: () => true }));

afterEach(() => { vi.unstubAllGlobals(); });

function mount() {
  const requests: { url: URL; reply: (status: number) => Promise<void>; send: (body: object) => Promise<void> }[] = [];
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("fetch", (href: string) => new Promise<Response>((resolve) => {
    const url = new URL(href);
    const group = url.searchParams.get("group") ?? "roots";
    const file = `${group}.ts`;
    const map = {
      root: url.searchParams.get("path"), group, groups: ["a", "b", "roots"].map((name) => ({ name, flows: 1 })), sharedAt: 2, together: [], depth: 4,
      flows: [{ id: `${file}#run`, name: "run", file, line: 1, functions: 2, files: [[file, 0], ["lib.ts", 1]] }],
    };
    requests.push({
      url,
      async send(body) {
        resolve(Response.json(body));
        await new Promise((done) => setTimeout(done, 0));
      },
      async reply(status) {
        resolve(Response.json(status === 200 ? map : { detail: "Missing group" }, { status }));
        await new Promise((done) => setTimeout(done, 0));
      },
    });
  }));
  replace({ view: "flows", repo: "/repo", fgroup: "a", fsel: "a.ts#run" });
  const host = document.createElement("div");
  document.body.append(host);
  const unmount = render(() => createComponent(FlowsView, { rootPath: "/repo", onOpenAt: vi.fn() }), host);
  return { requests, host, dispose() { unmount(); host.remove(); } };
}

it("ignores the first visit's 404 after returning to the same group and clears old rows during a switch", async () => {
  const { requests, host, dispose } = mount();
  try {
    go({ fgroup: "b", fsel: undefined });
    await requests[1].reply(200);
    expect(host.querySelector('[data-flow-row="b.ts#run"]')).toBeTruthy();
    window.history.back();
    await vi.waitFor(() => expect(requests).toHaveLength(3));
    expect.soft(host.querySelector("[data-flow-row]")).toBeNull();
    expect(host.querySelector('[data-flow-group="a"]')?.getAttribute("aria-checked")).toBe("true");
    expect(host.querySelector('[data-flow-group="b"]')).toBeTruthy();
    await requests[2].reply(200);
    await requests[0].reply(404);
    expect(location().fgroup).toBe("a");
    expect(location().fsel).toBe("a.ts#run");
    expect(host.querySelector('[data-flow-group="a"]')).toBeTruthy();
    expect(requests).toHaveLength(3);
  } finally { dispose(); }
});

it("does not copy the old flow's rows under the new name while the next tree loads", async () => {
  const { requests, dispose, host } = mount();
  try {
    replace({ view: "flows", repo: "/repo", fgroup: "a", fsel: "a.ts#run", fread: true });
    await requests[0].reply(200);
    const tree = { flow: { id: "a.ts#run", name: "run", file: "a.ts", line: 1, functions: 1, files: [["a.ts", 0]] }, rows: [] };
    await vi.waitFor(() => expect(requests).toHaveLength(2));
    await requests[1].send(tree);
    const copy = () => host.querySelector<HTMLButtonElement>("[data-flow-copy-all]")!;
    await vi.waitFor(() => expect(copy().disabled).toBe(false));
    replace({ view: "flows", repo: "/repo", fgroup: "a", fsel: "a.ts#other", fread: true });
    await vi.waitFor(() => expect(requests).toHaveLength(3));
    expect(copy().disabled).toBe(true);
    await requests[2].send({ ...tree, flow: { ...tree.flow, id: "a.ts#other", name: "other" } });
    await vi.waitFor(() => expect(copy().disabled).toBe(false));
  } finally { replace({ view: "flows", repo: "/repo", fread: undefined }); dispose(); }
});

it("only a mounted view's current 404 may fall back to the default group", async () => {
  const old = mount();
  old.dispose();
  const { requests, host, dispose } = mount();
  try {
    await old.requests[0].reply(404);
    expect(location().fgroup).toBe("a");
    await requests[0].reply(404);
    expect(location().fgroup).toBeUndefined();
    expect(location().fsel).toBeUndefined();
    expect(requests[1].url.searchParams.has("group")).toBe(false);
    await requests[1].reply(404);
    expect(requests).toHaveLength(2);
    host.querySelector<HTMLButtonElement>("[data-flows-retry]")!.click();
    expect(host.querySelector("[data-flows-loading]")).toBeTruthy();
    await requests[2].reply(200);
    expect(host.querySelector('[data-flow-group="roots"]')).toBeTruthy();
    expect(requests).toHaveLength(3);
  } finally { dispose(); }
});
