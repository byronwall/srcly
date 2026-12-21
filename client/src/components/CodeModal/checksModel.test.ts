import { beforeAll, describe, expect, it } from "vitest";
import { setMetricCatalog, type MetricCatalog, type MetricDef } from "../../utils/metricsStore";
import { offeredChecks } from "./checksModel";

const def = (id: string, check: "facts" | "render" | null) => ({ id, check }) as MetricDef;
const reasons = (r: string, ids: string[]) => Object.fromEntries(ids.map((id) => [id, r]));
const FACTS = ["dataflow_implicit_state", "dataflow_dropped_promises"];
const RENDER = ["dataflow_relay_hops", "dataflow_path_depth"];

beforeAll(() => {
  setMetricCatalog({
    groups: [],
    metrics: [...FACTS.map((id) => def(id, "facts")), ...RENDER.map((id) => def(id, "render")), def("loc", null)],
  } as unknown as MetricCatalog);
});

describe("the checks a file offers", () => {
  it("offers the facts check alone while the render-path rows hold values", () => {
    const na = { na_reasons: reasons("Not checked yet: run the data-flow check", FACTS) };
    expect(offeredChecks(na)).toEqual([{ kind: "facts", refresh: false }]);
  });

  it("offers a refresh for a result on older source, and the render-path check for its rows", () => {
    const na = {
      na_reasons: {
        ...reasons("Checked on older source: run the data-flow check again", FACTS),
        ...reasons("Not checked yet: run `srcly report --dataflow`", RENDER),
      },
    };
    expect(offeredChecks(na)).toEqual([
      { kind: "facts", refresh: true },
      { kind: "render", refresh: false },
    ]);
  });

  it("offers nothing for a file the check cannot fill", () => {
    expect(offeredChecks({ na_reasons: reasons("Declaration files hold no code to check", FACTS) })).toEqual([]);
    expect(offeredChecks({ na_reasons: reasons("No JSX in this file: render-path metrics do not apply", RENDER) })).toEqual([]);
    expect(offeredChecks({ na_reasons: { loc: "Not checked yet" } })).toEqual([]);
    expect(offeredChecks(undefined)).toEqual([]);
  });
});
