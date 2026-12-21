import { describe, expect, it } from "vitest";

import { formatCell, formatCompact, formatNumber } from "../lib/format";
import { toPayload } from "../pages/Settings";

describe("formatting", () => {
  it("shows at most two decimals but never rounds small fractions to zero", () => {
    expect(formatNumber(1234.567)).toBe("1,234.57");
    expect(formatNumber(0.00123)).toBe("0.00123");
    expect(formatNumber(0)).toBe("0");
  });
  it("formats cells by type", () => {
    expect(formatCell("372118.25", "DECIMAL")).toBe("372,118.25");
    expect(formatCell("10", "DECIMAL")).toBe("10.00");
    expect(formatCell(2025, "INTEGER")).toBe("2,025");
    expect(formatCell("2025-03-01T00:00:00", "DATETIME")).toBe("2025-03-01");
    expect(formatCell(true, "BOOLEAN")).toBe("Yes");
    expect(formatCell(null, "TEXT")).toBe("");
  });
  it("uses compact notation only for large values", () => {
    expect(formatCompact(1_250_000)).toBe("1.3M");
    expect(formatCompact(950)).toBe("950");
  });
});

it("converts edited settings once, so 1.05 stays 1.05", () => {
  expect(toPayload({ iqr_multiplier: "1.05", model_name: "x" }, { iqr_multiplier: 3, model_name: "y" })).toEqual({
    iqr_multiplier: 1.05,
    model_name: "x",
  });
});
