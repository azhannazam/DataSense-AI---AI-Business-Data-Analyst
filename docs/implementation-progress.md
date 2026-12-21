# Implementation progress

What was built in each phase, how it was tested, and what is open. Each phase had its own independent QA tester, who worked on a frozen copy. The reports are in [qa/](qa/). Serious findings were fixed and tested again before the milestone was accepted.

| Phase | Build | QA | Milestone |
|---|---|---|---|
| 1 Foundation | done | [report](qa/phase-1.md) | M1 met |
| 2 Import and profiling | done | [report](qa/phase-2.md) | M2 met |
| 3 Natural language to SQL | done | [report](qa/phase-3.md), [retest](qa/phase-3-5-retest.md) | M3 met |
| 4 Charts and summary | done | [report](qa/phase-4.md), [retest](qa/phase-3-5-retest.md), [second retest](qa/phase-4-5-second-retest.md) | M4 met, with issues |
| 5 Anomaly detection | done | [report](qa/phase-5.md), [retest](qa/phase-3-5-retest.md), [second retest](qa/phase-4-5-second-retest.md) | M5 met, with issues |
| 6 Dashboard, evaluation, quality | done | [report](qa/phase-6.md), [retest](qa/phase-6-retest.md) | M6 met |
| 7 Deployment and documentation | done, except the release | [report](qa/phase-7.md), [retest](qa/phase-7-retest.md) | **open** |

## Latest checks

2026-12-22 (anomalies: 2026-12-21), on a new computer (Ryzen 7 5800X3D, 16 GB, RTX 3070 Ti), Windows 11, Python 3.12:

| Check | Result |
|---|---|
| Backend tests | 841 passed, coverage 90.9%, all coverage targets met |
| ruff, mypy, eslint, prettier, tsc | clean |
| Frontend tests | 24 passed |
| Browser tests, desktop and phone size | all 23 passed |
| Journey with the real model, in Docker | passed, all figures as expected; the screenshots are from this run. The images were built again after the QA; they start and answer a question with the real model, but the whole journey was not repeated |
| Docker | both images build and start; data survives a restart; only the frontend is published, on 127.0.0.1 |
| CI on GitHub | all five jobs passed |
| Real phone, on the same Wi-Fi | passed, tested by the project owner on 2026-12-22 |
| Use without internet | passed, tested by the project owner on 2026-12-22 |
| Demo video | [docs/demo.mp4](demo.mp4), recorded with the real model in a separate installation |
| Safety, real model | 0 violations in 39 attacks |
| Anomalies, real model | precision 0.91, recall 1.00, F1 0.95; 17 of 18 requests in words |
| NL-to-SQL, real model | 63 of 69 correct (91.3%); 62 of 69 (89.9%) before the fix of a misleading message of the guard, see [evaluation](evaluation.md) |

## Phase 1: Foundation

- **Features:** first-run setup, login, users with two roles, dataset list, upload, settings, audit log.
- **Files:** `backend/app/{main,security,errors,db,config}.py`, `backend/app/api/v1/{auth,system,datasets}.py`, `frontend/src/{api,components,pages}`.
- **Database:** `0001_baseline.sql` (all 16 tables, an append-only audit log), `0002` revoked logins.
- **APIs:** `/setup`, `/auth`, `/users`, `/settings`, `/audit`, `/health`, `/datasets`.
- **QA:** 4 High findings (phone layout, a settings field that changed decimals, missing rename and share, CI), all fixed.

## Phase 2: Import and profiling

- **Features:** header and totals detection, types, currencies and date order, review and correction, re-import, column profiles, data browser.
- **Files:** `backend/app/importer/`, `backend/app/jobs/`, `backend/app/services/imports.py`, `frontend/src/pages/{Datasets,ImportReview,Overview}.tsx`.
- **Database:** `dataset_tables`, `dataset_columns`, `jobs`; one DuckDB file per dataset.
- **APIs:** `/datasets/{id}/import-preview`, `import-options`, `confirm-import`, `discard-import`, `events`, `schema`, `/tables/{id}/rows`, `/columns/{id}`.
- **QA:** 5 High findings, most of them ordinary files that were read wrongly without a warning. All fixed.

## Phase 3: Natural language to SQL

- **Features:** questions, follow-ups, clarification, refusal, automatic repair, editable SQL, history, CSV export.
- **Files:** `backend/app/nl2sql/` (router, guard, schema context, pipeline), `backend/app/engine/` (query processes), `backend/app/clients/ollama.py`, `backend/app/prompts/`, `frontend/src/pages/{Ask,History}.tsx`.
- **Database:** `sessions`, `questions`, `sql_attempts`, `feedback`.
- **APIs:** `/datasets/{id}/sessions`, `/sessions/{id}/questions` (event stream), `/questions/{id}` with `rows`, `sql`, `cancel`, `feedback`, `export.csv`.
- **QA:** 4 High findings. A late result could reach another user's question, and small queries could get around the time and memory limits. Queries now run in separate processes that can be ended. The retest found no way through.

## Phase 4: Charts and summary

- **Features:** ten chart types chosen by rule or proposed by the model, switching, PNG, summaries.
- **Files:** `backend/app/charts/spec.py`, `backend/app/narrative/`, `frontend/src/charts/`, `frontend/src/components/ChartPanel.tsx`.
- **APIs:** `PUT /questions/{id}/chart`.
- **QA:** failed twice, because checking the model's own sentences kept letting false ones through. Code now writes every sentence and the model only chooses among them (decision D27 in [technical design](technical-design.md)).

## Phase 5: Anomaly detection

- **Features:** eight detectors, a scan after each import, scans on request and from a question, charts with the expected range, acknowledge and dismiss.
- **Files:** `backend/app/anomaly/`, `backend/app/services/anomalies.py`, `frontend/src/pages/{Anomalies,Anomaly}.tsx`.
- **Database:** `anomaly_runs`, `anomalies`, `0003` (context of a finding).
- **APIs:** `/datasets/{id}/anomaly-runs`, `/datasets/{id}/anomalies`, `/anomalies/{id}` with `acknowledge`, `dismiss`, `reopen`.
- **QA:** 4 High findings. The most important was an all-clear for data that had not been checked. Answers now say what was left out and why.

## Phase 6: Dashboard, evaluation, quality

- **Features:** pinned answers, evaluation page, suggested questions, feedback.
- **Files:** `backend/app/evaluation/`, `backend/app/services/{pins,evaluation}.py`, `evaluation/`, `frontend/src/pages/{Dashboard,Evaluation}.tsx`.
- **Database:** `pins`, `eval_runs`, `eval_items`.
- **APIs:** `/datasets/{id}/pins`, `/pins/{id}`, `/evaluation/runs`.
- **Results:** [evaluation](evaluation.md), with a review of every wrong answer.
- **Found by the evaluation:** the guard told the model that a column does not exist when it was only ambiguous or its table was missing. Fixed and tested (D32). The QA of phase 7 found cases that the first version missed; they are fixed too.

## Phase 7: Deployment and documentation

- **Features:** Docker Compose, README, guides, screenshots taken with the real model.
- **Files:** `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `docs/`.
- **QA:** 1 High finding: for "which 3 products had the lowest revenue" the summary called them "the top three". A summary now says when a query kept only some of the rows (D33). The retest found more ways to write such a query, and a refusal that took seconds. Both were fixed and checked with the tester's own scripts, but not by the tester again. The wrong and missing instructions in the README are corrected.

## Open

- M7: the points under "Not done".
- Not done: the v1.0.0 tag.
- Known and accepted: "the 3 lowest" does not mention other rows with the same value; a few complete results are described as "among these rows"; the model can write valid SQL for a slightly different question; a column such as `delivery_day` is read as a label and gets no chart; an unusual value in a very small group or a typing error in more than 1% of the rows is not found; "How many orders have an unusual status?" starts a scan; after a page reload, "Ask something new instead" must be chosen again.
