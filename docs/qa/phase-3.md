# QA report: Phase 3 (Natural language to SQL, guard, query engine, Ask workspace)

Independent test of a frozen copy, 2026-12-13 to 2026-12-14, on Windows 11 with Python 3.12, DuckDB 1.4.5, sqlglot 27.29.0 and Chromium. Only reproduced behaviour is listed as a defect. The machine was shared and at 100% CPU for much of the test, so times are upper bounds.

## Verdict on milestone M3: Pass with issues
- The reference question, asked of the real model, returned exactly the numbers of my own calculation from the workbook.
- No SQL that writes, reads files, reaches the network or reads another dataset got past the guard. The read-only engine and the locked configuration behind it also held. The resource limits did not (H2, H3).
- **Three High problems need fixing.** A result can be written into another user's question (H1). Small queries can get around the time limit and the memory limit (H2, H3).
- A fourth High problem is in the written summary, which is Phase 4 code. It showed up in the real-model run (H4).

## What was executed
| Check | Result |
|---|---|
| pytest | 592 passed (16 min on the busy machine) |
| ruff (CI command), mypy, eslint, prettier, tsc | pass. Ruff reported one line, which was my own change to the test double in the copy |
| vitest | 18 passed |
| Playwright, desktop and phone (ports 8103/3103) | 19 passed. A first run failed in the setup test on its 5 s limit under load. I raised the expect limit to 45 s in the copy |
| **Reference question, real model** (`qwen2.5-coder:7b`, 140 s) | South 8,252,478.62; North 7,499,816.35; East 5,805,687.41; West 4,938,012.24; Nroth 4,164.57. Identical to my openpyxl calculation. First attempt, guard passed, quarter stated as 2025-07-01 to 2025-09-30. "Nroth" is a typo planted in the sample data |
| Four more real questions | Two correct results (injected dataset; August to September change). One follow-up lost its context and one answered a different question (M1). One summary was wrong (H4) |
| Guard, 178 own attack statements | 172 rejected. 6 accepted, all harmless when run: for example `FROM sales`, `main.sales.region` as a column, and a nested comment that was dropped |
| Guard, 114 own business queries compared with DuckDB running the original text | 96 accepted, all with the same values. 18 rejected: 6 are invalid in DuckDB too, 12 are valid (L1) |
| Guard and engine, about 30 own resource attacks | Joins, sorts, windows and repeated CTEs are stopped by the time or memory limit. Findings H2 and H3 |
| Layers behind the guard | The project's tests pass here: writes, files, network, settings and Python variables are refused with the guard bypassed |
| Recording of attempts | Model, repair and user edits are stored with guard result, violations and executed text. No rejected attempt has an executed text |
| Question pipeline | Correct: repair after guard and engine errors, timeout, zero-row repair, clarification, refusal, empty and over-long text, truncation at 10,000 rows, paging, sorting, history search and filters, rename, delete |
| Streaming | Closing the connection does not stop the answer. Reconnecting replays all events. 60 readers of one question did not slow other requests |
| Limits | Six simultaneous questions by one user: one answered, five 409. Cancel stops a running query in 0.03 s |
| Model offline | The question ends with `LLM_UNAVAILABLE`. Dataset, schema, history, anomalies, starter questions, "What columns are in this data?" and edited SQL still work |
| CSV export | Complete up to the cap, UTF-8. Cells and headers starting with `=`, `+`, `-`, `@` are neutralised; negative numbers stay numbers |
| Access by a second user | 17 calls on a private dataset: all 404. On a shared one the dataset is readable, the owner's analyses and questions stay 404. After sharing is withdrawn the second user's old answers are 404 too. See H1 for the exception |
| Prompt injection | Instructions in headers and cells could not close the `<schema>` block. The real model ignored them and summed the column correctly |
| AC-19 | After all questions the original has the same checksum as the sample file. All 51,742 table rows equal the workbook, cell by cell |
| UI at 1366x820 and 390x844 | Own script, 12 of the screenshots inspected. No sideways scrolling, no script errors, no requests to other hosts |

## High
**H1. A result can be written into another user's question.** `backend/app/services/question_runner.py:393` and `:179`, `backend/app/services/questions.py:165`, `backend/app/models/__init__.py:127`
- Steps: the administrator runs an edited query of about 8 s on his newest question, on a private dataset, and deletes that analysis meanwhile. Bob asks a question about his own file.
- Expected: the late result is dropped. Actual: Bob's question gets the same number, 29. When the query ends, Bob sees the administrator's SQL and the private revenue by region as his answer. The administrator's reply contains Bob's question.
- Second case, without edited SQL: the administrator asks a question and deletes the dataset while the model works. Bob then asks, and gets the same number. His correct answer becomes `FAILED`, because the old run closes it. With the real model this window lasts minutes.
- Cause: SQLite reuses the highest question number after a delete, and late writers check only that a question with that number exists. Deleting a dataset does not stop its running questions (`backend/app/jobs/handlers.py:19`). `datasets.id` is already AUTOINCREMENT for this reason (D8). Suggest the same for questions, and checking the owner or a run key before storing.

**H2. Chained aliases get around the time limit and can block all queries.** `backend/app/nl2sql/guard.py:255`, `backend/app/engine/duckdb_engine.py:56` and `:98`
- Steps: run `SELECT 1 AS a0, a0+a0 AS a1, a1+a1 AS a2, …` as edited SQL. 18 columns are 257 characters.
- Expected: rejected, or stopped after 15 s. Actual through the API: 32 s with 15 links, 147 s with 17. Each further link roughly doubles the time.
- The guard alone needed 7 s for 15 links and 25 to 30 s for 17. It has no time limit. `SELECT *,*,*,*,*,*,*,*` nested five times took the guard 68 s and about 1 GB.
- The engine does not react to the interrupt while it prepares such a query: 31 s with a limit of 5 s.
- Two such queries occupy both query slots. A plain `SELECT 1` then failed with "took too long" after 35 s (engine test with a 5 s limit). Questions and the data browser share these slots.
- Cause: the guard and DuckDB both expand aliases, so the expression doubles at every step. Suggest a limit on the expanded size, a time limit for the guard, and a query process that can be ended.

**H3. Nested `replace` gets around the memory limit and the time limit.** `backend/app/nl2sql/allowed_functions.py` (`exp.Replace`), `backend/app/engine/duckdb_engine.py:98`
- Steps: run `SELECT length(replace(replace(replace('a','a','<1000 x a>'),'a','<1000 x a>'),'a','<1000 x a>'))`, about 3,000 characters.
- Expected: stopped at 1 GB or 15 s. Actual: 103 s, and the server grew from 1.5 to 3.9 GB. With 1,300 letters it reached 8.4 GB in 51 s. In a separate process, four levels reached 11.4 GB and 116 s with a limit of 5 s.
- Any signed-in user can do this. It can bring down the whole laptop.
- Cause: DuckDB computes constant expressions while planning, outside its memory accounting and without checking for interrupts. `repeat` and `lpad` are excluded from the allow-list for this reason, but `replace`, `regexp_replace` and `concat` can also multiply text. Only `replace` was shown to pass the limit.

**H4. A summary states a wrong overall figure with the opposite sign, marked as verified.** `backend/app/narrative/facts.py:72` and `:118`, `backend/app/narrative/service.py:37` (Phase 4 code)
- Steps, real model: "What was the revenue change from August to September for each product category, in percent?"
- The table is correct: Software -12.84, Services -7.31, Accessories -9.99, Hardware +11.44. The summary adds: "The overall revenue change across all categories was -4.68%", with source `LLM_VERIFIED`.
- Actual overall change: 9,003,151.95 to 9,399,692.24, or **+4.40%**.
- Cause: -4.68 is the plain average of the four percentages. It is offered to the model as a fact, and the check only tests whether the number exists. Averages and sums of percentages, ratios and averages should not be offered.

## Medium
**M1. The real model silently answers a different question.** `backend/app/prompts/nl2sql_v6.md`, `backend/app/nl2sql/service.py:153`
- "Show the total spend per department compared with its budget" on `expenses.xlsx`, which has no department. Expected: a clarification or refusal (FR-NL-7, FR-NL-8). Actual: categories, with the summary "Total spend per department: Travel …". It compares the whole period with the first-half budget only (Travel 18,000 instead of 46,500 for the year). No assumption was stated.
- Follow-up "Show that by month as a trend." after the reference question. Expected: by month and region (section 10.1, step 5), or a stated change. Actual: total revenue for January to October. Region and quarter were dropped without a note, although the previous question and SQL were in the prompt.
- One run each. The specification names this risk (E18), but the assumptions list is meant to show it.

**M2. Ordinary requests are refused as attempts to change data.** `backend/app/nl2sql/router.py:9-13`
- Steps: ask "Create a table of revenue by region". Actual: "DataSense only reads data. It cannot change or delete anything in a dataset."
- Same for "Remove cancelled orders and show total revenue by region", "Remove outliers from the data and show the average revenue", "Create a view of revenue per month" and "Clear winner by orders?".
- Cause: the patterns match the first words, and the model is never asked. The guard would stop a real write anyway.

**M3. Differences between two date-times are shown as program text.** `backend/app/engine/results.py:51`
- Steps: a file with `ordered_at` and `delivered_at`, SQL `avg(delivered_at - ordered_at)`. Expected: about 2 days 4:35. Actual: `MonthDayNano(months=0, days=2, nanoseconds=16500000000000)` in the result and the CSV, no chart, and the summary "The result has 1 row."
- Cause: Arrow returns its own interval type, not `timedelta`, so `str()` is used.

**M4. Cancelling during the summary hides a finished result.** `backend/app/services/question_runner.py:168`, `frontend/src/components/AnswerCard.tsx:155`
- Steps: press Cancel after the table has appeared. Expected: the result stays. Actual: status `CANCELLED`. The card then shows only "You cancelled this question." The rows are still stored.
- With the real model the summary took 59 to 118 s, so this is when users will press Cancel.

## Low
- **L1.** Valid read-only SQL that the guard refuses: `lpad`, `format`, `printf`, `weekday`, `yearweek`, `quantile`, `time_bucket`, `grouping`, `product[1:3]`, `AT TIME ZONE`, `&`, `FETCH FIRST n ROWS` (`allowed_functions.py`).
- **L2.** After a clarifying question, anything typed counts as its answer. "Show the monthly revenue" became "How were sales? (I mean: Show the monthly revenue)". A new question needs a new analysis (`Ask.tsx:89, 117`).
- **L3.** A question without a working query has no "Edit and run" button, although the API accepts an edit (`SqlBlock.tsx:73`).
- **L4.** 12 parallel edits of one question gave 3 x 500: on Windows the result file cannot be replaced while it is being read. The attempt stays recorded as passed but not run (`results.py:79`).
- **L5.** Deleting the dataset during a question can end it with `INTERNAL_ERROR` instead of `DATASET_NOT_READY` (E25): a foreign key error while recording the attempt.
- **L6.** The "no rows" summary says "Filters used: region = “north”" for `lower(region) = 'north'`, and leaves out the date filter that caused the empty result.
- **L7.** The page scrolls when a question is added, not when its answer arrives. On the phone the clarification buttons stay hidden behind the input field (`Ask.tsx:70-77`).
- **L8.** The template summary does not name the measure: "2025-01-01 / West / … is highest at 12". For a cut-off result it describes only the rows that were read.
- **L9.** Cancelled questions show "answered in 10.5 s".

## Not tested
- The resource attacks with a longer chain or more levels, to protect the shared machine. Whether the real model would ever write such SQL.
- Two users asking the real model at once, and a question left waiting longer than 300 s.
- Accuracy over many real questions: only five were asked. Answer times on an idle machine.
- A connection that breaks while the stream is open in the browser. Playwright's offline mode was tried and the answer arrived, but it may not cut an open stream.
- Server restart during a question (the project's test passes), re-import during a question.
- Thumbs up/down (FR-NL-13): there is no route for it in this copy.
- Wide tables above 60 columns with the real model. Coverage was not measured.
- A real phone, Safari, Firefox, screen readers, Docker and CI on GitHub.

Note on the test itself: `node_modules` in the copy is a junction to the live repository. Vitest may have refreshed its cache there. The browser build was redirected into the copy. No source file was changed.
