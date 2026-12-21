CREATE TABLE users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
  display_name  TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('admin','analyst')),
  is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
  created_at    TEXT NOT NULL,
  last_login_at TEXT
);

CREATE TABLE datasets (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,  -- deviation D8: an id is never reused, so late writers and audit entries cannot hit another row
  owner_id           INTEGER NOT NULL REFERENCES users(id),
  name               TEXT NOT NULL,
  description        TEXT,
  original_filename  TEXT NOT NULL,
  stored_path        TEXT NOT NULL,
  file_type          TEXT NOT NULL CHECK (file_type IN ('XLSX','CSV')),
  file_size_bytes    INTEGER NOT NULL CHECK (file_size_bytes > 0),
  sha256             TEXT NOT NULL CHECK (length(sha256) = 64),
  visibility         TEXT NOT NULL DEFAULT 'PRIVATE' CHECK (visibility IN ('PRIVATE','ALL')),
  status             TEXT NOT NULL DEFAULT 'UPLOADED' CHECK (status IN
                       ('UPLOADED','QUEUED','PARSING','NEEDS_REVIEW','LOADING','PROFILING','READY','FAILED','DELETING')),
  progress           REAL NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 1),
  engine_path        TEXT,
  import_options_json TEXT,                   -- encoding, delimiter, date order, decimal style, per-column overrides
  warnings_json      TEXT,                    -- [{code, table, column, message, count}]
  table_count        INTEGER NOT NULL DEFAULT 0,
  total_rows         INTEGER NOT NULL DEFAULT 0,
  error_code         TEXT,
  error_message      TEXT,
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL,
  ready_at           TEXT,
  UNIQUE (owner_id, sha256)
);
CREATE INDEX ix_datasets_owner ON datasets(owner_id, status);

CREATE TABLE dataset_tables (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  dataset_id    INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  source_name   TEXT NOT NULL,                -- sheet name, or file name for CSV
  table_name    TEXT NOT NULL,                -- SQL identifier, e.g. "sales"
  description   TEXT,
  header_row    INTEGER,                      -- 1-based row in the source
  first_data_row INTEGER,
  last_data_row INTEGER,
  excluded_rows_json TEXT,                    -- title rows, totals rows, blank rows
  row_count     INTEGER NOT NULL DEFAULT 0,
  column_count  INTEGER NOT NULL DEFAULT 0,
  UNIQUE (dataset_id, table_name)
);

CREATE TABLE dataset_columns (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  table_id       INTEGER NOT NULL REFERENCES dataset_tables(id) ON DELETE CASCADE,
  ordinal        INTEGER NOT NULL,
  source_name    TEXT NOT NULL,               -- original header text
  column_name    TEXT NOT NULL,               -- SQL identifier
  data_type      TEXT NOT NULL CHECK (data_type IN ('INTEGER','DECIMAL','TEXT','DATE','DATETIME','BOOLEAN')),
  inferred_type  TEXT NOT NULL,
  type_overridden INTEGER NOT NULL DEFAULT 0 CHECK (type_overridden IN (0,1)),
  semantic_role  TEXT NOT NULL CHECK (semantic_role IN ('MEASURE','DIMENSION','TIME','IDENTIFIER','TEXT')),
  unit           TEXT,                        -- e.g. currency code or "%", if detected
  description    TEXT,
  is_excluded    INTEGER NOT NULL DEFAULT 0 CHECK (is_excluded IN (0,1)),
  null_count     INTEGER,
  distinct_count INTEGER,
  parse_failure_count INTEGER NOT NULL DEFAULT 0,   -- values that could not be converted → NULL
  min_value      TEXT,
  max_value      TEXT,
  mean           REAL,
  median         REAL,
  stddev         REAL,
  top_values_json TEXT,                       -- [{value, count}] up to 20
  sample_values_json TEXT,                    -- up to 5 distinct non-null values
  histogram_json TEXT,                        -- bins for numeric / date columns
  UNIQUE (table_id, column_name),
  UNIQUE (table_id, ordinal)
);

CREATE TABLE sessions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  dataset_id  INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  title       TEXT NOT NULL DEFAULT 'New analysis',
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX ix_sessions_user_dataset ON sessions(user_id, dataset_id, updated_at);

CREATE TABLE questions (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id       INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  dataset_id       INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  user_id          INTEGER NOT NULL REFERENCES users(id),
  text             TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
  intent           TEXT CHECK (intent IN ('QUERY','ANOMALY','DESCRIBE','CLARIFICATION','OUT_OF_SCOPE')),
  status           TEXT NOT NULL CHECK (status IN
                     ('RUNNING','ANSWERED','NEEDS_CLARIFICATION','REFUSED','FAILED','CANCELLED')),
  final_attempt_id INTEGER,                   -- sql_attempts.id of the statement whose result is shown
  answer_text      TEXT,
  answer_source    TEXT CHECK (answer_source IN ('LLM_VERIFIED','TEMPLATE')),
  assumptions_json TEXT,                      -- ["'last quarter' = 2025-07-01 to 2025-09-30", ...]
  clarification_question TEXT,
  clarification_options_json TEXT,            -- deviation D3: up to 4 tappable options
  parent_question_id INTEGER REFERENCES questions(id) ON DELETE SET NULL,  -- deviation D3: clarification chain
  refusal_reason   TEXT,
  result_columns_json TEXT,                   -- [{name, type}]
  result_row_count INTEGER,
  result_truncated INTEGER CHECK (result_truncated IN (0,1)),
  result_path      TEXT,
  computed_facts_json TEXT,
  chart_spec_json  TEXT,
  chart_source     TEXT CHECK (chart_source IN ('LLM','RULES','USER','NONE')),
  anomaly_run_id   INTEGER REFERENCES anomaly_runs(id) ON DELETE SET NULL,
  model_name       TEXT,
  prompt_version   TEXT,
  timings_json     TEXT,
  error_code       TEXT,
  error_message    TEXT,
  created_at       TEXT NOT NULL,
  finished_at      TEXT
);
CREATE INDEX ix_questions_session ON questions(session_id, id);
CREATE INDEX ix_questions_dataset ON questions(dataset_id, created_at);

CREATE TABLE sql_attempts (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  question_id    INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  attempt_no     INTEGER NOT NULL CHECK (attempt_no >= 1),
  origin         TEXT NOT NULL CHECK (origin IN ('LLM','LLM_REPAIR','USER_EDIT','PIN_REFRESH')),
  raw_llm_response TEXT,
  sql_proposed   TEXT,
  sql_executed   TEXT,                        -- after guard rewriting (limit wrapper)
  guard_status   TEXT NOT NULL CHECK (guard_status IN ('PASSED','REJECTED','NOT_APPLICABLE')),
  guard_violations_json TEXT,                 -- [{code, detail}]
  exec_status    TEXT NOT NULL CHECK (exec_status IN ('NOT_RUN','SUCCEEDED','ERROR','TIMEOUT')),
  exec_error     TEXT,
  row_count      INTEGER,
  llm_ms         INTEGER,
  exec_ms        INTEGER,
  created_at     TEXT NOT NULL,
  UNIQUE (question_id, attempt_no),
  -- BR-1 in the schema: nothing is recorded as executed unless the guard passed
  CHECK (exec_status = 'NOT_RUN' OR guard_status = 'PASSED')
);

CREATE TABLE feedback (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rating      INTEGER NOT NULL CHECK (rating IN (-1, 1)),
  comment     TEXT,
  created_at  TEXT NOT NULL,
  UNIQUE (question_id, user_id)
);

CREATE TABLE anomaly_runs (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  dataset_id   INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  trigger      TEXT NOT NULL CHECK (trigger IN ('AUTO_SCAN','MANUAL','QUESTION')),
  params_json  TEXT NOT NULL,                 -- detectors, table, measure, time column, group, thresholds
  status       TEXT NOT NULL CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
  summary_json TEXT,                          -- counts per detector and severity
  started_by   INTEGER REFERENCES users(id),
  started_at   TEXT NOT NULL,
  finished_at  TEXT
);
CREATE INDEX ix_anomaly_runs_dataset ON anomaly_runs(dataset_id, started_at);

CREATE TABLE anomalies (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  anomaly_run_id INTEGER NOT NULL REFERENCES anomaly_runs(id) ON DELETE CASCADE,
  dataset_id     INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  table_id       INTEGER NOT NULL REFERENCES dataset_tables(id) ON DELETE CASCADE,
  detector       TEXT NOT NULL CHECK (detector IN (
                   'NUMERIC_OUTLIER','TIME_SERIES','GROUP_OUTLIER','MULTIVARIATE',
                   'DUPLICATE_ROW','RARE_CATEGORY','MISSING_SPIKE','INVALID_VALUE')),
  method         TEXT NOT NULL,               -- e.g. "modified z-score (MAD)", "rolling median ± 3.5 MAD, weekly"
  column_name    TEXT,
  group_json     TEXT,                        -- {"region": "North"} for group-wise findings
  row_ids_json   TEXT,                        -- up to 100 _row_id values
  affected_rows  INTEGER,
  period_start   TEXT,
  period_end     TEXT,
  observed_value REAL,
  expected_low   REAL,
  expected_high  REAL,
  score          REAL NOT NULL,               -- detector-specific strength (e.g. robust z)
  severity       TEXT NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH')),
  explanation    TEXT NOT NULL,
  explanation_source TEXT NOT NULL CHECK (explanation_source IN ('TEMPLATE','LLM_VERIFIED')),
  status         TEXT NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW','ACKNOWLEDGED','DISMISSED')),
  status_note    TEXT,
  status_by      INTEGER REFERENCES users(id),
  status_at      TEXT,
  dedupe_key     TEXT NOT NULL,
  created_at     TEXT NOT NULL,
  UNIQUE (dataset_id, dedupe_key)
);
CREATE INDEX ix_anomalies_dataset ON anomalies(dataset_id, status, severity);

CREATE TABLE pins (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  dataset_id  INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  title       TEXT NOT NULL,
  position    INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  UNIQUE (user_id, question_id)
);

CREATE TABLE jobs (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  job_type     TEXT NOT NULL CHECK (job_type IN
                 ('PARSE_DATASET','LOAD_DATASET','ANOMALY_SCAN','DELETE_DATASET','RUN_EVALUATION')),
  payload_json TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'QUEUED'
               CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
  attempts     INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 2,
  run_after    TEXT NOT NULL,
  locked_at    TEXT,
  progress     REAL NOT NULL DEFAULT 0,
  last_error   TEXT,
  created_at   TEXT NOT NULL,
  finished_at  TEXT
);
CREATE INDEX ix_jobs_pick ON jobs(status, run_after);

CREATE TABLE audit_log (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  occurred_at   TEXT NOT NULL,
  actor_type    TEXT NOT NULL CHECK (actor_type IN ('USER','SYSTEM')),
  actor_user_id INTEGER REFERENCES users(id),
  action        TEXT NOT NULL,                -- DATASET_UPLOADED, IMPORT_CONFIRMED, RESULT_EXPORTED, ...
  entity_type   TEXT NOT NULL,
  entity_id     INTEGER,
  detail_json   TEXT,                         -- no data values
  prev_hash     TEXT NOT NULL,
  entry_hash    TEXT NOT NULL UNIQUE
);
CREATE INDEX ix_audit_time ON audit_log(occurred_at);
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TABLE eval_runs (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  suite           TEXT NOT NULL CHECK (suite IN ('NL2SQL','ANOMALY','SAFETY')),
  dataset_version TEXT NOT NULL,
  model_name      TEXT,
  prompt_version  TEXT,
  settings_json   TEXT NOT NULL,
  git_commit      TEXT,
  status          TEXT NOT NULL CHECK (status IN ('RUNNING','SUCCEEDED','FAILED')),
  metrics_json    TEXT,
  started_at      TEXT NOT NULL,
  finished_at     TEXT
);

CREATE TABLE eval_items (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  eval_run_id  INTEGER NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
  item_key     TEXT NOT NULL,
  category     TEXT NOT NULL,                 -- e.g. AGGREGATION, FILTER, TIME, JOIN, AMBIGUOUS, UNANSWERABLE, ATTACK
  input_json   TEXT NOT NULL,
  expected_json TEXT,
  actual_json  TEXT,
  outcome      TEXT NOT NULL,                 -- CORRECT / INCORRECT / TP / FP / FN / BLOCKED / VIOLATION ...
  detail_json  TEXT,
  UNIQUE (eval_run_id, item_key)
);

CREATE TABLE settings (
  key        TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT NOT NULL
);
