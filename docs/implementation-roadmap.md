# Implementation roadmap

Section 16 of the specification turned into work items. A milestone is met only when its criteria were observed, and each phase is checked by an independent QA tester whose findings are recorded in [implementation-progress.md](implementation-progress.md).

## Phase 1 — Foundation
- **Objective:** a secure skeleton that accepts uploads.
- **Features:** first-run setup, login, users, dataset list, upload.
- **Backend:** FastAPI app, config, error model, sessions, CSRF, rate limit, upload validation, audit service.
- **Frontend:** app shell, setup/login, datasets page, upload.
- **Database:** Alembic baseline with every Section 6.3 table (one schema, so later phases need no churn).
- **AI:** none; `/health` reports Ollama and model state.
- **Tests:** auth, CSRF, ownership, upload validation, audit triggers.
- **Depends on:** nothing.
- **Deliverables:** running app, CI workflow, licence, `.env.example`.
- **M1:** log in from laptop and phone viewport, upload a file, see it listed.

## Phase 2 — Import and profiling
- **Objective:** trustworthy data from messy files.
- **Features:** detection, review, override, re-import, profile, data browser.
- **Backend:** job worker, sniff/structure/types/naming/loader/profile, preview and options endpoints, SSE progress.
- **Frontend:** import review grid, overview with column profiles, data browser.
- **Database:** fills dataset_tables/columns; one DuckDB file per dataset.
- **AI:** none.
- **Tests:** Section 13.2 import list, round-trip property test, limits, recovery.
- **Depends on:** Phase 1.
- **Deliverables:** sample workbooks, fixtures.
- **M2:** samples import with totals excluded, right types, warnings visible, rows browsable.

## Phase 3 — Natural language to SQL
- **Objective:** correct, safe answers from a real local model.
- **Features:** ask, follow up, clarify, refuse, history, CSV export.
- **Backend:** guard (tests first), engine wrapper, schema context, Ollama client, service, SSE.
- **Frontend:** Ask workspace, SQL block, result table, stages, history.
- **Database:** sessions, questions, sql_attempts, feedback.
- **AI:** `nl2sql` prompt, structured output, repair loop.
- **Tests:** guard accept/reject table, defence in depth, scripted pipeline.
- **Depends on:** Phase 2.
- **Deliverables:** Ask page working against Ollama.
- **M3:** reference question matches gold with the real model; all guard tests pass.

## Phase 4 — Charts and narrative
- **Objective:** readable, verified answers.
- **Features:** ten chart types, switcher, PNG, summaries.
- **Backend:** chart spec/validate/rules/histogram; facts, numbers, templates, narrative.
- **Frontend:** ChartRenderer, switcher, phone layout.
- **Database:** chart and facts columns on questions.
- **AI:** narrative prompt and chart proposal.
- **Tests:** each rule row, number matching, wrong-number fallback.
- **Depends on:** Phase 3.
- **Deliverables:** complete answer cards.
- **M4:** every answer has a suitable chart or explicit table-only result and a verified summary.

## Phase 5 — Anomaly detection
- **Objective:** statistical findings with evidence.
- **Features:** auto/manual/NL scans, detail charts, acknowledge, dismiss.
- **Backend:** eight detectors, runner, params, explanations, endpoints.
- **Frontend:** list, filters, scan form, detail.
- **Database:** anomaly_runs, anomalies.
- **AI:** request-to-parameter mapping only.
- **Tests:** inject/clean per detector, seasonality, heavy tail, dismissal.
- **Depends on:** Phase 2 (detectors), Phase 3 (NL requests).
- **Deliverables:** injected sample data.
- **M5:** injected anomalies found; clean data gives few or none.

## Phase 6 — Dashboard, evaluation, quality
- **Objective:** measure it and harden it.
- **Features:** pins, edit-and-run, suggestions, feedback, evaluation page, audit view.
- **Backend:** pins, evaluation runners as jobs and CLI.
- **Frontend:** dashboard, evaluation, settings.
- **Database:** pins, eval_runs, eval_items.
- **AI:** ≥ 75 NL-to-SQL items, ≥ 30 safety items, ≥ 15 anomaly requests, real model.
- **Tests:** access matrix, E2E, coverage targets.
- **Depends on:** Phases 3–5.
- **Deliverables:** stored evaluation results.
- **M6:** checks green, real results stored and displayed, 0 safety violations.

## Phase 7 — Deployment and documentation
- **Objective:** anyone can run it.
- **Features:** Docker Compose, guides.
- **Backend/Frontend:** Dockerfiles, nginx with SSE buffering off.
- **Database:** migrations run at container start.
- **AI:** model pull instructions, offline check.
- **Tests:** clean install, offline, phone, performance.
- **Depends on:** all.
- **Deliverables:** README with ten sections, docs, screenshots.
- **M7:** Section 17 criteria pass, or are listed as open with the reason.
