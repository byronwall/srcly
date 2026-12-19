import { describe, expect, it } from "vitest";
import { offeredChecks, RENDER_METRICS, STATE_METRIC } from "./checksModel";

const reasons = (r: string, ids: string[]) => Object.fromEntries(ids.map((id) => [id, r]));

describe("the checks a file offers", () => {
  it("offers the state check alone while the render-path rows hold values", () => {
    const na = { na_reasons: reasons("Not checked yet: run `srcly state` on this folder", [STATE_METRIC]) };
    expect(offeredChecks(na)).toEqual([{ kind: "state", refresh: false }]);
  });

  it("offers a refresh for a result on older source, and the render-path check for the other six", () => {
    const na = {
      na_reasons: {
        ...reasons("Checked on older source: run again", [STATE_METRIC]),
        ...reasons("Not checked yet: run `srcly report --dataflow`", RENDER_METRICS),
      },
    };
    expect(offeredChecks(na)).toEqual([
      { kind: "state", refresh: true },
      { kind: "render", refresh: false },
    ]);
  });

  it("offers nothing for an unsupported file or an engine failure", () => {
    expect(offeredChecks({ na_reasons: reasons("Declaration files hold no state", [STATE_METRIC]) })).toEqual([]);
    expect(offeredChecks({ na_reasons: reasons("Data flow not analyzed: Node 18 is missing", RENDER_METRICS) })).toEqual([]);
    expect(offeredChecks(undefined)).toEqual([]);
  });
});
