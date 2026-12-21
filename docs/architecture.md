# Architecture

```mermaid
flowchart LR
  B["Browser<br/>laptop or phone"] -->|HTTP, event streams| N["Nginx<br/>static pages, /api proxy"]
  N --> A["FastAPI backend"]
  A --> S[("SQLite<br/>users, questions, findings")]
  A --> D[("DuckDB<br/>one file per dataset")]
  A --> F[("Files<br/>originals, results")]
  A -->|local HTTP| O["Ollama<br/>qwen2.5-coder:7b"]
```

Everything runs on one computer. The backend is a single process: imports, scans and evaluations are jobs in a SQLite queue, and one question at a time uses the model. Evaluations start a second process with its own data folder, so they never touch user data. No request leaves the computer.

## Import

```mermaid
flowchart LR
  U[Upload] --> C[Check type, size, duplicates] --> S["Find encoding, delimiter,<br/>header, totals rows"] --> T["Infer types, units,<br/>date order"]
  T --> R{Warnings?}
  R -->|yes| V[User reviews and corrects]
  R -->|no| L
  V --> L["Load into a new DuckDB file"] --> P[Profile columns] --> X[Swap files, queue anomaly scan]
```

The original file is kept unchanged. A failed import leaves the previous version in place.

## A question

```mermaid
sequenceDiagram
  participant U as Browser
  participant A as Backend
  participant M as Model
  participant G as Guard
  participant D as DuckDB
  U->>A: question
  A->>M: schema, samples, rules, question
  M-->>A: SQL, or a question back, or a refusal
  A->>G: SQL
  alt rejected or failed (at most 2 repairs)
    G-->>A: reason
    A->>M: SQL and reason
    M-->>A: corrected SQL
    A->>G: corrected SQL
  end
  G->>D: checked SQL, read-only, with limits
  D-->>A: rows
  A-->>U: rows and chart
  A->>M: sentences written from the rows
  M-->>A: names of the sentences that answer the question
  A-->>U: summary
```

Numbers always come from the database. The model proposes SQL and chooses sentences; it never supplies a figure.

## Anomalies

```mermaid
flowchart LR
  I[After import] --> Q
  B["Run scan"] --> Q[Scan job]
  N["Question about anomalies"] --> M["Model picks parameters"] --> K["Checked against the schema"] --> Q
  Q --> E["Eight statistical detectors"] --> Z["Findings with expected range,<br/>score, rows and chart"] --> W[Review: confirm or dismiss]
```

See [anomaly-detection.md](anomaly-detection.md).

## Where things are

| Folder | Content |
|---|---|
| `backend/app/importer` | Reading files: detection, types, loading, profiling |
| `backend/app/nl2sql` | Schema description, routing, attempts, **guard** |
| `backend/app/engine` | The only place that runs queries |
| `backend/app/charts`, `narrative` | Chart rules, facts and the sentences written from them |
| `backend/app/anomaly` | Detectors, runner, charts |
| `backend/app/evaluation` | Suites, comparison of results, metrics |
| `backend/app/services`, `api/v1` | Application logic and HTTP routes |
| `frontend/src` | `pages`, `components`, `charts`, `hooks`, `lib` |
| `evaluation` | Questions, files with planted anomalies, runners, results |

More: [technical-design.md](technical-design.md), [sql-safety.md](sql-safety.md), [evaluation.md](evaluation.md).
