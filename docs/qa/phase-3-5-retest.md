# QA retest: Phases 3, 4 and 5

Independent retest of a frozen copy, 2026-12-14, on Windows 11 with Python 3.12 and Chromium. Every High and Medium finding of `phase-3.md`, `phase-4.md` and `phase-5.md` was checked again, and new attacks were added. Only reproduced behaviour is listed as a defect. The machine was shared, so times are upper bounds.

## Verdicts
| Milestone | Verdict | Reason |
|---|---|---|
| **M3** | **Pass with issues** | The reference question matches the workbook with the real model. All leak, time-limit and memory-limit attacks from Phase 3 are stopped. Open: a result with very long texts gets around the memory limit and blocks other users (N2), and ordinary requests are still refused as write attempts (P3-M2) |
| **M4** | **Fail** | Charts and PNG export are fixed. The summary check is not: 64 of 90 new false statements were accepted as verified (N1), so "a verified summary" does not hold |
| **M5** | **Pass with issues** | All 36 planted anomalies are found, and the clean files give 2, 0 and 0 findings. "Every value is within the range" is still said when a value was not checked (P5-H3) |

## What was executed
| Check | Result |
|---|---|
| Targeted pytest (security, narrative, charts, detectors, anomaly API) | 476 passed. The complete suite was not repeated |
| Playwright, desktop and phone, ports 8113/3113 | 23 of 23 passed |
| Real model, 4 questions (83 to 325 s) | Reference question correct, with a template summary. The other three are under P5-H4, P3-M1 and "Real model" below |
| Query engine, 26 new heavy or hostile queries (15 s, 1 GB) | All ended within 17 s. The query process peaked at 1.5 GB (allowed: 1 GB plus 0.5 GB overhead) and the application stayed at about 80 to 110 MB. A control query after each attack was correct |
| Guard time, 47 new statements of up to 4,000 characters | Worst case 2.9 s (380 unknown column names on a 200-column table). No crash |
| Guard, 92 statements that should be refused | 87 refused. The 5 accepted are harmless reads, for example `FROM sales` and `* EXCLUDE` |
| Guard, 69 reference queries of the evaluation | None refused as too complex by the new size limit |
| Concurrency | 12 edited queries at once, 3 of them memory attacks: the 9 others were correct. With both slots held by attackers, a third user waited 15 s and got the right answer. 12 parallel edits of one question: all 200 (was L4) |
| Cancel and shutdown | Cancel took effect in 0.05 s, and the query processes were idle afterwards. With the application killed during 4 kinds of query, no query process was left after 0.5 s |
| Summary check | 90 false and 45 true statements, on 9 result shapes (N1) |
| Charts | 26 results on both screen sizes. The positions of bars and points were read from the page and compared with the data: all correct. 46 PNG files saved, 30 of them inspected |
| Anomaly detection | Ground truth 21 of 21, 5 of 5 and 10 of 10. 20 generated or changed files |

## Earlier findings
### Phase 3
| Finding | Status | Evidence |
|---|---|---|
| H1 Result in another user's question | **Fixed** | Both original cases, plus: dataset deleted during an edited query, pin refreshed during unsharing and deletion, dataset deleted during a question's scan. Numbers are never reused, the late writer gets 409, Bob's answer is unchanged, and no files or rows remain |
| H2 Chained aliases | **Fixed** | 17 links and five nested star queries are refused at once |
| H3 Nested `replace` | **Fixed** | Stopped at 1.5 GB after 2.4 s. Also with `regexp_replace`, `concat` and doubling through a chain of CTEs |
| H4 Wrong overall percentage | **Fixed** | The average of percentages is no longer offered, and the sentence is refused |
| M1 Real model answers a different question | **Partly** | The department question is now refused with the right reason. "Biggest drop" still gets another answer without a note (see P5-H4). The follow-up question was not repeated |
| M2 Ordinary requests refused as writes | **Partly** | "Create a table of…", "Create a view of…" and "Remove cancelled orders and show…" work. Still refused: "Remove outliers from the data and show the average revenue" and "Clear winner by orders?" (both from the first report), also "Clear overview of the data please" and "Update me on the orders table". `nl2sql/router.py:10` and `:19` |
| M3 Time differences | **Fixed** | "2 days 04:35:00" in the result, the CSV and the summary |
| M4 Cancel hides a finished result | **Fixed** | Status `ANSWERED`, rows and template summary are kept |

### Phase 4
| Finding | Status | Evidence |
|---|---|---|
| H1 False statements shown as verified | **Not fixed** (better) | The statements of the first report are refused. New ones are accepted: see N1 |
| H2 Negative values in stacked columns | **Fixed** | Two results with mixed signs: every segment has the right side and length |
| H3 PNG with several series | **Fixed** | Chart, legend, axis title and note are in the image on both sizes |
| H4 Percentages 100 times too large | **Fixed** | 0.4, 0.8 and 0.2 are shown as plain numbers; 3.8 as 3.8%. Unclear cases carry no % sign |
| M1 Number columns treated as labels | **Partly** | `orders_this_month`, `this_year` and `hours` are charted. `delivery_day` still gives a table only and "The result has 4 rows." (`charts/spec.py:25`) |
| M2 Empty columns cause an error | **Fixed** | Both cases give a table and a sentence |
| M3 Identifiers as amounts | **Fixed** | Revenue by customer name. With only id and revenue: revenue by id |
| M4 "Jan 2025" in alphabetical order | **Fixed** | Calendar order on both sizes |
| M5 First day of a month shown as the month | **Fixed** | "2025-07-01: revenue is 288,703.28"; hours are labelled as hours |
| M6 Chart title not checked | **Mostly fixed** | "Revenue fell 50% in 2019" and "South dominates" are replaced. A title with the wrong measure is kept: "Profit by region" above revenue (`narrative/wording.py:42`) |
| M7 Single records as a trend | **Fixed** | "Revenue ranges from … to …" |
| M8 Missing periods invisible | **Fixed** | Gaps in the line, empty places for columns, and the note "No data for 7 months" |
| M9 Overlapping text | **Fixed** | No overlapping labels in 26 charts on both sizes; the legend is above the plot |
| M10 Cut-off results without a note | **Fixed** | "Only the first 10,000 rows of the result are included" on the page and in the PNG |
| M11 First measure hides the others | **Fixed** | Table only for one row with mixed scales. For months with orders and revenue the first one is drawn, with a note |

### Phase 5
| Finding | Status | Evidence |
|---|---|---|
| H1 Outliers by region hidden | **Fixed** | All six are listed |
| H2 One mistyped date | **Fixed** | Spike and drop are found, the date is reported, and a note says that the row was left out |
| H3 All-clear when nothing was checked | **Partly** | The original questions now say "This could not be checked" with the reason. Seven other cases still get the all-clear, and the automatic scan still has no note: see below |
| H4 Ordinary question with "drop" | **Partly** | "Which month had the biggest drop in revenue?" now goes to the query. The real model then answered "In October 2025, the total revenue was 9,612,578.81" (the highest month), marked verified. The biggest drop was February, by 2,534,864.62. Questions such as "Did revenue drop after June?" still go to the scan prompt (routing checked only) |
| M1 Same problem reported again | **Partly** | Charts and text agree now, and the link to the findings keeps all 9. The daily-revenue question still raises the list from 28 to 34 findings |
| M2 Dismissed findings come back | **Fixed** | "No new anomalies were found. 9 dismissed findings are not listed." |
| M3 Number of orders per day | **Fixed** | Rows per day are checked |
| M4 False statement on percentages | **Fixed** | No finding on the growth column |
| M5 Day without rows | **Fixed** | "Total amount on 2024-03-31 was 0, well below the expected range" |
| M6 Error page after a re-import | **Fixed** | 409 "The data of this finding is not available right now." |

**P5-H3, remaining cases (High).** Each question below was answered "No anomalies were found. Every value is within the range that the rest of the data suggests.", without a note:
1. Amount by region: North about 100, South 199 times 50 and one 5,000.
2. Amount by region: East has 18 rows of about 10 and one of them is 95. Groups below 20 rows are skipped.
3. Daily amount by region: South has only 10 days, nine of 50 and one of 9,000.
4. Typing errors: 100 rows, one "Nroth". A label in one row of a small file cannot be found by this rule.
5. Typing errors in a file of 12 rows, again with one "Nroth".
6. Impossible values: 15 rows with the date 2099-01-15 and a discount of 900%.
7. Gaps: 90 daily rows, 10 in a row empty.

Also, the automatic scan of 1,000 quantities (80% are 1, one is 500) beside a normal price column has no note. The page says "Nothing to look at. The scan left no open findings." This is a case of the first report.
- Expected: "could not be checked" or "parts that could be checked", with the reason.
- Cause: the group and series checks count as done when one group was checked (`anomaly/detectors/numeric.py:131-137`, `anomaly/runner.py:260`). Other detectors leave early with an empty `Report()` and no `skipped` (`anomaly/detectors/quality.py:83, 131, 164, 202`). Skipped columns become notes only for a chosen measure, or when nothing at all was checked (`anomaly/runner.py:149`). The sentence itself is at `services/question_runner.py:310`.

## New findings
### High
**N1. The summary check still accepts most false statements.** `backend/app/narrative/claims.py`, `backend/app/narrative/wording.py`
- 64 of 90 false statements were accepted, and 11 of 45 true ones were refused. They are chosen attacks, not a sample of what the model writes. Five were also sent through the app with a scripted model and stored as `LLM_VERIFIED`.
- Steps: ask for revenue by month or by region, with one of these as the model's summary. Expected: refused. Actual: accepted.

| Kind | Accepted examples | Cause |
|---|---|---|
| Rise or fall of one period | "Revenue rose in August" (it fell from 560 to 490; only the first-to-last change is positive). "Revenue increased in January 2025" (the first month) | `claims.py:258-262`: naming only the first or last period is enough |
| Two measures | "Revenue fell while orders rose" (the reverse is true). "Both revenue and orders increased" | `claims.py:298`: any measure with that direction will do |
| Wrong measure | "South had the highest profit at 8,120,000", "South had 8,120,000 orders" (the result holds revenue) | `claims.py:96`: with one measure, the words are not compared |
| Verbs and nouns not listed | "Mouse surpassed Laptop", "West tops the ranking", "Revenue hit a record high in February", "Revenue plunged", "soared", "tumbled", "All departments made a profit" (two made a loss) | `wording.py:11-33` is a list of forbidden words; what is not on it passes |
| Short negations | "South didn't have the highest revenue" | `wording.py:33` has "not", but not "n't" |
| Repeating the question | "South made more than 10,000,000" and "Yes." to "Did West beat South?" | `claims.py:191` accepts any number of the question after "more than" |
| Wrong period | "On 2025-07-01 South made 8,120,000" (the quarter's total) | `claims.py:174`: any date of the query is accepted |

- True but refused: "In total, 4,515 units were sold", "Total revenue over the 8 months was 3,995", "Revenue fell from 610 in May to 490 in August", "In South, Dock made 400 and Mouse made 350". This only costs a retry or the template.
- Suggestion: a longer word list will not close this. Let code write the sentences and let the model only choose among them, or accept only sentence patterns that are fully understood. Until then, do not call the text verified.

### Medium
**N2. A small query with very long texts gets around the memory limit and blocks everyone's changes.** `backend/app/engine/query_process.py:27, 73`, `backend/app/services/question_runner.py:407-410`
- Steps: run this as edited SQL, with two texts of 1,500 letters (3,170 characters in all): `SELECT concat(region,p,p,p,p,p) AS name, r FROM (SELECT region, replace(replace('a','a','<1500 x a>'),'a','<1500 x z>') AS p, r FROM (SELECT region, SUM(revenue) AS r FROM sales GROUP BY 1))`.
- Expected: refused as too large. Actual: accepted. The reply has 150 MB for 6 rows and took 16 to 47 s, although the limit is 15 s. Over three runs with growing texts the application grew from 357 to 1,833 MB. The metadata database grew by about 380 MB and did not shrink after the analysis was deleted. Opening that analysis sends 150 MB again.
- While the result is stored, another user's "new analysis" waited 13.3 s. After 15 s such requests would fail as busy (not reached in the test).
- Cause: results of up to 100 MB pass, without a limit per cell. The texts are then copied into the result, the chart, the facts and the summary, inside one write transaction.
- Suggestion: cut cells at a few thousand characters in the query process, lower the total to a few MB, and prepare the chart and facts before the transaction.

### Low
- **N3.** If an analysis is deleted while its question scans, the scan stays `RUNNING` until the next restart. It is not listed anywhere. `services/question_runner.py:316`: `still_there` raises after the scan, outside the `try`.
- **N4.** Cancelling a question during its scan does not stop it. The question is `CANCELLED`, but 63 rows and a scan number are stored in it, and the findings are added to the dataset's list. `services/question_runner.py:314-322` does not check the status.
- **N5.** On a shared dataset, `GET /anomaly-runs/{id}` of another user's question gives 404, but `GET /datasets/{id}/anomalies?run={id}` gives 200 with its findings. The findings are visible to that user anyway; the link to the question's scan is not meant to be. `services/anomalies.py:162-166`
- **N6.** A result with one empty series name (channel "Web" and empty) has no chart at all, because empty values are not counted as a series. `charts/spec.py:121`
- **N7.** Two comparable measures, such as orders this month and last month, start as a chart of the first one only. No note says that the other is left out. "Grouped columns" is offered.

## Real model
- "How many orders did each region have last month compared with the month before?" is still answered wrongly, and the summary is marked verified: "North had the highest orders last month with 10,488". 10,488 is the quantity sold in September; the number of orders is 1,608. The "month before" column holds the neighbouring region's value. The summary matches the result, but the SQL is wrong. Nothing on the card warns the reader. One run.
- In the reference question the model's own summary was not accepted, so the template was shown. Its text was not recorded.

## Not tested
- The complete pytest suite, ruff, mypy, eslint and vitest.
- More than four real questions, so how often the real model writes a false summary is unknown. The follow-up question of P3-M1 and the percentage question of P3-H4 were not asked again with the real model.
- The Low findings of the three reports, except where mentioned.
- Two users with the real model at the same time, and a re-import during a question.
- A SQL length above the default of 4,000 characters, which an administrator can allow.
- A real phone, Safari, Firefox, screen readers, Docker, CI and Linux.

Note on the test itself: `frontend/node_modules` in the copy is a junction to the live repository. Vite's preview server left one small file there, `.vite/lock/7231a4b0e2992e8d.json` (harmless). It was not deleted, because nothing may be deleted through the junction. Builds and Playwright's web files went into the copy. No source file was changed.
