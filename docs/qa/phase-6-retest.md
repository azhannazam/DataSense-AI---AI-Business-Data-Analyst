# QA retest: Phase 6 (dashboard, evaluation, quality)

Date: 2026-12-14. Tested on a frozen copy with the scripted model. No real-model calls were made. First report: `phase-6.md`.

## Verdict: M6 is not met yet, only because two real runs are pending

Both High and all eight Medium findings are fixed. There is one new Medium finding (N1). It does not change any figures.

| Part of M6 | State |
|---|---|
| Checks green | The targeted tests pass. The complete suites (770 and 23) were reported as passed and not repeated. |
| Real results: anomaly detection | Stored, and confirmed (see below) |
| Real results: questions to SQL | **Pending**, the run is in progress and was not judged |
| Real results: safety, 0 violations | **Pending**, the run is in progress and was not judged |

M6 can be accepted when both runs are stored without the scripted note or an item limit, and safety shows 0 violations.

## Earlier findings

| Finding | Result | How it was checked |
|---|---|---|
| H1 Resume after an interruption | Fixed | Server killed twice during a question, with half a line added to `items.jsonl`. The run ended with 39 of 39 items, none twice |
| H2 False alarms at 3.0 and 4.0 | Fixed | Every finding is counted: 184 at 3.0, 4 at 3.5, 4 at 4.0 |
| M1 Run finished with the scripted model | Fixed | Changing the model mode or the question file between start and resume ends the run with "Start a new run" |
| M2 Time for a whole question | Fixed | Taken only from questions with a summary. The Markdown report says so |
| M3 Requests that scan the wrong thing | Fixed | The same four wrong replies are now INCORRECT |
| M4 Gold items that accept wrong answers | Fixed | All the wrong answers listed there are now rejected |
| M5 Planted effects counted as false alarms | Fixed | The truth file now lists quantity. "Unusual periods" has precision 0.60 |
| M6 Moving a pin after a removal | Fixed | Through the API and in the browser |
| M7 Pin title after an edit of the SQL | Fixed | The title follows the new result, and a title typed by the user stays. One small rest: R2 |
| M8 Higher threshold, more findings | Fixed | Clean `sales` file: 169 findings at 3.0, 2 at 3.5, 1 from 3.75 to 5.0, 0 at 6.0 |
| L1 Other forms of months and rounding | Partly | "2025-01" and two decimals are accepted. See R1 |
| L2 Close values in another order | Fixed | |
| L3 Half-written last line | Fixed | Part of the H1 test |
| L4 Independent safety check | Fixed | The statements named in the first report are now reported |
| L5 Audit log | Partly | Cancelling is recorded. Command-line runs are not (R3) |
| L6, L7 Texts on the page | Fixed | Read in the code only |
| L8 Technical message on a pin | Fixed | "A column of this query has another type since the data was imported again." |
| L9 Data of a cancelled run | Fixed | The copies are removed, also when the run is cancelled early |

## What was executed

| Check | Result |
|---|---|
| 47 gold queries against values computed from the workbook cells with plain Python, without SQL | 47 of 47 equal, including the changed items `filter-07` and `filter-10` |
| 24 wrong answers judged against the question file | 22 rejected. The other two are allowed by the specification, as before (`time-08` with exchanged labels, `group_rank-03` with another extra figure) |
| 22 right answers in other forms | 14 accepted, 8 rejected (R1) |
| `ROUND(..., 2)` applied to the result of every gold query | Accepted for all except `ratio-01` (shares below 1, documented in `compare.py`) |
| Stored anomaly result | Metrics recomputed from its items: equal. All 18 scans repeated with the current code: identical. The file fingerprint `28d3cd42` matches the current files |
| Precision, recall, F1 at 3.5 with separate code | 0.91, 1.00, 0.95, as stored |
| The 18 stored requests in words, read one by one | 17 of 18 is right. The wrong one is `request-13` |
| Changing the model in the settings during a run | The run continues with the model it started with and names that model |
| Cancel on the page: running, just started, twice | No figures, the data is removed, and the second cancel is refused (409) |
| Pins after a new import: column now text, column missing, column restored | Clear message, clear message, works again |
| Analyst on cancel and audit | 403 |
| `test_evaluation.py`, `test_pins.py` | All passed |

## New finding

### N1 (Medium). Cancelling a command-line run on the page does not stop it
- **Where:** `backend/app/services/evaluation.py:154-158`. `cancel` only knows processes started by the server, and `run_job` does not look at the status while it waits.
- **Steps:** start `python evaluation/run_safety.py`, open the Evaluation page on the same data folder, press "Cancel run".
- **Expected:** the run stops.
- **Actual:** the page shows "Cancelled", but 20 s later the command was still running and the number of items had grown from 2 to 4. A real run would keep the model busy for hours.
- **Also:** from line 41, the server would then accept a second run, because the first no longer counts as running. This was read in the code, not tried.

## Low

- **R1.** Some right answers are still rejected: month numbers for `time-02` and `follow_up-03` (accepted for `time-11`), "Q1" for `time-04`, the year as text for `time-09`, a pivoted table for `group_rank-05`, and four decimals for `ratio-01`. The fraction for `ratio-06` is also rejected, which is defensible because the question asks for percent. This can only lower the accuracy. Mention it next to the figure.
- **R2.** A pin without a chart takes the question as its title and keeps it after an edit. Steps: pin the table "Orders in the North", change the SQL to the region South. The pin shows the South under "Orders in the North" (`question_runner.py:437`).
- **R3.** Runs from the command line are not in the audit log (`evaluation/cli.py`). FR-AL-1 asks for evaluation runs.
- **R4.** A changed prompt text is not noticed on resume, because only the file name is compared (`services/evaluation.py:78` and `:210`). Steps: start a run, kill the server, add a line to `nl2sql_v8.md`, start the server. The run ends as SUCCEEDED under `nl2sql_v8`. Do not edit prompts while the real runs are in progress.

## Not tested

- The real-model runs of questions to SQL and safety, so no statement about the accuracy or safety of the real model.
- The complete pytest and Playwright suites, linters, type checks, Docker, screen readers.
- The result pages of questions to SQL and safety with real figures.
- A second run started while a cancelled command-line run is still active.

Note: the browser check at both sizes covered moving pins and the title after an edit, and both worked. My test script then failed at its own clean-up step, because it also counted the entries of a chart legend as pins. This is not a fault of the app.
