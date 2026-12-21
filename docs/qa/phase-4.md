# QA report: Phase 4 (Charts and verified narrative)

Independent test of a frozen copy, 2026-12-13, on Windows 11 with Python 3.12 and Chromium. Only reproduced behaviour is listed as a defect. The machine was busy with other testers and a local model, so slowness is not reported.

## Verdict on milestone M4: Fail
The two reference questions work. With the real model both gave a correct chart and a correct summary, and the results match the workbook exactly.

The promise behind M4 does not hold beyond them. The check proves that a number exists somewhere in the result, not that the sentence is true. On its third question the real model wrote "East had the most orders with 8,011, followed by North with 10,488", and the app stored it as `LLM_VERIFIED` (H1). Two chart types also show wrong values (H2, H4), and PNG export fails for every chart with more than one series (H3).

## What was executed
| Check | Result |
|---|---|
| pytest, ruff, mypy | 592 passed; clean; clean |
| vitest, eslint, prettier, tsc | 18 passed; clean |
| Playwright (ports 8104/3104) | No full run was green: 13 of 19 passed, then 12 of 17 without the chart test. Every failure was a wait running out at 100% CPU, mostly the 5 s wait after sign-in. Each of the 19 tests passed in at least one run; the three phone tests that failed twice passed later (wait limit raised to 60 s in the copy). Repeat on an idle machine |
| Real model, "What was the total revenue by region last quarter?" | Bar chart, proposed by the model. `LLM_VERIFIED`: "The total revenue by region last quarter was highest in South at 8,252,478.62 and lowest in Nroth at 4,164.57. The total revenue across all regions was 26,500,159.19." All three numbers correct |
| Real model, "Show monthly revenue as a trend" | Line chart, proposed by the model. `LLM_VERIFIED`: "Monthly revenue showed a slight increase from January to October, with the highest revenue in October at 9,612,578.81 and the lowest in February at 6,642,670.34. The total revenue for these months was 84,103,974.21." Correct |
| Real model, "How many orders did each region have last month compared with the month before?" | **False summary marked `LLM_VERIFIED` (H1), no chart (M1).** The SQL was also wrong: `LAG` over regions instead of the month before |
| Both reference results against openpyxl | 51,742 rows; 5 regions and 10 months; 0 differences |
| 80 false statements given to the verifier | 54 accepted, 26 refused. These are chosen attacks, not a sample of what the model writes |
| 35 true statements given to the verifier | 29 accepted, 6 refused (L1) |
| Template summaries, about 65 result shapes | Correct for one cell, negatives, zeros, booleans, gaps, 10,000 rows and no rows. Other shapes: findings below |
| 6,000 random results, all 9,127 allowed charts built | No exception. Rows in the chart always equal rows of the result (histograms and one-row charts not compared) |
| Wrong model proposals | Unknown column, text as measure, unknown type and swapped roles are discarded and the rules decide |
| `PUT /questions/{id}/chart` | Wrong type, column or measure refused (400 or 422); no sign-in 401 |
| 58 questions through the app with a scripted model, 1366x820 and 390x844 | Every chart screenshot inspected. No sideways page scroll, no script errors, no requests to other hosts. HTML in labels is shown as text |
| Tooltips | 7 charts on both sizes, and a scatter on the phone (the desktop pointer path hit no point). Values match the rows, except percentages (H4). Months stay correct in Los Angeles and Kiritimati time |
| PNG export | 13 charts on both sizes: the 9 with one series are correct, the 4 with several are broken (H3) |
| Month and weekday names | Ordered by calendar. "Showing top 30 of 40 categories" is correct |

## High
**H1. False statements are shown as verified.** `backend/app/narrative/service.py:24, 27-50`, `backend/app/narrative/numbers.py:30-35, 68`
- Steps: ask the third real question above. Result rows: East 8,011, North 10,488, South 9,524, West 6,586. Expected: the draft is refused. Actual: "East had the most orders with 8,011, followed by North with 10,488", `LLM_VERIFIED`. North had the most.
- Also accepted through the full app, with a scripted summary:
  - "West was highest with 4,938,012.24 and South was lowest with 8,252,478.62."
  - "North earned more than South."
  - "Revenue fell by 4.7% between 2025-01 and 2025-10." (it rose)
  - "Revenue peaked at 9,612,578.81 in February 2025." (October)
  - "... because of a weak marketing campaign." (invented cause)
- Also accepted by the verifier alone:
  - Wrong owner: "West made 6,623,998.66" (the average of all regions), "Central was lowest at 4,938,012.24" (no such region).
  - Lost sign: "North made a profit of 120.5" (it is -120.5).
  - Swapped measures: "South had 500 orders and a profit of 12."
  - Numbers from the SQL or question: "South had 1000 orders" (from `LIMIT 1000`), "South made 10,000,000" (from "more than 10,000,000?").
  - Invented units: "€8,252,478.62".
  - Words outside the list: "ninety percent", "thirty regions", "a third". "4x" and "9e6" are not seen as numbers.
- Small numbers match by chance. On a result with 30 rows and two measures, "Orders grew N%" was accepted for 33 of the 99 values from 1 to 99.
- Cause: a number passes if it matches any fact, sign ignored, or any number in the question or SQL. Words such as highest, rose and more are never checked. The owner check only covers clauses that name exactly one known label, and it accepts totals and averages for any label.
- Suggestion: let code write the claims (highest, lowest, change) and let the model choose among them, or refuse drafts with ranking, direction, comparison or cause words that the facts do not confirm.

**H2. Stacked columns draw negative values wrongly.** `frontend/src/charts/ChartRenderer.tsx:201`, `backend/app/charts/spec.py:143`
- Steps: profit by region and product with South: Dock 400, Mouse -200. Choose "Stacked columns". Expected: Mouse below zero. Actual: Dock ends at 200 and Mouse is drawn from 200 to 400, as if positive. North (Dock -500, Mouse 300) shows Dock ending at -200 and Mouse from -200 to -500. The tooltip gives the right numbers.
- Cause: the stack has no sign handling (Recharts needs `stackOffset="sign"`), and the server offers this type for negative values.

**H3. PNG export of a chart with several series contains only a giant legend swatch.** `frontend/src/components/ChartPanel.tsx:57`
- Steps: show monthly revenue by region and choose "Download chart as PNG", on desktop or phone. Expected: the chart. Actual: a tall white image with one coloured block. Same for grouped and stacked columns: 4 of 4 multi-series charts on both sizes. No error is shown.
- Cause: `[data-chart] svg` finds the first SVG, which is the icon in the legend. The legend is also HTML outside the chart's SVG, so it will be missing even when the right SVG is used. The existing E2E test only exports a one-series chart.

**H4. Small percentages are shown 100 times too large.** `backend/app/charts/spec.py:161-163`
- Steps: a result `return_pct` with 0.4, 0.8 and 0.2, already in percent. Expected 0.4%, 0.8%, 0.2%. Actual: columns, labels and tooltip show 40%, 80%, 20%. A single value 0.6 is shown as "60.0%" next to the summary "The result is 0.60."
- The reverse also happens: fractions 0.4, 1.2 and 0.2 in `growth_share` are drawn as 0.4%, 1.2% and 0.2% instead of 40%, 120% and 20%.
- Cause: the scale is guessed from the largest value. `_pct` and `_percent` names normally hold 0 to 100. If the scale is unclear, show the number without a % sign.

## Medium
**M1. Whole-number columns with "month", "year", "day" or "hours" in the name are treated as labels.** `backend/app/charts/spec.py:20, 75`
- Steps: region, `orders_this_month`, `orders_last_month` for four regions. Expected: a chart. Actual: table only, and the template says "The result has 4 rows." Same for `last_year`/`this_year`, `hours` and `delivery_day`. The real model used `orders_last_month` and got no chart.
- Cause: the name pattern matches anywhere in the name, for whole numbers with up to 12 distinct values.

**M2. An all-empty column turns a computed answer into an error.** `backend/app/narrative/facts.py:79`, `backend/app/charts/spec.py:284-285, 358`
- Steps: (a) two or more rows whose only date column is empty, plus a number; (b) one number column with 30 or more rows, all empty. Expected: the table and a plain sentence. Actual: the question fails with "Something went wrong while answering."
- Cause: (a) `ordered[0]` on an empty list; (b) the rules choose a histogram, which then raises `InvalidChart`, and nothing catches it.

**M3. Identifiers are charted and summarised as amounts.** `backend/app/charts/spec.py:74-78`
- Steps: `customer_id`, `customer_name`, `revenue` without a model proposal. Expected: revenue by customer. Actual: the chart "Customer id by customer name" and "Customer E is highest at 1,004".
- With `customer_id` and `revenue` only: 5 rows give no chart and "Customer id ranges from 1,000 to 1,004 ... with an average of 1,002"; 12 rows give a scatter of revenue against the id.

**M4. Months written as "Jan 2025" are in alphabetical order.** `frontend/src/charts/data.ts:80-84`, `backend/app/charts/spec.py:56-64`
- Steps: `strftime(order_date, '%b %Y') AS month`. Expected: January to October. Actual: Apr, Aug, Feb, Jan, Jul ... The line type shows a false trend. "Q1 2025, Q2 2024, Q3 2024" is also wrong.
- Cause: the column counts as ordered, but only bare month and day names are recognised; the rest is sorted as text.

**M5. A day that is the first of a month is labelled as the whole month.** `backend/app/charts/spec.py:329-334`, `backend/app/narrative/facts.py:45`
- Steps: revenue for 1 July 2025. Expected "2025-07-01". Actual: "2025-07: revenue is 288,703.28." July's revenue is 8,097,315.
- Hourly values on 1 July: every label on the axis is "Jul 2025", and the summary says "From 2025-07 to 2025-07".
- Cause: if all dates fall on day 1, the unit is "month". The time of day and single dates are not considered.

**M6. The model's chart title is not checked.** `backend/app/charts/spec.py:194, 357`
- Steps: the model proposes the title "Revenue fell 50% in 2019" for revenue by region. Actual: shown above the chart and used for the PNG. It is kept even when the proposed chart itself is discarded. Expected: the same number check as the summary, or the built title.

**M7. Single records are summarised as a trend.** `backend/app/narrative/facts.py:77-83`
- Steps: `SELECT order_date, revenue ... WHERE region='East'`. Actual: "From 2025-01-01 to 2025-09-17, revenue went from 903.72 to 1,918.71 (+112.3%)". These are two arbitrary sales among many on those days. Cause: dates are not required to be unique, as they are for charts.

**M8. Missing periods are invisible on time charts.** `frontend/src/charts/ChartRenderer.tsx:92-98`
- Steps: January, February, March, August, December. Actual: equal distances and no note, so five months look like one. Cause: dates are drawn as categories.

**M9. Text overlaps in charts.** `frontend/src/charts/ChartRenderer.tsx:81-82, 86, 136-150, 174-177`
- Phone, 5 columns with names of 10 or more characters ("Customer A"): the labels are printed over each other and cannot be read. Labels tilt only above 6 columns.
- Phone, 8 series: the legend needs three lines and covers the top of the plot. Its height is fixed at 48 pixels.
- Both sizes, several series: the vertical axis title is printed over the legend ("Profit" over "Dock").

**M10. Charts of cut-off results do not say so.** `backend/app/charts/spec.py:343`
- Steps: `SELECT revenue FROM sales` (51,742 rows, cut at 10,000). Actual: "Distribution of Revenue" with no note. The scatter says "a random sample of 2,000 of 10,000 points". The summary mentions the limit, but the chart and its PNG do not. Cause: the chart code is not told about truncation.

**M11. The first measure decides which others are hidden.** `backend/app/charts/spec.py:228-236`
- Steps: one row with returns 0, orders 40, revenue 100. Actual: an empty chart titled "Value" and "Not shown because the scale differs: Orders, Revenue". If the first measure is 0, all others are dropped.
- One row with revenue, orders, average price and largest quantity gives a chart with a single column. A table or tiles would be better.

## Low
- **L1.** True sentences that are refused: "beat the other three regions", "31% of the total", a correct difference, a list of names followed by a list of values, "the second half of 2025", and correct values from row 31 on. This only costs a retry or the template.
- **L2.** Week, day-of-month, hour or year numbers with more than 12 values are offered only as a scatter, with "Week ranges from 1 to 44 ... average of 22.50" (`spec.py:75`).
- **L3.** Equal values: "North is highest at 7; North is lowest at 7" (`templates.py:26`).
- **L4.** One filled value of two: "V ranges from 2 to 2 across 2 rows".
- **L5.** A single date or text gives "The result has 1 row." instead of the value, for example for the latest order date (`templates.py:13`).
- **L6.** 0.999 and 0.9951 are summarised as "highest at 1.00; lowest at 1.00".
- **L7.** A change from -10 to 20 is reported as "+300.0%".
- **L8.** Template percentages have no % sign: "0.55" beside a chart showing 55%.
- **L9.** Long names are cut after 15 characters, so similar products all read "Ergonomic adjus…", even on a wide screen (`data.ts:93`).
- **L10.** Phone: the tooltip of horizontal bars is cut off at the right edge when the name is long.
- **L11.** Series colours 2 and 8 are nearly the same blue (OKLab difference 4.8 of 100; `data.ts:6`).
- **L12.** The legend is alphabetical, the columns are not (legend Cost, Margin, Price; columns Price, Cost, Margin).
- **L13.** Percentage axes are rounded to whole numbers: ticks "0%, 0%, 1%, 1%, 1%". An all-zero chart has an axis up to 400%.
- **L14.** The monthly line starts at 6.3M, not 0, so a 28% dip looks like a fall to nothing.
- **L15.** Histogram ranges share their edges ("0 to 2", "2 to 4"), so it is unclear where 2 belongs.
- **L16.** Titles are cut at 100 characters in the middle of a word, and squeezed until hard to read in the phone PNG.
- **L17.** A malformed proposal (`y: 5`, `x: ["region"]`, `series: {...}`) raises `TypeError` in `charts.choose` instead of being discarded. Called directly only; the reply schema normally prevents it.

## Not tested
- More than three questions with the real model, so how often it writes false summaries is unknown.
- Performance.
- A real phone, Safari, Firefox and screen readers.
- Anomaly charts (bands, flagged points), which belong to Phase 5.
- Docker and CI.

## Note on the test itself
`node_modules` in the copy is a junction to the live repository. Running `tsc` and `vitest` in the copy therefore updated cache files there: `frontend/node_modules/.cache/tsbuildinfo`, `.vite-temp` and `.vitest-cache`. No source file or package was changed. If `tsc -b` behaves oddly, delete `tsbuildinfo`.
