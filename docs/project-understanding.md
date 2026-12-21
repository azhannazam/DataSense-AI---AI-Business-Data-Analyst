# Project understanding

Derived from a full read of `Project_4_Technical_Specification.md` (Sections 0–19). Tags: **[C]** confirmed by the brief, **[R]** recommended by the specification, **[A]** assumption, **[Q]** open question.

## Purpose
DataSense AI lets a business user upload Excel/CSV files, ask questions in plain language, and get computed answers with charts, plus statistical anomaly detection — entirely on their own computer. [C]

Governing idea [R]: *the model writes the query; the database computes the answer; statistics find the anomalies; everything is shown.*

## What is confirmed vs recommended
- **[C]** Excel/CSV upload, natural-language questions, NL-to-SQL, data analysis, chart generation, anomaly detection; Python/Pandas/SQL; React + TypeScript, Tailwind, FastAPI, Ollama, SQLite, Docker, GitHub Actions; free, local, offline-capable; laptop and phone; real evaluation results; repository contents and the ten README sections.
- **[R]** Nearly everything else: DuckDB, the SQL guard design, chart rules, detector methods, dashboard, roles, API shapes, all of the detailed data model.

## Main features
Upload and reviewable import · column profiles and data browser · NL questions with follow-ups, clarification and refusal · verified summaries · ten chart types · eight anomaly detectors · pinned dashboard · editable SQL · history, feedback and CSV export · evaluation suites and page · users, settings and audit log.

## System architecture
Browser (laptop/phone) → frontend `:3000` → `/api` proxy → FastAPI → SQLite (metadata), DuckDB (one file per dataset), Ollama (local LLM), file system (originals, cached results).

| Side | Responsibilities |
|---|---|
| Backend | Authentication, access checks, import, profiling, schema context, NL-to-SQL, guard, execution, charts, facts, summary sentences, detectors, jobs, audit, evaluation |
| Frontend | Workflow UI only. Renders server chart specs, never computes answers |

## Pipelines
**Import.** validate and store → `PARSE_DATASET` (sniff, structure, types, preview) → `NEEDS_REVIEW` → confirm → `LOAD_DATASET` (convert, write DuckDB with `_row_id`, profile, roles) → `READY` → `ANOMALY_SCAN`.

**NL-to-SQL.** rules router → schema context → Ollama structured JSON → schema validation → **guard** → read-only execution → zero-row hint / repair (≤ 2) → chart → facts → sentences written by code, of which the model chooses up to three (the standard sentence if its choice is invalid).

**SQL security.** Six layers: prompt, guard, read-only connection, external access disabled and config locked, resource limits, per-dataset isolation. Details: [sql-safety.md](sql-safety.md).

**Anomalies.** Pure detector functions over Pandas data read by generated SQL; severity, volume control, dedupe, templated explanations. The model only maps a request to validated parameters. Details: [anomaly-detection.md](anomaly-detection.md).

## Database design
SQLite tables: users, datasets, dataset_tables, dataset_columns, sessions, questions, sql_attempts, feedback, anomaly_runs, anomalies, pins, jobs, audit_log (append-only, hash chained), eval_runs, eval_items, settings. `sql_attempts` has a CHECK that refuses an executed row unless the guard passed.

## API structure
`/api/v1`: system/auth/users/settings · datasets and import · sessions and questions (SSE) · anomalies · pins · audit and evaluation. Cookie session, `X-Requested-With` CSRF header, uniform error object, 404 for datasets the caller cannot see.

## Testing and evaluation
pytest (unit, integration, security, API) with a scripted LLM; Vitest; Playwright on desktop and phone viewports; real-model evaluation run locally, never in CI and never estimated.

## Deployment
Docker Compose (nginx frontend published on `${HOST}:3000`, backend unpublished) or native. Ollama runs on the host.

## Component dependencies
```
importer → loader → profiler → schema context → NL-to-SQL → charts → narrative
              │                        guard ───────┘ (must exist before any model SQL runs)
              └→ detectors → anomaly UI
NL-to-SQL + anomaly → evaluation → README results
```
