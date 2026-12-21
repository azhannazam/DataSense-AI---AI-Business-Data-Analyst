# DataSense AI

A local web app that answers business questions about Excel and CSV files with SQL written by a local model (Ollama). The specification is `Project_4_Technical_Specification.md`.

**Unfinished work: if `.claude/HANDOFF.md` exists, read it first. It says what is done, what is next and how to set up a new computer.** Then read `docs/implementation-progress.md`.

## Rules that must not be broken
- No SQL, from the model or a user, reaches the query engine without passing `backend/app/nl2sql/guard.py`. Never weaken the guard for convenience.
- The model never supplies a number or a sentence. Code writes summaries (`narrative/sentences.py`) and chart titles; the model only chooses.
- No paid services, cloud models, LangChain or LlamaIndex. No execution of code written by the model. No needless network requests.
- Uploaded files and imported data are never changed. Private datasets stay private.
- Never invent evaluation or test results. Say what was not run.
- Commit, push, or delete user data only when the user asks.

## Checks (from the project folder; on Linux and macOS `.venv/bin` instead of `.venv/Scripts`)
- Backend: `backend/.venv/Scripts/python -m pytest -p no:warnings tests/backend --cov=app --cov-report=json:coverage.json`, then `backend/.venv/Scripts/python scripts/check_coverage.py`
- Lint and types: `backend/.venv/Scripts/python -m ruff check backend tests evaluation scripts --config backend/pyproject.toml`; `cd backend; .venv/Scripts/python -m mypy app`
- Frontend: `cd frontend; npx prettier --check src; npx tsc -b; npx eslint src; npx vitest run`
- Browser: `cd tests/e2e; npx playwright test` (about 4 minutes, scripted model)

A changed prompt gets a new file name and version in `backend/app/prompts/__init__.py`. Design decisions are in `docs/technical-design.md` (D1 to D32).
