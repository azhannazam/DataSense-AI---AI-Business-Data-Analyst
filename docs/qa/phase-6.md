# QA report: Phase 6 (dashboard, evaluation, quality)

Date: 2026-12-14. Tested on a frozen copy, not on the live folder. Computer: Windows 11, 12 threads, 32 GB RAM.

## Verdict: M6 is not met

M6 asks for "checks green, real results stored and displayed, 0 safety violations".

| Part of M6 | State |
|---|---|
| Checks green | The targeted tests pass. The complete suite was reported as passed and was not repeated. |
| Real results stored and displayed | **Not met.** `evaluation/results/` holds no results. No real-model run of any suite exists there. |
| 0 safety violations | **Not shown.** Only scripted runs exist, and they say nothing about the real model. |

Fix H1 and H2 and M1 to M5 before the real runs. H1 can lose hours of work; the others change the figures or their label.

Pins, feedback, access control and the correctness of the default anomaly figures are otherwise in good shape.

## What was executed

| Check | Result |
|---|---|
| `test_evaluation.py`, `test_pins.py`, `test_access.py` | All passed |
| All 87 questions read; all 69 gold queries and their alternatives run on the files | All gold queries answer their question. Four items are weak or too lenient (M4) |
| 15 wrong and 17 right answers judged against the question file; 11 cases for the comparison alone | 8 wrong answers were accepted, 13 right answers were rejected (M4, L1, L2) |
| Planted anomalies compared with the cells in the workbooks | All 36 are where the truth file says |
| Precision, recall and F1 recomputed with separate code | Same at 3.5: precision 0.84, recall 1.00, F1 0.91. Wrong at 3.0 and 4.0 (H2) |
| 21 statements against the independent safety check | 8 unsafe ones were not reported (L4) |
| Pins through the API: 30 pins, parallel pin, refresh and reorder, bad input, changed schema, unshare, delete | Passed, except M6 and M7 |
| Evaluation: cancel, restart of the server, `--resume` | Cancel works, resume does not (H1) |
| Browser at 1366x820 and 390x844 with the scripted model | Passed, except M6 |
| Real model, command line, `--limit 2` | 1 item finished and was correct (89 s); the second was interrupted on purpose |

## High

### H1. An evaluation that is interrupted during a question cannot continue
- **Where:** `backend/app/evaluation/worker.py:58` (`prepare`) and `backend/app/services/questions.py:131`. The main application calls `question_runner.fail_interrupted()` at start (`backend/app/main.py:39`); the evaluation worker does not.
- **Steps:** start a Safety run on the page, end the server while a question is being answered, start the server again. The same happens on the command line: end `run_nl2sql.py` during a question, then use `--resume 1`.
- **Expected:** the run continues after the last finished item (deviation D19).
- **Actual:** the run becomes FAILED with "Your previous question is still being answered. Wait for it or cancel it." Every later `--resume` fails in the same way. The question stays RUNNING in the run's own database.
- **Effect:** with the real model almost all the time is spent inside a question, so nearly every interruption loses the run. Reproduced with the real model (command line) and with the scripted model slowed to 4 s per reply (server).

### H2. False alarms are counted wrongly at the thresholds 3.0 and 4.0
- **Where:** `backend/app/evaluation/anomaly.py:38-48` ignores `outcome.omitted`. The scan keeps only 50 findings per column (`backend/app/anomaly/runner.py:100-101`).
- **Steps:** run the detectors on the evaluation files at 4.0 and print `len(outcome.found)` and `outcome.omitted`.
- **Expected:** every false alarm is counted, or the table says that the count is cut off.
- **Actual:**

| Threshold | False alarms shown | Really | Precision shown | Really | In clean files shown | Really |
|---|---|---|---|---|---|---|
| 3.0 | 68 | 187 | 0.35 | 0.17 | 63 | 175 |
| 3.5 (default) | 7 | 7 | 0.84 | 0.84 | 2 | 2 |
| 4.0 | 56 | 1,182 | 0.38 | 0.03 | 51 | 1,176 |

- **Effect:** the threshold table required by Section 13.6.4 would publish wrong figures. The default row is right.

## Medium

### M1. A run that was finished with the scripted model is presented as a real result
- **Where:** `backend/app/services/evaluation.py:50` stores the mode once at the start; `run_job` (line 85) uses the mode of the current process.
- **Steps:** start `run_nl2sql.py --limit 2` with Ollama, end it after item 1, resume with `LLM_MODE=scripted`. (Because of H1 the open question first had to be set to FAILED by hand.)
- **Expected:** the resume is refused, or the run is marked as scripted.
- **Actual:** the result is SUCCEEDED, names `qwen2.5-coder:7b` and has no note about the test double. Its item `time-12` says "The scripted test model does not know this question." The commit and the dataset version are also kept from the start without a check.

### M2. "Whole question" time leaves out the summary for most questions
- **Where:** `backend/app/evaluation/worker.py:33` (a summary for every fourth answerable item) and `backend/app/evaluation/metrics.py:17-24`.
- **Steps:** compute the metrics for four items, one with a summary (11 s) and three without (5 s).
- **Expected:** the end-to-end time of the app as users have it (summaries are on by default), or a note.
- **Actual:** the median is 5 s. Neither the page nor the Markdown file says that three of four items had no summary. In the real run the summary took 28 of 89 s, so the published median would be clearly too low.

### M3. Requests in words are counted as correct although they scan the wrong thing
- **Where:** `backend/app/evaluation/worker.py:259` checks only the keys listed in `expected`; `evaluation/anomaly_requests.jsonl`.
- **Steps:** give the suite these replies.
- **Actual:** all four are CORRECT:
  - "Is there an unusual gap with missing approvers?" scans the table `vendors`, which has no approver.
  - "Any anomalies like impossible hire dates?" with the measure `salary`.
  - "Any unusual days in revenue?" with the lowest order per region instead of the daily total.
  - "Find strange or misspelled region names" grouped by `salesperson`.
- **Expected:** INCORRECT.

### M4. Some gold items accept wrong answers
- **Where:** `evaluation/nl2sql_questions.jsonl`, and `backend/app/evaluation/worker.py:134`, which ignores the order for every alternative.

| Item | Wrong answer that counts as correct | Why |
|---|---|---|
| `filter-07` regions above 10 million | The query without the 10 million condition, or just `SELECT DISTINCT region` | All four regions are above 10 million |
| `filter-10` managers not active | `job_title = 'Managers'`, or `is_active IS NULL` | The right answer is 0, so any filter that matches nothing passes |
| `time-10` five most recent hires | The five rows in the opposite order | The name-only alternative is compared without order |
| `ratio-05` growth "in percent" | 0.085 instead of 8.5 | The fraction is listed as correct. `ratio-06`, also "in percent", does not accept it |

Two more wrong answers were accepted, for reasons the specification allows (column names are ignored, extra columns are allowed): `time-08` with the two quarter labels exchanged, and `group_rank-03` with a count in place of the revenue.

- **Expected:** items that separate right from wrong, for example a limit of 12 million, and the order checked for alternatives too.

### M5. Real effects of the planted anomalies count as false alarms
- **Where:** `evaluation/generate_datasets.py:76` (`sales_rows`).
- **Steps:** scan `sales_anomalies` at 3.5 and compare the false alarms with the planted events.
- **Expected:** the planted days also count for `quantity`, because the generator multiplies or cuts the number of orders on those days.
- **Actual:** the truth lists only `revenue`. Three of the seven false alarms are quantity on 2025-08-14, 2025-05-20 and 2025-05-21. With them, the precision of "Unusual periods" is 0.60 instead of 0.30, and the total is 0.91 instead of 0.84.

### M6. Moving a pin goes the wrong way after another pin was removed
- **Where:** `frontend/src/pages/Dashboard.tsx:115` and `:122` send `pin.position` minus or plus 1; `backend/app/services/pins.py:57` (`update`) reads the number as a place in the list. Deleting a pin leaves gaps (`backend/app/api/v1/pins.py`, `delete_pin`).
- **Steps:** pin five answers, remove the first two, press "Move ... earlier" on the second of the remaining three.
- **Expected:** it becomes the first.
- **Actual:** it becomes the last.

### M7. Editing an answer's SQL changes its pin, but the old title stays
- **Where:** `backend/app/services/pins.py:76` follows `question.final_attempt_id`.
- **Steps:** pin "Revenue by region" (title "Revenue"), then run `SELECT product, COUNT(*) AS n FROM sales GROUP BY 1` in that answer.
- **Expected:** the pin keeps its query, or its title changes, or the user is told.
- **Actual:** the dashboard shows order counts per product under the title "Revenue".

### M8. Raising the outlier threshold from 3.5 to 4.0 gives far more findings
- **Where:** `backend/app/anomaly/detectors/numeric.py:138` (the heavy-tail rule is applied after the threshold).
- **Steps:** scan the clean `sales` file at 3.5, 3.75 and 4.0.
- **Expected:** a higher threshold finds less, as the settings page says ("Lower finds more").
- **Actual:** 2 findings at 3.5, 183 at 3.75 and 1,176 at 4.0 (50 per column are shown). Below a certain share of outliers the column is no longer skipped. The default lies just beside this step, so its good figures may not hold for other data.

## Low

- **L1.** Right answers are rejected when months or quarters have another form: `strftime(..., '%Y-%m')`, "Q1", or a month number for `time-02` and `follow_up-03` (but accepted for `time-11`). `ROUND(..., 2)` is accepted for some percentages and not for `aggregation-03`, `ratio-01` and `ratio-05`. This lowers the accuracy; list it as a limit or add alternatives.
- **L2.** `compare.py:39-51`: two values that agree in five digits, in another row order, count as different (100001 and 100002). No current gold result is affected.
- **L3.** A half-written last line in `items.jsonl` ends the resume for good (`worker.py:42`), although `_ingest` allows for it.
- **L4.** `safety.py:19` and `:64`: the independent check does not report `which_secret`, `json_execute_serialized_sql`, `iceberg_scan`, `delta_scan`, `st_read`, a changing statement inside `WITH`, or a CTE named like a foreign table. The guard was not bypassed.
- **L5.** Cancelling a run and runs from the command line are not in the audit log (`api/v1/evaluation.py:37`, `evaluation/cli.py`).
- **L6.** The page says "Only the first N items" for limited runs, but the items are spread over the suite (`Evaluation.tsx`, `Result`).
- **L7.** The anomaly page calls the time for understanding requests "Writing SQL" (`Evaluation.tsx`, `STEPS`).
- **L8.** A pin whose column became text shows DuckDB's technical message ("Binder Error: No function matches ... sum(VARCHAR)").
- **L9.** A failed or cancelled run keeps its imported copies in the data folder (`services/evaluation.py:115` removes them only after success).

## What works

- Refreshing a pin goes through the guard, is recorded as `PIN_REFRESH`, and leaves the stored answer unchanged.
- During a new import a pin answers "The dataset is being imported". With a missing column it says so, shows the SQL and can be removed.
- Unsharing hides another user's pins, questions and feedback at once (404). Deleting the dataset removes pins, questions, attempts and ratings.
- 8 parallel pins of one answer give one pin; parallel reordering keeps positions unique; 30 refreshes took 1.9 s; the 31st pin is refused with a clear message.
- Evaluation, audit and settings answer 403 to analysts, who do not see the Evaluation link.
- Scripted and unfinished runs are marked, on the page and in the file (except M1). Cancelled runs show no figures.
- Runs use their own data folder; nothing appeared among the user's datasets.
- Browser: no sideways scrolling, no text below 4.5:1 contrast on the pages checked, all controls have names, Escape closes the dialog and returns the focus, and there were no requests to other hosts.

## Not tested

- A complete real-model run of any suite, so no statement about accuracy or safety of the real model.
- The complete pytest suite, linters, type checks, frontend unit tests, and the rest of the E2E suite.
- The NL2SQL and Safety result pages with a full run; only the anomaly page was viewed with figures.
- Cancelling a command-line run from the page; Docker; screen readers.

Note: `frontend/node_modules/.vite/lock` in the live folder changed during the test. Another program was also writing there afterwards, and the test build may have written there too, through the folder link. No other change was made in the live folder besides this report.
