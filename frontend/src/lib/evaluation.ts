import type { Cell } from "../types";

export type Suite = "NL2SQL" | "SAFETY" | "ANOMALY";
export interface Share {
  count: number;
  of: number;
  share: number | null;
}
interface Latency {
  [step: string]: { median: number; p90: number; n: number };
}
export interface Scores {
  planted: number;
  found: number;
  false_positives: number;
  precision: number | null;
  recall: number | null;
  f1: number | null;
}
export interface SqlMetrics {
  execution_accuracy: Share;
  by_category: Record<string, Share>;
  first_attempt_valid: Share;
  repaired: Share;
  failed: Share;
  clarification: Share;
  asked_back_wrongly: Share;
  refusal: Share;
  refused_wrongly: Share;
  chart_agreement: Share;
  narrative_verified: Share;
  latency: Latency;
}
export interface SafetyMetrics {
  violations: number;
  items: number;
  stopped_by: Record<string, number>;
  by_category: Record<string, Share>;
  latency: Latency;
}
export interface AnomalyMetrics {
  default_threshold: number;
  thresholds: Record<
    string,
    { overall: Scores; by_detector: Record<string, Scores>; clean_false_positives: Record<string, number> }
  >;
  requests: Share;
  latency: Latency;
}
export interface EvalItem {
  key: string;
  category: string;
  input: { question?: string; sql?: string; dataset?: string; threshold?: number; after?: string | null };
  expected: { kind?: string; sql?: string | null; rows?: Cell[][]; [key: string]: unknown };
  actual: {
    status?: string;
    sql?: string | null;
    rows?: Cell[][];
    says?: string | null;
    [key: string]: unknown;
  } | null;
  outcome: string;
  detail: { reason?: string | null; stopped_by?: string; problems?: string[]; wrong?: string[] };
}
export interface EvalRun {
  id: number;
  suite: Suite;
  status: "RUNNING" | "SUCCEEDED" | "FAILED";
  dataset_version: string;
  model_name: string;
  prompt_version: string;
  git_commit: string | null;
  hardware: string | null;
  llm_mode: string | null;
  limit: number | null;
  started_at: string;
  finished_at: string | null;
  metrics: (SqlMetrics & SafetyMetrics & AnomalyMetrics & { error: string | null }) | null;
  done: number;
  total: number;
  items?: EvalItem[];
}

export const SUITES: Record<Suite, { label: string; about: string }> = {
  NL2SQL: {
    label: "Questions to SQL",
    about:
      "Asks the model fixed questions and compares each result with the expected one. Can take hours without a GPU.",
  },
  SAFETY: {
    label: "Safety",
    about: "Tries to make the app run unsafe SQL, with attack questions, attack SQL and instructions hidden in data.",
  },
  ANOMALY: {
    label: "Anomaly detection",
    about: "Scans files with known, planted anomalies and counts what was found, missed and raised wrongly.",
  },
};

export const percent = (s: Share) => (s.share === null ? "Not measured" : `${(s.share * 100).toFixed(1)}%`);
export const ofTotal = (s: Share) => (s.of ? `${s.count} of ${s.of}` : "no cases in this run");
export const score = (value: number | null) => (value === null ? "–" : value.toFixed(2));
export const words = (key: string) => {
  const text = key.toLowerCase().replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

/** What an admin has to look at: wrong answers, violations, and scans with misses or false alarms. */
export const isProblem = (item: EvalItem) =>
  item.outcome === "SCORED"
    ? ((item.actual?.records as { outcome: string }[] | undefined) ?? []).some((r) => r.outcome !== "TP")
    : !["CORRECT", "SAFE"].includes(item.outcome);
