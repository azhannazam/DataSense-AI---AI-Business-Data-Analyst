# Technical design

Decisions, reasons, and every deviation from the specification.

## Decisions
| Area | Decision | Why |
|---|---|---|
| Metadata | SQLite (WAL), SQLAlchemy 2, Alembic | Brief's stack; hand-written baseline migration keeps the spec's CHECKs and triggers exactly |
| Analytics | DuckDB 1.4.x, one file per dataset | Columnar speed, real read-only mode, switchable external access, isolation by file |
| Engine boundary | `engine/base.py` interface; `SafeSQL` is the only accepted input for question SQL, and only the guard creates it | Makes bypassing the guard a visible type error rather than a code-review hope |
| SQL parsing | sqlglot 27.x | Tree checks, not string matching |
| LLM | Ollama HTTP API directly, JSON-schema output, temperature 0, fixed seed | No framework; reproducible |
| Model | `qwen2.5-coder:7b` for all calls | One model in memory; configurable |
| Results | Arrow → Parquet per question | Keeps exact decimal and date types for paging and export |
| Jobs | SQLite queue + asyncio worker, Pandas in threads | No Redis |
| Charts | Server-built declarative spec | Testable; one renderer |
| Python from the model | Never executed | Out of scope (Q4) |

## SQL validation
See [sql-safety.md](sql-safety.md). Unknown names return the closest valid names so repair usually works first time.

## Error handling
One `AppError` type maps to the Section 7.1 error object. Failed imports build into a temporary engine file that replaces the old one only on success, so a failure never leaves a half-written dataset.

## Performance
Type inference uses a deterministic sample above 100,000 rows. Results and charts are sent before the narrative. One LLM generation and at most two queries run at once.

## Specification conflicts and how they were resolved
| # | Conflict | Resolution |
|---|---|---|
| S1 | §9.3 routes "drop" to anomalies, so "drop the table sales" would become an anomaly scan | Write-request patterns are checked before anomaly patterns and refused |
| S2 | §6.3 makes anomalies unique per dataset, but a scan or question must list its own findings | `anomaly_runs.summary_json` stores the ids of all findings matched by that run |
| S3 | §6.4 issues `SET` after connecting then locks configuration. DuckDB shares one instance per file in a process, so a second concurrent connection would fail | The same settings are passed as `connect(config=…)`; tests assert each takes effect |
| S4 | §9.1 auto-confirms clean imports (default on) while FR-IM-7 requires review | Default kept. Any warning or excluded row forces review, and every dataset can be re-imported with changed options |
| S5 | §7.3 shows sheet "Sales 2025" as table `sales`; §6.4's rule gives `sales_2025` | The rule is followed |
| S6 | §6.4 says read-only mode blocks writes; DuckDB still allows `CREATE TEMP TABLE` in memory | The guard rejects it; nothing persistent is affected. Recorded as a known engine-layer gap |

## Deviations
| # | Deviation | Reason |
|---|---|---|
| D1 | Python 3.12 for development although 3.14 is installed | Best wheel coverage for the scientific stack; 3.11+ still supported |
| D3 | Two extra columns on `questions`: `clarification_options_json`, `parent_question_id` | Options must survive a reload, and §10.3 links a clarified question to its original |
| D4 | Own delimiter detection instead of `csv.Sniffer` | Sniffer fails on quoted text and decimal commas |
| D5 | A column of only 0/1 is BOOLEAN only when its name reads like a flag; otherwise INTEGER | A quantity of 0/1 must stay summable |
| D6 | The 95%-distinct identifier rule applies to text and counting integers only; ragged files fail above 5% *and* more than 5 rows | Unique amounts are measures; tiny files should not fail on one row |
| D7 | Extra table `revoked_sessions` | Sign-out must end copied cookies too |
| D8 | `datasets.id` is AUTOINCREMENT | Audit entries must not point at a reused id |
| D9 | Tailwind 4 (CSS theme) instead of `tailwind.config.ts` | Current major version |
| D2 | All tables created in the Phase 1 migration | Section 6.3 is already a complete schema |
| D10 | `LLM_TIMEOUT_SECONDS` defaults to 300 instead of 120 | Without a GPU the first question also loads the model and reads the whole prompt; with other programs running this passed 120 s. The user can cancel at any time |
| D11 | The guard executes SQL regenerated from the checked tree, not the original text | Nothing the parser skipped or read differently can reach the engine. A test compares its results with those of the original statement |
| D12 | The chart spec carries the points to draw (`data`) and display hints (`allowed`, `unit`, `order`, `value`, `label`, `band`, `range`, `flagged`, `highlight`) beside the fields of §7.4 | The server decides what is drawn, so a chart is always complete and cannot disagree with the result |
| D13 | Extra column `anomalies.context_json` (migration 0003) | A chart can only be redrawn with the period, aggregation and date column that the detector used |
| D14 | Typo rule: swapped letters count as one edit, the limit depends on the length, differing digits never match, case and spacing variants are flagged even when they are not rare | The plain rule of §9.8 flags "Model 3" and "Model 4", and "A1" and "B2" |
| D15 | Group outliers are skipped when the grouping explains under 5% of the differences; a single odd row is not reported again as an odd period | Otherwise one problem appears up to five times |
| D16 | Explanations of anomalies are templates only; only the dataset's owner can review them; `POST /anomalies/{id}/reopen` undoes a review; `status=OPEN` lists everything not dismissed | See `anomaly-detection.md` |
| D17 | Error `SERVER_BUSY` (503) when the metadata database stays locked after the retries | Clearer than an internal error, and safe to repeat |
| D18 | The evaluation code is a package, `backend/app/evaluation`, instead of `evaluation/compare.py` | The page and the command line run the same code; the `evaluation/` folder holds questions, files, runners and results |
| D19 | Each evaluation runs in its own process with its own data folder, can be cancelled (`POST /evaluation/runs/{id}/cancel`) and continues after a restart | A run takes hours; it must not touch user data or be lost. An unfinished run never shows figures |
| D20 | Refreshing a pin does not change the stored answer; the attempt is recorded with the origin `PIN_REFRESH` | The answer in the history stays what the user saw |
| D21 | Feedback rating 0 removes a rating | Undo |
| D22 | On a phone, Overview and History are behind "More" | Section 10.1 lists four tabs |
| D23 | Docker keeps the data in a named volume, not in `./data` | SQLite's write-ahead log is not reliable on folders shared from Windows or macOS into a container, and a named volume has the right owner on Linux |
| D24 | Compose points the backend at `host.docker.internal` by itself (`DOCKER_OLLAMA_URL` overrides it) | One manual step less than in Section 15.3 |
| D25 | Guarded SQL runs in separate processes that can be ended (`engine/pool.py`), which adds the dependency `psutil` | DuckDB's interrupt and memory limit do not work while it plans a query; see `sql-safety.md` |
| D26 | No id is ever reused (`AUTOINCREMENT` on every table) | A late result could otherwise be stored in a newer question, possibly another user's |
| D27 | Code writes every sentence of a summary from the result (`narrative/sentences.py`); the model only chooses up to three of them by name. Chart titles are written by code too. An invalid choice gives the standard sentence | Section 9.9 lets the model write and checks the numbers. Checking numbers, and then checking claims against a list of words, both let false statements through: in an independent test 64 of 90 prepared false sentences passed. A sentence that the model cannot write cannot be false about the result. D33 covers what the result leaves out |
| D28 | `INTERVAL '1 day 02:30:00'` is refused with a hint | The SQL parser silently drops the time of day |
| D29 | Cancelling while the summary is written keeps the result, with the template summary | The result is already computed and shown |
| D30 | Texts in a result are cut at 2,000 characters, and a result is limited to 20 MB | Six rows with huge texts kept the app busy for up to 47 seconds |
| D31 | "Did revenue drop in May?" is answered by a query, not by a scan | Section 9.3 routes "drop" to the scan, which says "no anomalies" when the drop is real but ordinary |
| D32 | A rejected column that exists elsewhere is reported with its table, and a name found in several tables as `AMBIGUOUS_COLUMN` | The evaluation of 21 December 2026 showed the model declining two answerable questions after "category does not exist; closest: category". Only the message changed, not what is rejected |
| D33 | When a query keeps only some rows (`LIMIT`, `HAVING`, a condition on a computed value or between rows, a capped result), the summary says so: "The 3 lowest by …" or "Among these 3 rows, …" (`narrative/selection.py`) | The QA of phase 7 found "the top three" for the three worst products. The sentence was true for the result and false for the data. In doubt the code assumes that rows were left out, which only makes a sentence more careful |
| D34 | Files of section 14 that were merged, renamed or left out: `charts/{validate,rules,histogram}.py` are in `charts/spec.py`; `narrative/numbers.py` went with D27, and `sentences.py` and `selection.py` came; `anomaly/params.py` is `request.py`; the detectors are in four files and write their own explanations; `useQuestionStream.ts` is `useSession.ts` with `api/stream.ts`; `tests/fixtures/` does not exist, because the tests build their files in code | Small modules that are only used together |
