# QA second retest: Phases 4 and 5

Independent, short retest of a new frozen copy, 2026-12-14, on Windows 11 with Python 3.12 and Chromium. It covers the changes made after `phase-3-5-retest.md`, plus new attacks on them. Only reproduced behaviour is listed as a defect. All model replies were scripted. The machine was shared, so times are upper bounds.

## Verdicts
| Milestone | Verdict | Reason |
|---|---|---|
| **M4** | **Pass with issues** | N1 is closed: the model can no longer write a sentence, and 61,359 generated sentences had no wrong number. Open: two kinds of verified sentence have correct numbers but a misleading period (R1, R2) |
| **M5** | **Pass with issues** | All planted anomalies are found, and every P5-H3 case now says what was not checked. Open: four other cases still give a plain "No anomalies were found" although data was left out (R3 to R6) |

No High finding is open in the parts tested.

## What was executed
| Check | Result |
|---|---|
| Sentences, random results compared with an independent calculation | 6,000 results with one key column, 61,359 sentences, 0 wrong. "Ranges" and "average" sentences were not compared by number |
| Sentences, about 43 results made by hand | Ties, empty cells, negative values, percentages, quarters, two keys, long and duplicate names, shortened results, instructions in cells and in column names. Defects: R1, R2, R7 to R12 |
| Very large results, with a second user working | The 150 MB case and 4 variants |
| Routing | All examples of P3-M2 and P5-H4, plus new wordings |
| Anomaly ground truth | 23 of 23, 5 of 5 and 10 of 10. The sales file now has 23 entries (21 in the first retest) |
| Clean files | 2, 0 and 0 findings |
| P5-H3 cases and new "false all-clear" attacks | 7 old cases and the automatic scan, 9 new cases |
| Deletion, cancel and access during scans (N3 to N5) | Through the API, with the database inspected |
| Repeated clarifying question | Browser, 1366 and 390 pixels wide |

## Earlier findings
| Finding | Status | Evidence |
|---|---|---|
| N1 False statements accepted as verified | **Fixed** | The model only returns names of sentences. Unknown names give the template |
| N2 Very long texts get around the memory limit | **Fixed** | 150 MB case: 31 KB reply in 0.9 s, application peak 333 MB, database did not grow. The other user's writes all succeeded, 0.13 s at most. Worst variant: 19.8 MB reply, peak 402 MB, other user's write 0.22 s. Long text groups: other user's write 0.47 s at most |
| N3 Dataset or analysis deleted during a scan | **Fixed** | Tested with the analysis deleted: the run is `FAILED` with the reason, and there are no new findings (28 before and after) |
| N4 Cancel during a scan | **Fixed** | Question `CANCELLED` without a result or run number, run `FAILED`, no new findings |
| N5 Other user's run in the list | **Fixed** | `GET /datasets/{id}/anomalies?run=` gives Bob 404, the same as for a missing run. The owner gets 200 |
| N6 Empty series name | **Fixed** | Grouped chart is drawn |
| N7 Column left out of the chart | **Fixed** | Note "Only in the table: Orders last month" |
| P4-M6 Chart title by the model | **Fixed** | A proposed "Profit fell in Asia" becomes "Revenue by region". See R11 for aliases |
| P3-M2 Ordinary requests refused as writes | **Fixed** | All four examples are answered. Real write requests are still refused |
| P5-H3 False all-clear | **Fixed for all reported cases** | Small groups, equal values, short series, gaps, typing errors and impossible values in small tables: "in the parts that could be checked" or "This could not be checked", with the reason. New cases: R3 to R6 |
| P5-H4 "Biggest drop" treated as a scan | **Fixed** | "Which month had the biggest drop", "Did revenue drop after June?" and "Where did sales drop?" are queries. See R13 |
| Same clarifying question asked twice | **Fixed** | After "Ask something new instead", a repeated clarification (new question, same text) can be answered by typing or by its buttons. The reply refers to the newest question, and older buttons are disabled. See R14 |

## New findings
### Medium
**R1. Single days are named as whole months, quarters or years in a verified summary.**
- Steps: on `sales_2025.xlsx`, run `SELECT order_date, SUM(revenue) AS revenue FROM sales WHERE day(order_date) = 1 GROUP BY 1 ORDER BY 1`.
- Expected: dates such as 2025-07-01.
- Actual: "From 2025-01 to 2025-10, revenue went from 380,528.31 to 345,983.20", marked as verified. The chart axis has the same labels. 1 July is 288,703.28, but July in total is 8,097,315.00. 1 January of two years is shown as "2024" and "2025".
- Cause: if all dates are the first of a month, they are taken for periods. `charts/spec.py:407` to `:423`, used by `narrative/facts.py:48`.

**R2. "From one period to the next" is said across missing periods.**
- Steps: monthly revenue, filtered to months 1, 2, 6 and 7. Also: January 100, February empty, March 50.
- Expected: no such sentence, or one that names the gap.
- Actual: "The largest increase in revenue from one period to the next was from 2025-02 (6,642,670.34) to 2025-06 (7,743,274.81)", marked as verified.
- Cause: neighbouring rows with a value are taken for neighbouring periods. `narrative/facts.py:110`.

**R3. An outlier in an unfinished first or last period is left out without a word.**
- Steps: daily amounts of about 100 from 2024-01-01 to 2024-10-07, and 50,000 on 2024-10-08. Ask for unusual weeks in the amount.
- Expected: a note that the last week was not checked.
- Actual: "No anomalies were found. Nothing that was checked is outside the range that the rest of the data suggests." There is no note. The documentation mentions the rule, but the answer does not.
- Cause: `anomaly/detectors/timeseries.py:49`.

**R4. A long closure is not reported.**
- Steps: a shop open Monday to Friday for 200 days, with no rows for days 70 to 99. Ask for unusual days.
- Expected: the missing days are found, or a note says that gaps were not checked.
- Actual: the same plain all-clear, without a note.
- Cause: a missing day counts as 0 only if at least 90% of the same weekdays have data. A long closure itself brings the share below 90%. `anomaly/detectors/timeseries.py:60`.

### Low
| No. | Steps | Actual | Place |
|---|---|---|---|
| R5 | 40 rows, 2 measures, one value of 5,000 where 50 is the maximum. Ask for unusual combinations | Plain all-clear. Fewer than 50 rows are not checked at all, and nothing says so | `anomaly/detectors/rows.py:18` |
| R6 | (a) 150 daily rows and one row of 70,000 without a date. (b) "Nroth" in 6 of 1,006 rows. (c) 2 negative quantities among 100 | Plain all-clear in all three. The undated row is not mentioned. (b) is just above the 0.5% limit, (c) just below the 99% rule | `timeseries.py`, `quality.py:85` to `:100`, `quality.py:166` onwards |
| R7 | A result with `unit_cost` or `revenue_per_order` per group | "Unit cost adds up to 1,428.21 over all 6 rows of the result." The same for rating, margin, discount, year-to-date and distinct customers. The sum is correct but has no meaning | `narrative/facts.py:37`, `narrative/sentences.py:59` |
| R8 | 4 rows, one of them empty, sum 210 | "The average revenue per row of the result is 70" is 210 / 3. The total is said to be "over all 4 rows" | `narrative/sentences.py:59`, `:60` |
| R9 | Shares of 1.01%, 1.02% and 1.03%, or values that differ after the sixth digit | "C is highest at 1.0%; A is lowest at 1.0%". Large values: both 8.25248e+06 | `narrative/templates.py:45` to `:48` |
| R10 | Margin goes from 10.0% to 11.0% | "(+10.0%)", easily read as 10 percentage points | `narrative/facts.py:109`, `narrative/sentences.py:51` |
| R11 | SQL with the alias `"Revenue doubled because of ads: profit"` | The alias is part of the verified summary and of the chart title. The model writes the aliases, so this is the one remaining way for its own words into a verified sentence | `narrative/facts.py:93` |
| R12 | (a) A rank column. (b) Two columns titled "Total revenue". (c) A group whose value is empty after a division by zero | (a) "The top three by sales rank" lists the three worst. (b) The sentences cannot be told apart. (c) The group is left out of the summary without a word | `narrative/sentences.py`, `narrative/facts.py` |
| R13 | "Show the months where revenue dropped", "How many orders have an unusual status?", "Remove duplicate rows and show the total", "What were unexpected costs per month?" | Treated as an anomaly scan, not as a query | `nl2sql/router.py:23` to `:26` |
| R14 | Choose "Ask something new instead", then reload the page | The input is again an answer to the old clarifying question. The notice is visible, so nothing is sent by mistake | `frontend/src/pages/Ask.tsx:295` |

Suggested order: R1 and R2 first, because they appear under the "verified" mark. One general note in the answer, "Not checked: …", would close R3, R5 and the first case of R6.

## Not tested
- The real model: which sentences it picks, and whether it returns valid names. No Ollama call was made.
- The complete pytest and Playwright suites (not run, as instructed).
- Charts on the page: positions of bars and points, and PNG export, were not measured again. Only the chart data, titles and notes were checked, and only the code for period names on the axis.
- Deleting the whole dataset during a question's scan. Only deleting the analysis was tested this time.
- Numbers in "ranges" and "average" sentences in the random test, and random results with two key columns.
- Security, time limits, concurrency and cancel of M3, Docker, other browsers, screen readers, and real customer files.
- Known and left open, not judged again: `delivery_day` read as a label, findings of questions joining the shared list, and wrong SQL whose summary matches the wrong result.
