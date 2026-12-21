import { describe, expect, it } from "vitest";

import { arrange, drawable, formatValue, formatX, lowest } from "../charts/data";
import { wrap } from "../charts/png";
import type { ChartSpec } from "../types";

const bar: ChartSpec = {
  type: "bar",
  title: "t",
  x: { field: "region", title: "Region", kind: "category" },
  y: [{ field: "total", title: "Total", format: "number:2" }],
  sort: "y_desc",
  data: {
    columns: ["region", "total"],
    rows: [
      ["West", "9.50"],
      [null, "10.00"],
    ],
  },
};

describe("drawable", () => {
  it("accepts complete specs and refuses anything else", () => {
    expect(drawable(bar)).toBe(true);
    expect(drawable({ ...bar, type: "pie" as never })).toBe(false);
    expect(drawable({ ...bar, y: [{ field: "nope", title: "", format: "number:0" }] })).toBe(false);
    expect(drawable({ ...bar, data: undefined })).toBe(false);
    expect(drawable(null)).toBe(false);
  });
});

describe("arrange", () => {
  it("sorts by numeric value, not by text, and names empty categories", () => {
    expect(arrange(bar).points).toEqual([
      { x: "(empty)", s0: 10 },
      { x: "West", s0: 9.5 },
    ]);
  });

  it("splits a result into series with stable colours", () => {
    const { points, series } = arrange({
      ...bar,
      type: "line",
      sort: "x_asc",
      x: { field: "m", title: "M", kind: "time", unit: "month" },
      series: { field: "r", title: "R" },
      data: {
        columns: ["m", "r", "total"],
        rows: [
          ["2025-02-01", "b", 4],
          ["2025-01-01", "b", 3],
          ["2025-01-01", "a", 1],
        ],
      },
    });
    expect(series.map((s) => s.name)).toEqual(["a", "b"]);
    expect(points).toEqual([
      { x: "2025-01-01", s0: 1, s1: 3 },
      { x: "2025-02-01", s1: 4 },
    ]);
  });
});

describe("labels", () => {
  it("formats dates as written, whatever the time zone", () => {
    const axis = { field: "d", title: "D", kind: "time" as const };
    expect(formatX("2025-01-01", { ...axis, unit: "month" })).toBe("Jan 2025");
    expect(formatX("2025-07-01", { ...axis, unit: "quarter" })).toBe("Q3 2025");
    expect(formatX("2025-08-14", { ...axis, unit: "day" })).toBe("14 Aug 2025");
  });
  it("formats values", () => {
    expect(formatValue(1234567.891, "number:2")).toBe("1,234,567.89");
    expect(formatValue(1234567.891, "compact", true)).toBe("1.2M");
    expect(formatValue(0.234, "percent:1")).toBe("23.4%");
    expect(formatValue(23.4, "percentvalue:1")).toBe("23.4%");
  });
});

describe("axis and image helpers", () => {
  const line = (...values: number[]) => ({
    points: values.map((v, x) => ({ x, s0: v })),
    series: [{ key: "s0", name: "a", colour: "", format: "number:2" as const }],
  });
  it("starts a line at zero unless the changes would vanish", () => {
    expect(lowest(line(6, 10))).toBe(0);
    expect(lowest(line(98, 100))).toBe("auto");
    expect(lowest(line(-5, 100))).toBe("auto");
  });
  it("keeps a decimal on small percentage ticks", () => {
    expect([0.005, 0.01, 0.015].map((v) => formatValue(v, "percent:1", true))).toEqual(["0.5%", "1%", "1.5%"]);
  });
  it("wraps long titles at words", () => {
    expect(wrap("one two three", 7, (t) => t.length)).toEqual(["one two", "three"]);
  });
});
