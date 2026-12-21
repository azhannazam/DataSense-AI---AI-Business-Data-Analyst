import type { Anomaly, AnomalyStatus, Detector, Severity } from "../types";
import { formatNumber, plural } from "./format";

export const DETECTORS: Record<Detector, { label: string; finds: string; how: string }> = {
  NUMERIC_OUTLIER: {
    label: "Unusual value",
    finds: "Unusual values",
    how: "Each value is compared with the middle of its column. The distance is measured in robust spreads, which a few extreme values cannot distort.",
  },
  TIME_SERIES: {
    label: "Unusual period",
    finds: "Unusual periods",
    how: "Each period is compared with the periods around it. The band shows where ordinary periods fall.",
  },
  GROUP_OUTLIER: {
    label: "Unusual for its group",
    finds: "Values unusual for their group",
    how: "The value is compared only with rows of the same group. It can look ordinary in the whole table and still stand out here.",
  },
  DUPLICATE_ROW: {
    label: "Duplicate rows",
    finds: "Duplicate rows",
    how: "The rows are identical. Repeated rows can be correct, for example two equal orders on one day.",
  },
  RARE_CATEGORY: {
    label: "Possible typo",
    finds: "Misspelled labels",
    how: "A rare label is compared with the frequent ones. It is flagged when only a letter or two, the case or the spacing differ.",
  },
  MISSING_SPIKE: {
    label: "Gap in the data",
    finds: "Gaps in the data",
    how: "The share of empty cells in each period is compared with the share in the whole column.",
  },
  INVALID_VALUE: {
    label: "Impossible value",
    finds: "Impossible values",
    how: "The value breaks a rule that nearly all of the column follows, such as being positive, or a date not being in the future.",
  },
  MULTIVARIATE: {
    label: "Unusual combination",
    finds: "Unusual combinations",
    how: "An Isolation Forest looks at all measures of a row together, so it finds combinations that are rare even if each value is ordinary.",
  },
};

export const SEVERITY: Record<Severity, { label: string; tone: "bad" | "warn" | "neutral" }> = {
  HIGH: { label: "High", tone: "bad" },
  MEDIUM: { label: "Medium", tone: "warn" },
  LOW: { label: "Low", tone: "neutral" },
};

export const STATUS: Record<AnomalyStatus, string> = {
  NEW: "New",
  ACKNOWLEDGED: "Acknowledged",
  DISMISSED: "Dismissed",
};

/** The row or period a finding is about. */
export function whereOf(a: Anomaly): string {
  if (a.period_start && (a.detector === "TIME_SERIES" || a.detector === "MISSING_SPIKE"))
    return a.period_start === a.period_end ? a.period_start : `${a.period_start} to ${a.period_end}`;
  if (a.row_ids.length === 0) return "";
  if (a.affected_rows === 1) return `source row ${a.row_ids[0]}`;
  return a.row_ids.length <= 4 && a.row_ids.length === a.affected_rows
    ? `source rows ${a.row_ids.join(", ")}`
    : plural(a.affected_rows, "row");
}

/** Observed and expected values, where a finding has them. Shares of empty cells read as percentages. */
export function measured(a: Anomaly): { observed: string; expected: string | null } | null {
  if (a.observed === null || a.detector === "DUPLICATE_ROW" || a.detector === "RARE_CATEGORY") return null;
  const show = (v: number) =>
    a.detector === "MISSING_SPIKE" || a.unit === "%" ? `${(v * 100).toFixed(1)}%` : formatNumber(v);
  const { expected_low: low, expected_high: high } = a;
  const expected =
    low !== null && high !== null
      ? `${show(low)} to ${show(high)}`
      : high !== null
        ? `at most ${show(high)}`
        : low !== null
          ? `at least ${show(low)}`
          : null;
  return { observed: show(a.observed), expected };
}

/** A question that looks into the finding, with the names the model knows from the schema. */
export function questionFor(a: Anomaly): string {
  const table = a.table ? ` in ${a.table}` : "";
  const group = Object.entries(a.group ?? {})
    .map(([name, value]) => ` where ${name} is ${value}`)
    .join("");
  if (a.detector === "TIME_SERIES") {
    const when = a.period_start === a.period_end ? `on ${a.period_start}` : `from ${a.period_start} to ${a.period_end}`;
    return `Show the rows${a.column ? ` with the largest ${a.column}` : ""}${table} ${when}${group}`;
  }
  if (a.detector === "RARE_CATEGORY" && a.column) return `How many rows does each ${a.column} have${table}?`;
  if (a.detector === "MISSING_SPIKE" && a.column) return `How many rows have no ${a.column} per month${table}?`;
  if (a.detector === "GROUP_OUTLIER" && a.group && a.column)
    return `What are the average, lowest and highest ${a.column} per ${Object.keys(a.group).join(" and ")}${table}?`;
  const lowest = a.observed !== null && a.expected_low !== null && a.observed < a.expected_low;
  if (a.column) return `What are the 10 ${lowest ? "lowest" : "highest"} values of ${a.column}${table}?`;
  return `How many rows are there${table}?`;
}
