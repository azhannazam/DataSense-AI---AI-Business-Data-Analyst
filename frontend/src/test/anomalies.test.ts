import { describe, expect, it } from "vitest";

import { measured, questionFor, whereOf } from "../lib/anomalies";
import type { Anomaly } from "../types";

const base: Anomaly = {
  id: 1,
  dataset_id: 1,
  table: "sales",
  detector: "TIME_SERIES",
  method: "m",
  column: "revenue",
  unit: null,
  group: null,
  affected_rows: 0,
  row_ids: [],
  period_start: "2025-08-14",
  period_end: "2025-08-14",
  observed: 1234.5,
  expected_low: 100,
  expected_high: 200,
  score: 9,
  severity: "HIGH",
  explanation: "",
  status: "NEW",
  note: null,
  status_at: null,
  created_at: "",
};

describe("whereOf", () => {
  it("names the period or the source rows", () => {
    expect(whereOf(base)).toBe("2025-08-14");
    expect(whereOf({ ...base, period_end: "2025-08-20" })).toBe("2025-08-14 to 2025-08-20");
    const rows = { ...base, detector: "DUPLICATE_ROW" as const, period_start: null, period_end: null };
    expect(whereOf({ ...rows, row_ids: [7], affected_rows: 1 })).toBe("source row 7");
    expect(whereOf({ ...rows, row_ids: [7, 9], affected_rows: 2 })).toBe("source rows 7, 9");
    expect(whereOf({ ...rows, row_ids: [1, 2, 3, 4, 5], affected_rows: 1200 })).toBe("1,200 rows");
  });
});

describe("measured", () => {
  it("shows one-sided and two-sided ranges", () => {
    expect(measured(base)).toEqual({ observed: "1,234.5", expected: "100 to 200" });
    expect(measured({ ...base, expected_high: null })?.expected).toBe("at least 100");
    expect(measured({ ...base, expected_low: null })?.expected).toBe("at most 200");
  });
  it("shows shares as percentages and leaves counts of labels out", () => {
    expect(
      measured({ ...base, detector: "MISSING_SPIKE", observed: 0.4, expected_low: 0, expected_high: 0.1 }),
    ).toEqual({
      observed: "40.0%",
      expected: "0.0% to 10.0%",
    });
    expect(measured({ ...base, unit: "%", observed: 0.95, expected_low: null, expected_high: 0.5 })).toEqual({
      observed: "95.0%",
      expected: "at most 50.0%",
    });
    expect(measured({ ...base, detector: "RARE_CATEGORY" })).toBeNull();
  });
});

describe("questionFor", () => {
  it("uses the names of the schema", () => {
    expect(questionFor({ ...base, group: { region: "West" } })).toBe(
      "Show the rows with the largest revenue in sales on 2025-08-14 where region is West",
    );
    expect(questionFor({ ...base, detector: "NUMERIC_OUTLIER", observed: 1 })).toBe(
      "What are the 10 lowest values of revenue in sales?",
    );
  });
  it("does not read like another scan request", () => {
    // These words send a question to the anomaly scan instead of the query pipeline.
    const route = /anomal|outlier|unusual|\bspik|\bdrops?\b|\bdropped\b|strange|abnormal|irregular/i;
    for (const detector of [
      "TIME_SERIES",
      "NUMERIC_OUTLIER",
      "GROUP_OUTLIER",
      "DUPLICATE_ROW",
      "RARE_CATEGORY",
    ] as const)
      expect(questionFor({ ...base, detector, group: { region: "West" } })).not.toMatch(route);
  });
});
