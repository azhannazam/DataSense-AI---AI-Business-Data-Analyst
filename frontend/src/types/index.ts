export interface User {
  id: number;
  username: string;
  display_name: string;
  role: "admin" | "analyst";
  is_active: boolean;
  last_login_at: string | null;
}

export type DatasetStatus =
  "UPLOADED" | "QUEUED" | "PARSING" | "NEEDS_REVIEW" | "LOADING" | "PROFILING" | "READY" | "FAILED" | "DELETING";

export interface DatasetSummary {
  id: number;
  name: string;
  description: string | null;
  original_filename: string;
  file_type: "XLSX" | "CSV";
  file_size_bytes: number;
  visibility: "PRIVATE" | "ALL";
  status: DatasetStatus;
  progress: number;
  table_count: number;
  total_rows: number;
  column_count: number;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  ready_at: string | null;
  is_owner: boolean;
  owner: string;
  anomaly_count: number;
  last_question: string | null;
}

export interface Health {
  status: string;
  db: string;
  ollama: string;
  model: { name: string; present: boolean; fix?: string };
  limits: { max_upload_mb: number };
}

export type DataType = "INTEGER" | "DECIMAL" | "TEXT" | "DATE" | "DATETIME" | "BOOLEAN";
export type SemanticRole = "MEASURE" | "DIMENSION" | "TIME" | "IDENTIFIER" | "TEXT";
export type Cell = string | number | boolean | null;

export interface Warning {
  code: string;
  table: string | null;
  column: string | null;
  message: string;
  count: number | null;
}

export interface TableInfo {
  id: number;
  source_name: string;
  table_name: string;
  description: string | null;
  row_count: number;
  column_count: number;
  excluded_rows: { row: number; reason: string }[];
}

export interface DatasetDetail extends DatasetSummary {
  warnings: Warning[];
  tables: TableInfo[];
}

export interface ColumnProfile {
  id: number;
  ordinal: number;
  source_name: string;
  column_name: string;
  data_type: DataType;
  semantic_role: SemanticRole;
  unit: string | null;
  description: string | null;
  null_count: number;
  distinct_count: number;
  parse_failure_count: number;
  min_value: string | null;
  max_value: string | null;
  mean: number | null;
  median: number | null;
  stddev: number | null;
  top_values: { value: Cell; count: number }[];
  histogram: { from: string | number; to: string | number; count: number }[];
}

export interface SchemaTable {
  id: number;
  source_name: string;
  table_name: string;
  description: string | null;
  row_count: number;
  excluded_columns: string[];
  columns: ColumnProfile[];
}

export interface ColumnOverride {
  data_type?: DataType;
  date_order?: "DMY" | "MDY";
  excluded?: boolean;
}

export interface TableOverride {
  header_row?: number;
  excluded?: boolean;
  columns?: Record<string, ColumnOverride>;
}

export interface ImportOptions {
  encoding?: string;
  delimiter?: string;
  date_order?: "DMY" | "MDY";
  decimal_style?: "POINT" | "COMMA";
  tables?: Record<string, TableOverride>;
}

export interface PreviewColumn {
  ordinal: number;
  source_name: string;
  column_name: string;
  inferred_type: DataType;
  data_type: DataType;
  date_order: "DMY" | "MDY";
  unit: string | null;
  excluded: boolean;
  overridden: boolean;
  parse_failures: number;
}

export interface ImportPreview {
  status: DatasetStatus;
  can_discard: boolean;
  options: ImportOptions;
  detected: {
    file_type: string;
    encoding?: string;
    delimiter?: string;
    date_order: "DMY" | "MDY";
    decimal_style: "POINT" | "COMMA";
  };
  tables: {
    source_name: string;
    table_name: string;
    header_row: number | null;
    row_count: number;
    excluded_rows: { row: number; reason: string; cells: string[] }[];
    columns: PreviewColumn[];
    preview_rows: Cell[][];
    preview_failures: [number, number][];
  }[];
  warnings: Warning[];
}

export interface GridColumn {
  name: string;
  title?: string;
  type: string;
}

export interface RowsPage {
  columns: GridColumn[];
  rows: Cell[][];
  total: number;
  page: number;
  page_size: number;
}

export type QuestionStatus = "RUNNING" | "ANSWERED" | "NEEDS_CLARIFICATION" | "REFUSED" | "FAILED" | "CANCELLED";

export interface SqlAttempt {
  attempt_no: number;
  origin: "LLM" | "LLM_REPAIR" | "USER_EDIT" | "PIN_REFRESH";
  sql: string | null;
  guard_status: "PASSED" | "REJECTED" | "NOT_APPLICABLE";
  violations: { code: string; detail: string }[];
  exec_status: "NOT_RUN" | "SUCCEEDED" | "ERROR" | "TIMEOUT";
  exec_error: string | null;
}

export type ChartType =
  "bar" | "hbar" | "grouped_bar" | "stacked_bar" | "line" | "area" | "scatter" | "histogram" | "kpi" | "none";

export type NumberStyle = "number:0" | "number:2" | "percent:1" | "percentvalue:1" | "compact";

export interface ChartAxis {
  field: string;
  title: string;
  kind: "category" | "time" | "number";
  unit?: "day" | "week" | "month" | "quarter" | "year";
  order?: string[];
  format?: NumberStyle;
}

/** Built by the backend. `data` holds exactly the points to draw. */
export interface ChartSpec {
  type: ChartType;
  title: string;
  allowed?: ChartType[];
  x?: ChartAxis;
  y?: { field: string; title: string; format: NumberStyle }[];
  series?: { field: string; title: string };
  sort?: "none" | "x_asc" | "y_desc" | "y_asc";
  data?: { columns: string[]; rows: Cell[][] };
  value?: Cell;
  label?: string | null;
  note?: string;
  annotations?: { kind: "point"; x: string; label: string }[];
  /** Expected range per period, drawn as a band behind an anomaly chart. */
  band?: { x: string; low: number; high: number }[];
  /** Scatter: points to mark, and the expected range of the y values. */
  flagged?: [number, number][];
  range?: { low: number | null; high: number | null };
  /** Bars: labels to mark. */
  highlight?: string[];
}

/** Thumbs up, thumbs down, or not rated. */
export type Rating = -1 | 0 | 1;

export interface Question {
  question_id: number;
  session_id: number;
  dataset_id: number;
  text: string;
  intent: string | null;
  status: QuestionStatus;
  answer_text: string | null;
  answer_source: "LLM_VERIFIED" | "TEMPLATE" | null;
  assumptions: string[];
  clarification_question: string | null;
  options: string[];
  refusal_reason: string | null;
  columns: GridColumn[];
  rows: Cell[][];
  rows_missing: boolean;
  row_count: number | null;
  truncated: boolean;
  chart: ChartSpec | null;
  chart_source: "LLM" | "RULES" | "USER" | "NONE" | null;
  sql: string | null;
  sql_edited: boolean;
  attempts: SqlAttempt[];
  timings: { llm_ms?: number; exec_ms?: number; narrative_ms?: number; total_ms?: number };
  model_name: string | null;
  anomaly_run_id: number | null;
  error: { code: string; message: string } | null;
  rating: Rating;
  rating_comment: string | null;
  pinned: boolean;
  created_at: string;
  /** Set from live events only. */
  stage?: string;
}

export interface SessionSummary {
  id: number;
  dataset_id: number;
  title: string;
  created_at: string;
  updated_at: string;
  question_count: number;
}

export interface Session extends SessionSummary {
  questions: Question[];
}

export interface HistoryItem {
  question_id: number;
  session_id: number;
  text: string;
  status: QuestionStatus;
  row_count: number | null;
  answer_text: string | null;
  error_message: string | null;
  rating: Rating;
  created_at: string;
}

export interface Pin {
  id: number;
  dataset_id: number;
  question_id: number;
  session_id: number;
  title: string;
  position: number;
  question: string;
  sql: string;
  created_at: string;
}

/** The pinned query, run against the data as it is now. */
export interface PinResult {
  id: number;
  columns: GridColumn[];
  rows: Cell[][];
  row_count: number;
  truncated: boolean;
  chart: ChartSpec;
  refreshed_at: string;
}

export type Detector =
  | "NUMERIC_OUTLIER"
  | "TIME_SERIES"
  | "GROUP_OUTLIER"
  | "DUPLICATE_ROW"
  | "RARE_CATEGORY"
  | "MISSING_SPIKE"
  | "INVALID_VALUE"
  | "MULTIVARIATE";
export type Severity = "HIGH" | "MEDIUM" | "LOW";
export type AnomalyStatus = "NEW" | "ACKNOWLEDGED" | "DISMISSED";

export interface Anomaly {
  id: number;
  dataset_id: number;
  table: string | null;
  detector: Detector;
  method: string;
  column: string | null;
  unit: string | null;
  group: Record<string, string> | null;
  affected_rows: number;
  row_ids: number[];
  period_start: string | null;
  period_end: string | null;
  observed: number | null;
  expected_low: number | null;
  expected_high: number | null;
  score: number;
  severity: Severity;
  explanation: string;
  status: AnomalyStatus;
  note: string | null;
  status_at: string | null;
  created_at: string;
}

export interface AnomalyDetail extends Anomaly {
  chart: ChartSpec;
  columns: GridColumn[];
  rows: Cell[][];
  row_total: number;
  is_owner: boolean;
}

export interface AnomalyList {
  items: Anomaly[];
  total: number;
  by_severity: Record<Severity, number>;
  detectors: Detector[];
  columns: string[];
}

export interface AnomalyRun {
  anomaly_run_id: number;
  trigger: "AUTO_SCAN" | "MANUAL" | "QUESTION";
  status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED";
  summary: {
    total?: number;
    new?: number;
    omitted?: number;
    notes?: { table: string; text: string }[];
    error?: string;
  } | null;
  finished_at: string | null;
}
