# On Windows without make, run the commands directly; README.md lists them.
ifeq ($(OS),Windows_NT)
PY := backend/.venv/Scripts/python.exe
else
PY := backend/.venv/bin/python
endif

.PHONY: install backend frontend test lint e2e eval samples up down

install:
	python3 -m venv backend/.venv
	$(PY) -m pip install -e "backend[dev]"
	cd frontend && npm ci
	cd tests/e2e && npm ci && npx playwright install chromium

backend:
	cd backend && ../$(PY) -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

frontend:
	cd frontend && npm run dev

test:
	$(PY) -m pytest --cov=app --cov-report=term-missing:skip-covered
	cd frontend && npm test

lint:
	$(PY) -m ruff check backend tests evaluation scripts --config backend/pyproject.toml
	cd backend && ../$(PY) -m mypy app
	cd frontend && npm run lint && npm run typecheck

e2e:
	cd tests/e2e && npx playwright test

samples:
	$(PY) evaluation/generate_datasets.py

eval:
	$(PY) evaluation/run_anomaly.py
	$(PY) evaluation/run_safety.py
	$(PY) evaluation/run_nl2sql.py

up:
	docker compose up --build -d

down:
	docker compose down
