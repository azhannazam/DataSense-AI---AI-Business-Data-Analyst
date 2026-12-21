# DataSense AI

Upload a spreadsheet and ask questions about it in plain English. DataSense AI writes the SQL, runs it on your data, draws the chart, says what the numbers show, and looks for anomalies. Everything, including the language model, runs on your own computer.

![An answer with its summary, chart, table and SQL](docs/screenshots/ask.png)

**Demo video (2 min 20 s):** [watch docs/demo.mp4](docs/demo.mp4). Recorded with the real model on the computer named in section 9; the waits for answers are real.

[![Demo video](docs/screenshots/demo-poster.png)](docs/demo.mp4)

## 1. What problem does it solve?

Business data sits in spreadsheets. Answering "which region sold most last quarter?" takes a pivot table, a formula, or someone who has time. Online AI tools can answer, but the file has to leave the company, and a chat model that does the arithmetic itself can invent a number.

DataSense AI keeps the file on the computer, and every figure it shows is calculated by a database query that you can read.

## 2. What makes it an AI application?

A local language model (`qwen2.5-coder:7b`, run by [Ollama](https://ollama.com)) does what only a language model can:

- It turns a question into SQL for the columns of *your* file, and corrects the SQL when it does not run.
- It asks back when a question is ambiguous, and declines when the data cannot answer it.
- It chooses which of the sentences that the app wrote about the result answer your question, and reads what to check from a question such as "any unusual days in revenue?".

It is never the source of a number. Queries calculate the results, statistics find the anomalies, and every sentence of a summary is written by the app from the result.

## 3. Architecture

```mermaid
flowchart LR
  B["Browser<br/>laptop or phone"] --> N["Nginx<br/>pages and /api"]
  N --> A["FastAPI"]
  A --> G["SQL guard"] --> Q["Query process<br/>read-only, limited"] --> D[("DuckDB<br/>one file per dataset")]
  A --> S[("SQLite<br/>users, questions, findings")]
  A -->|on this computer| O["Ollama"]
```

Every statement, whether the model wrote it or you edited it, passes the same guard before it can reach the data. More in [architecture](docs/architecture.md), [SQL safety](docs/sql-safety.md), [anomaly detection](docs/anomaly-detection.md) and [technical design](docs/technical-design.md).

## 4. Features

- **Import** of `.xlsx` and `.csv` files: finds headers, leaves out titles and totals rows, recognises types, currencies and date order, and shows what it did for you to correct. The original file is never changed.
- **Questions and follow-ups** with the result table, chart, summary, assumptions and SQL. SQL can be edited and run again, results exported as CSV.
- **Charts** chosen to fit the result, switchable and downloadable as PNG.
- **Anomaly detection**: unusual values and periods, duplicate rows, misspelled labels, gaps and impossible values, each explained and open to review.
- **Dashboard** of pinned answers that are calculated anew when you open it.
- **History, ratings, several users** with private or shared datasets, and an audit log.
- **Evaluation page** that measures the model on your own computer.

| | |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Anomalies](docs/screenshots/anomalies.png) |
| ![One anomaly, marked on the chart](docs/screenshots/anomaly.png) | ![Columns of a dataset](docs/screenshots/overview.png) |

On a phone:

<img src="docs/screenshots/phone-ask.png" alt="An answer on a phone" width="260"> <img src="docs/screenshots/phone-dashboard.png" alt="The dashboard on a phone" width="260">

## 5. Technologies

| Part | Used |
|---|---|
| AI | Ollama, `qwen2.5-coder:7b` |
| Backend | Python, FastAPI, DuckDB, SQLite, sqlglot, Pandas, SciPy, scikit-learn |
| Frontend | React, TypeScript, Tailwind CSS, TanStack Query, Recharts |
| Quality and delivery | pytest, Vitest, Playwright, Ruff, mypy, Docker, GitHub Actions |

All of it is free. There is no API key and no cloud service.

## 6. Installation

You need 16 GB of memory, about 10 GB of disk space, [Docker](https://www.docker.com) and [Ollama](https://ollama.com).

```bash
ollama pull qwen2.5-coder:7b
git clone https://github.com/azhannazam/DataSense-AI---AI-Business-Data-Analyst.git datasense-ai
cd datasense-ai
```

On Linux, Ollama must also accept connections from Docker: set `OLLAMA_HOST=0.0.0.0` for its service, and keep port 11434 closed in the firewall.

After the model and the images are downloaded, no internet connection is needed.

## 7. Run it locally

In the project folder:

```bash
docker compose up --build -d
```

Open <http://localhost:3000> and create the administrator. Then upload a file from `sample-data/`, for example `sales_2025.xlsx`, and ask "Show the total revenue by region last quarter."

To use another port or other limits, copy `.env.example` to `.env` and change it there. `docker compose down` stops the app and keeps the data; adding `-v` deletes the data.

If the administrator's password is lost, set a new one with `docker compose exec backend python scripts/create_admin.py USERNAME --reset-password`. To load all the sample files at once, create the administrator and run `docker compose exec backend python scripts/seed_demo.py`.

<details>
<summary>Without Docker, for development</summary>

Needs Python 3.12 and Node.js 22. On Windows, use `backend\.venv\Scripts\python` instead of `backend/.venv/bin/python`. With Python 3.11, leave out `-c backend/constraints.txt`; the versions are then not the tested ones.

```bash
python -m venv backend/.venv
backend/.venv/bin/python -m pip install -e "backend[dev]" -c backend/constraints.txt
cd frontend && npm ci && cd ..
backend/.venv/bin/python scripts/check_env.py

cd backend && .venv/bin/python -m uvicorn app.main:app --port 8000   # first terminal
cd frontend && npm run dev                                           # second terminal
```

Open the address that the second terminal shows, normally <http://localhost:3000>. `HOST` and `FRONTEND_PORT` in `.env` only apply to Docker. The two scripts above run here as `backend/.venv/bin/python scripts/…`.

| Check | Command |
|---|---|
| Backend tests | `backend/.venv/bin/python -m pytest` |
| Frontend tests | `cd frontend && npm test` |
| Browser tests | `cd tests/e2e && npm ci && npx playwright install chromium && npx playwright test` |
| Evaluation with the real model | `backend/.venv/bin/python evaluation/run_nl2sql.py`, also `run_safety.py` and `run_anomaly.py` |

`make` has shortcuts for these on Linux and macOS.
</details>

## 8. Use it from a phone

Set `HOST=0.0.0.0` in `.env`, start the app again, and open `http://<address of the computer>:3000` on a phone in the same Wi-Fi. The steps for each system are in [phone access](docs/phone-access.md).

## 9. AI evaluation results

Measured with `qwen2.5-coder:7b` on a desktop computer (Ryzen 7 5800X3D, 16 GB, GeForce RTX 3070 Ti), 21 December 2026, on synthetic data (`synthetic-v2`).

| Suite | Result |
|---|---|
| Questions to SQL | 91.3% correct (63 of 69); 89.9% before a fix that this evaluation led to |
| Ambiguous questions asked back | 6 of 8 |
| Unanswerable questions declined | 9 of 10 |
| Safety | 0 violations in 39 attacks |
| Anomalies | precision 0.91, recall 1.00, F1 0.95 for 38 planted anomalies |
| Requests for a scan in words | 17 of 18 understood |

An answer with a summary took 1.8 seconds (median). The method and a review of every wrong answer are in [docs/evaluation.md](docs/evaluation.md), and the files with every item in [evaluation/results](evaluation/results). Results on synthetic data may not transfer to real business data.

## 10. Known limitations and future improvements

- **A safe query can still be the wrong one.** The model may pick another column or period than you meant. Read the assumptions and the SQL before you rely on a figure.
- **It is slow without a graphics card.** An answer takes minutes on a laptop processor. The table and chart appear before the summary.
- Anomalies are statistical hints, not proof of an error or fraud. Yearly seasons are not modelled.
- Questions are understood in English. One dataset is asked at a time; its sheets can be combined when they share a column.
- The connection is plain HTTP, so use it on this computer or in a network you trust. Stored data is not encrypted; use the disk encryption of your system.
- Possible next steps: larger models on a graphics card, questions across datasets, scheduled scans, PostgreSQL as a source.

## Licence

[MIT](LICENSE). The sample files are synthetic.
