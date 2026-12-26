// @vitest-environment jsdom
import { createComponent, createSignal } from "solid-js";
import { render } from "solid-js/web";
import { afterEach, expect, it, vi } from "vitest";
import { replace } from "../../../navigation/store";

// The engine's build: a refresh keeps it `ready` and moves only the generation.
const [generation, setGeneration] = createSignal(1);
const routes = [{ key: "src/routes/index.tsx", pathPattern: "/", file: "src/routes/index.tsx", kind: "render" }];

vi.mock("../../../dataflow/availability", () => ({
  availabilityFor: () => "ready",
  statusFor: () => ({ state: "ready", generation: generation(), pythonApps: [] }),
  ensureStarted: () => Promise.resolve({}),
  refresh: () => Promise.resolve(undefined),
  watchProgress: <T,>(_root: string, promise: Promise<T>) => promise,
  watchStaleness: () => () => {},
}));
const fetchRoutes = vi.fn(async (_path: string) => ({ outcome: "ok", routes: structuredClone(routes) }));
vi.mock("../../../dataflow/api", () => ({
  fetchRoutes: (path: string) => fetchRoutes(path),
  fetchAnchorGraph: () => new Promise(() => {}),
  fetchFileExports: () => new Promise(() => {}),
  fetchRouteGraph: () => new Promise(() => {}),
  fetchRoutePath: () => new Promise(() => {}),
  fetchRouteSurface: () => new Promise(() => {}),
}));
vi.mock("../../../symbols/api", () => ({ fetchFlows: () => new Promise(() => {}) }));
vi.mock("../DependencyCanvas", () => ({ DependencyCanvas: () => null }));
// Every icon draws nothing ("then" stays undefined: the mock is not a promise).
vi.mock("lucide-solid", () => new Proxy({}, { get: (_, name) => (name === "then" ? undefined : () => null) }));

afterEach(() => vi.unstubAllGlobals());

it("asks for the routes again when the engine rebuilds, so a new route shows in the list (TASK-0191 X9)", async () => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  replace({ view: "graph", repo: "/repo" });
  const { default: FlowView } = await import("./FlowView");
  const host = document.createElement("div");
  document.body.append(host);
  const unmount = render(() => createComponent(FlowView, { rootPath: "/repo", onOpen: vi.fn() }), host);
  try {
    await vi.waitFor(() => expect(fetchRoutes).toHaveBeenCalledTimes(1));
    expect(fetchRoutes).toHaveBeenLastCalledWith("/repo");
    // A route file is added and the engine rebuilt.
    routes.push({ key: "src/routes/about.tsx", pathPattern: "/about", file: "src/routes/about.tsx", kind: "render" });
    setGeneration(2);
    await vi.waitFor(() => expect(fetchRoutes).toHaveBeenCalledTimes(2));
    expect(fetchRoutes).toHaveBeenLastCalledWith("/repo");
    await vi.waitFor(() => expect(document.body.textContent).toContain("/about"));

    // The next rebuild's reply is slow. The old build's rows are not offered while it loads (#1147).
    let answer = () => {};
    fetchRoutes.mockImplementationOnce(() => new Promise((resolve) => (answer = () => resolve({ outcome: "ok", routes: structuredClone(routes) }))));
    setGeneration(3);
    await vi.waitFor(() => expect(fetchRoutes).toHaveBeenCalledTimes(3));
    expect(document.body.textContent).not.toContain("/about");
    answer();
    await vi.waitFor(() => expect(document.body.textContent).toContain("/about"));
  } finally {
    unmount();
    host.remove();
  }
});
