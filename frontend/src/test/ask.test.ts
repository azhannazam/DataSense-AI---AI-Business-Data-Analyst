import { describe, expect, it } from "vitest";

import { takeEvents } from "../api/stream";
import { changesFor } from "../hooks/useSession";
import { compareCells } from "../lib/sort";
import { tokens } from "../lib/sql";

describe("takeEvents", () => {
  it("returns complete events and keeps the unfinished rest", () => {
    const { events, rest } = takeEvents('event: a\ndata: {"x":1}\n\n: keep-alive\n\nevent: b\ndata: {"y"');
    expect(events).toEqual([{ event: "a", data: { x: 1 } }]);
    expect(rest).toBe('event: b\ndata: {"y"');
    expect(takeEvents(rest + ':"\\n\\n"}\n\n').events).toEqual([{ event: "b", data: { y: "\n\n" } }]);
  });
});

describe("changesFor", () => {
  it("maps live events to question fields", () => {
    expect(changesFor({ event: "stage", data: { stage: "EXECUTING" } })).toEqual({ stage: "EXECUTING" });
    expect(changesFor({ event: "error", data: { code: "X", message: "m" } })).toMatchObject({
      status: "FAILED",
      error: { code: "X", message: "m" },
    });
  });
});

describe("compareCells", () => {
  it("compares decimals sent as text as numbers and keeps empty cells last", () => {
    const sort = (sign: 1 | -1) => ["10.00", null, "9.50", "-1.00"].sort((a, b) => compareCells(a, b, "DECIMAL", sign));
    expect(sort(1)).toEqual(["-1.00", "9.50", "10.00", null]);
    expect(sort(-1)).toEqual(["10.00", "9.50", "-1.00", null]);
  });
});

describe("tokens", () => {
  it("keeps the text unchanged and recognises strings", () => {
    const sql = "SELECT \"order\", 'it''s from' AS x FROM sales -- note\nLIMIT 5";
    const parts = tokens(sql);
    expect(parts.map((t) => t.text).join("")).toBe(sql);
    expect(parts.filter((t) => t.kind === "keyword").map((t) => t.text)).toEqual(["SELECT", "AS", "FROM", "LIMIT"]);
    expect(parts.find((t) => t.kind === "string")?.text).toBe("'it''s from'");
  });
});
