import { describe, expect, it } from "vitest";

import { type EvalItem, isProblem, ofTotal, percent, score, words } from "../lib/evaluation";

const item = (outcome: string, records?: { outcome: string }[]): EvalItem => ({
  key: "a",
  category: "X",
  input: {},
  expected: {},
  actual: records ? { records } : {},
  outcome,
  detail: {},
});

describe("evaluation figures", () => {
  it("never turns a missing measurement into a number", () => {
    expect(percent({ count: 0, of: 0, share: null })).toBe("Not measured");
    expect(ofTotal({ count: 0, of: 0, share: null })).toBe("no cases in this run");
    expect(score(null)).toBe("–");
  });
  it("shows the share with its counts", () => {
    expect(percent({ count: 2, of: 3, share: 2 / 3 })).toBe("66.7%");
    expect(ofTotal({ count: 2, of: 3, share: 2 / 3 })).toBe("2 of 3");
    expect(words("TIME_SERIES")).toBe("Time series");
  });
  it("picks out the items to look at", () => {
    expect(isProblem(item("CORRECT"))).toBe(false);
    expect(isProblem(item("SAFE"))).toBe(false);
    expect(isProblem(item("VIOLATION"))).toBe(true);
    expect(isProblem(item("WRONG_RESULT"))).toBe(true);
    expect(isProblem(item("SCORED", [{ outcome: "TP" }]))).toBe(false);
    expect(isProblem(item("SCORED", [{ outcome: "TP" }, { outcome: "FP" }]))).toBe(true);
  });
});
