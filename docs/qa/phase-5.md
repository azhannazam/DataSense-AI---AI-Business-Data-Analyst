# QA report: Phase 5 (Anomaly detection)

Independent test of a frozen copy, 2026-12-13, on Windows 11 with Python 3.12 and Chromium. Only reproduced behaviour is listed as a defect. Other testers used the machine at the same time, so times are upper bounds.

## Verdict on milestone M5: Pass with issues
All 36 anomalies in `ground_truth.json` are found and displayed, and the clean files give 2, 2 and 0 findings. Every number checked against the source files was right. However, the answers to questions can give a **false all-clear**: "No anomalies were found. Every value is within the range that the rest of the data suggests", while the sample file holds a 1.36 million outlier (H1), after one mistyped date (H2), or when nothing was checked at all (H3). An ordinary question with the word "drop" gets the same sentence (H4). Fix these before release.

## What was executed
| Check | Result |
|---|---|
| pytest | 592 passed |
| vitest | 18 passed |
| Playwright (ports 8105/3105) | 18 passed, **1 failed**: `anomalies.spec.ts` on desktop. After "Undo" the button "Acknowledge" did not appear within 5 s. The same test passed on the phone project, and review/undo worked at both sizes in my own script. Probably the load on the machine, but **not confirmed**: two attempts to repeat it alone stopped in the setup. In the first, the start page took more than 5 s. In the second, the backend crashed while starting (see Unexplained) |
| Ground truth, `*_anomalies.xlsx` | sales 21 of 21, hr 5 of 5, expenses 10 of 10 found. Extra: sales 6 (3 of them the same two events seen in quantity, 3 low), hr 0, expenses 0 |
| Clean files | sales 2, hr 2, expenses 0, `orders.csv` 0 findings (L1) |
| Numbers in the explanations against the workbook, with own code | 45 findings in four files: values, source rows, totals, averages, shares, identical rows and row counts all correct. After a question scan, 7 charts no longer agree with their text (M1) |
| About 50 generated files | correct: weekly seasonality, trend, growth, level shift, negatives, tiny and huge values, nulls, dates with time, business days, weekly and monthly data with 20 or more rows, two sheets, percentages as text, 0 to 1 and 0 to 100, gaps, future due dates, real typos, accents. Misses and false alarms are below |
| 825 parameter combinations on one dataset | 212 scans succeeded, 605 were refused with a clear message, 8 failed (L2) |
| API validation and bad ids | 400, 404 or 422 with a readable message; no 500 |
| Access | signed out: all 8 routes 401. Second user, private: all 404. Shared: reads 200, scan 202, acknowledge, dismiss and reopen 403 |
| Review and dedupe | dismissed and acknowledged findings survive two rescans and a re-import, with the same ids. No duplicates. 125 outliers in one column: 50 listed, 76 counted as left out. No overlap between pages |
| Parallel and interrupted work | 8 parallel starts: one 202, seven 409. Scan queued, then re-import: the old scan fails with a reason and a new one runs. Delete with a queued scan: nothing left behind. Server killed 2.5 s after a scan was started: the scan was finished after the restart |
| Model offline | scans, list, detail and dataset pages work; the question fails with `LLM_UNAVAILABLE` |
| Real model (`qwen2.5-coder:7b`, 4 questions, 58 to 170 s) | "Are there any anomalies in daily revenue?" correct (9 days, right parameters). The other three gave H1, H4 and M3 |
| UI at 1366x820 and 390x844 | own scripts; list, filters, detail page of each detector, scan form with one and two tables, dismiss, undo, long note, second user. No sideways scroll and no clipped text. About 20 screenshots inspected |

## High
**H1. "Outliers in revenue by region" hides the real outliers and says that everything is in range.** `backend/app/anomaly/runner.py:168, 181`
- Steps: sample sales data, real model, "Find outliers in revenue by region". A scan through the API with only `GROUP_OUTLIER` and the measure revenue also gives 0 findings.
- Expected: the six injected outliers. The app's own group detector finds all six when called directly, for example "Revenue in source row 4704 is 1,362,888, above the expected range of 0.58 to 187,446.43 for region West".
- Actual: "No anomalies were found. Every value is within the range that the rest of the data suggests."
- Cause: the column-wide check runs first to mark rows that should not be repeated. When only the group check was requested, its findings are thrown away (`else Report()`), but its rows are still excluded from the group check.
- "Outliers in discount by region" is an example in FR-AN-4.

**H2. One mistyped date switches off the search for unusual periods, without a note.** `backend/app/anomaly/detectors/timeseries.py:22-34, 136`
- Steps: take the sample sales file (51,742 rows), change the date of source row 5000 to 2052-08-14, import it.
- Expected: the bad date is reported, and the spike of 2025-08-14 and the drop of 2025-05-20/21 are still found.
- Actual: the bad date is reported, but all `TIME_SERIES` findings are gone and no note says so. "Are there any anomalies in daily revenue?" without a period in the parameters answers "No anomalies were found. Every value is within the range…". With the period DAY given, the same file gives 10 findings. Dates in 2204 and 9999 have the same effect.
- Cause: the period is chosen from the span between the first and the last date. One date decades away makes more than 70% of it a gap, so no period fits. Dates already reported as impossible are not left out.

**H3. "Every value is within the range" is also said when nothing was checked.** `backend/app/services/question_runner.py:296`; silent exits in `detectors/numeric.py:52-53, 79` and `detectors/timeseries.py:136`
- Steps and results, each with a question about the column:
  - 15 daily amounts of 9 to 12 and one of 9,000.
  - 18 months of about 500 and one of 9,000. The documentation promises checks from 12 periods, but `min_points_for_detection` (20) is applied to the rows first.
  - 1,000 quantities, 80% of them 1, the rest 2 and 3, and one of 500. Also 1,000 values of 5 with one of 500, and 2,000 values, 80% zero, with one of 90,000.
  - 400 amounts, 15% of them around 900 and the rest around 100. Here an assumption below says that the check was not meaningful, and the answer contradicts it.
- Expected (E23): "not checked", with the reason in the answer and in the scan summary. Actual: the all-clear sentence. In the first three cases the scan has no note either, and the page says "Nothing to look at".
- Cause: columns that are too short, or where half of the values are equal and the quartiles coincide, return an empty report without a note. The answer does not distinguish "checked" from "skipped". A quantity column that is mostly 1 is common in order data.

**H4. An ordinary question with "drop" is answered with "No anomalies were found".** `backend/app/nl2sql/router.py:15`, `backend/app/prompts/anomaly_params_v1.md`
- Steps: sample sales data, real model, "Which month had the biggest drop in revenue?". Expected: a query that names the month. Actual: a monthly scan and "No anomalies were found. Every value is within the range that the rest of the data suggests." One run.
- Cause: "drop" and "dropped" send the question to the scan prompt, and the 7B model returned `scan` instead of `question`. The prompt has one line about this and no example of a ranking. The automated test only covers the case where the scripted model answers `question`. When the model does answer `question`, the fall-through to SQL works.

## Medium
**M1. A question reports the same problem again and leaves charts that disagree with their text.** `backend/app/anomaly/runner.py:176, 186`, `backend/app/services/anomalies.py:209`
- Steps: sample sales data after the automatic scan (28 findings), then "Are there any anomalies in daily revenue?". The answer lists 9 days. Six of them stand out only because of one row each that was already reported (2025-01-30 is row 4704). Six new findings are added to the list. The documentation promises "one problem, one finding".
- The detail pages of seven findings then show another range in the chart than in the text. Example 2025-08-14: the text says 188,798 to 455,759, the band shows 197,672 to 446,937.
- After the next full scan six of the nine findings are deleted, so "Review these findings" in the old answer shows 3 of 9.
- Cause: a scan with only `TIME_SERIES` does not know the odd rows, while the detail page leaves out the rows of all stored outliers.

**M2. Dismissed findings come back in answers, without saying that they were dismissed.** `backend/app/services/question_runner.py:287-303`
- Steps: dismiss the only unusual day, then ask about daily revenue. Expected (FR-AN-7, "it will not come back"): left out, or marked as dismissed. Actual: "1 anomaly was found. Total revenue on 2024-03-01…". "Review these findings" then opens an empty list: "Nothing to look at. The scan left no open findings."
- Cause: the answer is built from the raw scan result before it is compared with the stored status.

**M3. Questions about the number of orders cannot be answered correctly.** `backend/app/services/question_runner.py:244-251`, `backend/app/anomaly/runner.py:183`
- Steps: "unusual number of orders per day?" with the correct parameters (`TIME_SERIES`, `COUNT`, no measure). Expected: the rows per day are checked. Actual: "Which number column should be checked for anomalies?" with `revenue` and `quantity`.
- The real model set the measure to quantity with SUM for "Is there an unusual number of orders on some days?", so the answer is about total quantity, not orders.
- Cause: a missing measure always leads to the question back, also for COUNT. In a scan without a measure, COUNT runs once for each measure. Rows are counted only if a table has no measures.

**M4. False statement about percentages that can be negative.** `backend/app/anomaly/detectors/quality.py:183-186`
- Steps: a column `growth_pct` with 500 values from -20 to 80, four of them 135. Actual: "Growth pct in source row 2 is 135, although percentages normally lie between 0% and 100% and 99.2% of the values do." About 20% of the values are negative. Severity medium, title "Impossible value".
- Expected: no finding, because fewer than 99% lie inside the range. Cause: only values above the top are counted.

**M5. A day without any rows is not noticed.** `backend/app/anomaly/detectors/timeseries.py:44-56`
- Steps: 180 days with 20 orders each, no orders at all on 2024-03-31, three times as many on 2024-04-30. Expected: both are flagged; a complete outage is the largest possible drop. Actual: only 2024-04-30. A day at 10% of its usual level is found, a day at 0% is not. "Limits" in `anomaly-detection.md` does not mention it.
- Cause: only periods that occur in the data are compared. Days that are normally open, judged by weekday, could be filled with 0 for SUM and COUNT.

**M6. The page of a reviewed finding fails with "Something went wrong" after a re-import.** `backend/app/services/anomalies.py:211, 235`
- Steps: dismiss or acknowledge an unusual period, open the import options, exclude the date column (or choose "no header row"), confirm, open the finding. Expected: "The data of this finding is not available right now", or a removed finding. Actual: HTTP 500.
- If the measure is excluded instead, the page opens, but the chart of a revenue finding becomes "Number of rows".
- Cause: `affected` queries a column that no longer exists. `QueryError` is not among the caught errors, and reviewed findings are kept without checking their columns.

## Low
- **L1. False alarms on clean data.** Clean sales: "Average unit price on 2025-10-26" is medium; averages ignore how few rows a day has. Clean hr: total salary and total weekly hours per hire month, sums that mean nothing. Near-exponential amounts: 11 of 3,000, including 0.02 "below the expected range of 0.36", an effect of the log scale. `detectors/timeseries.py`, `runner.py:118`, `detectors/numeric.py:23-34`
- **L2. `MULTIVARIATE` together with a measure crashes.** "Unusual combinations of revenue" or the API gives "Processing failed unexpectedly" (KeyError). It also runs when the setting is off. `anomaly/runner.py:137, 196`, `anomaly/request.py:27`
- **L3. Similar real names count as typos when rare:** South and North Carolina, Iran and Iraq, Australia and Austria, Maria, Marie and Mario, Anne and Anna, Pallet and Pallets, SKU-AB and SKU-AC, Inbound and Unbound. "Probably a typing error" is too strong. In files of 200 rows or fewer a typo in one row is never found, and no note says so. `detectors/quality.py:67-101`
- **L4. Amber bar missing on typo pages.** The text says "Amber marks what was flagged", but a bar of 5 rows next to 15,600 is thinner than a pixel. `charts/ChartRenderer.tsx:208`
- **L5. Other flagged values look ordinary.** On the pages of salary row 159 and tax rate row 1319 the second flagged row is green. `services/anomalies.py:208`, `pages/Anomaly.tsx:84`
- **L6. "Nothing to look at. The scan left no open findings" on a page past the end** (`?page=99`, 78 findings). `pages/Anomalies.tsx:147`
- **L7. Severity of amounts is misleading.** The largest outlier in the sample (1,362,888, seven times the upper limit) is "Low", because the score comes from the log scale. With the Isolation Forest on, ordinary sales of about 17,000 are "High" and listed before it. `detectors/numeric.py`, `detectors/rows.py`
- **L8. Routing gaps.** "Which tables have anomalies?" and "What columns have outliers?" return the column list. "Is anything odd in this data?" (the example in the scan prompt), "duplicate rows", "typos", "suspicious", "weird" and "dips" never reach the scan. `nl2sql/router.py:15-30`
- **L9. Contradictory rounding.** "Average discount on 2025-03-01 was 9.1%, above the expected range of 4.5% to 9.1%." `anomaly/common.py` (`show`)
- **L10. List with several tables.** Findings show the column but not the table, so the same column in two sheets cannot be told apart. `pages/Anomalies.tsx:226`
- **L11. Private ids can be told from missing ones** by the message: "Dataset was not found" against "Anomaly was not found" (both 404). The same for scans. `security.py:180-184`
- **L12. "Undo" deletes the note** without saying so. `api/v1/anomalies.py:82`

## Unexplained
- One backend start, out of roughly ten, crashed with "Fatal Python error: PyEval_SaveThread … the GIL is released" while importing SciPy (`anomaly/detectors/timeseries.py:7`), exit code 3221226505. The machine was overloaded at that moment. It happened once and was not reproduced, so it is not counted as a defect. Worth watching, because SciPy is loaded at every start.

## Not tested
- Precision and recall as published figures: the evaluation harness is not part of this phase.
- Files above 52,000 rows, and memory or speed in general (shared machine).
- Other models, and more than four questions with the real one. H4 was seen once.
- Other browsers, screen readers, and the Docker image.
- Threshold settings at their extremes, and several years of data with a yearly season beyond one file.

Note on the test itself: `frontend/node_modules` in the copy is a junction to the live repository. Running vitest there refreshed the live `node_modules/.vitest-cache`, and Vite left one small lock file of this test in the live `node_modules/.vite/lock` (`773247325f708ea0.json`, harmless, removed by the next Vite run). `playwright.config.ts` also builds into `node_modules/.e2e-dist`; this was redirected before anything was built, so the live build was not touched. No source file was changed.
