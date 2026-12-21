# QA report: Phase 2 (Import and profiling)

Independent test of a frozen copy, 2026-12-13, on Windows 11 with Python 3.12.9 and Chromium. Only reproduced behaviour is listed as a defect. The machine was busy with other work (80 to 100% CPU), so times are upper bounds.

## Verdict on milestone M2: Pass with issues
All sample files (`sales_2025`, `expenses`, `hr`, `orders`) import correctly: totals excluded, types right, warnings shown, and they can be browsed. However, other ordinary files are imported **wrongly with no warning and no review step** (H1 to H4). Fix these before Phase 3 builds answers on this data.

## What was executed
| Check | Result |
|---|---|
| pytest | 147 passed, **1 failed**, 91% coverage. `test_names_are_always_unique_and_usable` is flaky: it exceeded Hypothesis' 200 ms deadline in 3 of 5 runs (likely the first, uncached DuckDB keyword lookup, on a busy machine) |
| ruff | **fail**, 6 import-order errors (M1) |
| mypy, eslint, prettier, tsc | pass |
| vitest | 4 passed (one file, formatting only) |
| Playwright (ports 8202/3202) | 11 passed |
| Sample files, cell by cell against openpyxl | `sales` 51,742, `expenses_2025` 1,502, `vendors` 40, `budgets` 5, `employees` 320, `departments` 8 rows: 0 differences. `orders`: 800 rows, dates and sum 1,593,319.63 match |
| Profile statistics against own calculation | Null and distinct counts, min, max, mean, median, standard deviation and histogram totals match for every column of the three workbooks (Python `statistics`, not pandas) |
| Round trip of 3,000 random rows (quotes, newlines, delimiters) | 0 differences |
| About 110 generated CSV and XLSX cases | findings below. Correct: four delimiters, UTF-8/BOM/UTF-16/cp1252/cp1251/Shift-JIS, keyword and duplicate headers, injected instructions, header-only, single column, all-null, 200 columns (201 refused), 100,000 distinct texts, 30-year dates, hidden sheets, uncalculated formulas |
| Access | 12 calls by another user: all 404 on a private dataset. Shared: reads 200, changes 403 |
| State changes | 10 parallel confirms: one 202, nine 409. Type, date order, header and exclusion overrides work; re-import keeps descriptions |
| Server killed while parsing, loading and profiling | every import finished after restart; row count and sum correct |
| Data browser | sort, paging and filters correct; SQL in parameters refused or treated as text |
| 1,000,000 rows, 7 columns, 49.7 MB | rows, sums and nulls exact. 4 min 52 s in total (M9). Peak memory 0.9 GB in a separate run. API meanwhile: median 0.21 s, p95 0.82 s, worst 2.15 s |
| UI at 1366x820 and 390x844 | own scripts; 11 screenshots inspected; no requests to other hosts |

### Phase 1 findings
Fixed and verified: H1, H2, H3, MED2 to MED9 (MED6 through the API only; the browser size check was read, not run). MED8 still answers 500 under a held lock, but leaves no file behind.
- **H4 (CI): partly fixed.** mypy and `npm test` pass; ruff still fails (M1).
- **MED1 (database locked): partly fixed.** Up to 30 simultaneous logins and 25 uploads succeed, and other users' writes no longer fail. 40 logins gave 2 x 500, 60 gave 8 to 11, 50 uploads gave 10 to 14, each after more than 15 s. The section 11.2 retries are still missing. Low risk for a handful of users.

## High
**H1. Totals rows with any extra word are imported as data, so sums double.** `backend/app/importer/structure.py:12-13, 125-129, 181-184`
- Steps: upload `Region,Revenue / North,100 / South,200 / East,300 / Total revenue,600`.
- Expected: the last row is excluded (section 9.1.1: label *or* numbers equal to the column sums). Actual: 4 rows, sum 1,200, no warning, imported without review.
- Same with `Grand Total (USD)`, `Overall total`, `Summe`, and `Total sales` in a workbook.
- Cause: a filled row must match `_TOTAL_ONLY` exactly, and the column-sum check is skipped whenever the row has text. The subtotal warning uses the same strict pattern.

**H2. Decimal commas with three digits become numbers 1,000 times too large.** `backend/app/importer/types.py:157, 160-169`
- Steps: upload `item;weight` with `0,125` to `0,144`. Expected 0.125. Actual: whole numbers 125 to 144, no warning, no review.
- The reverse also happens: `1.037;2.074;...` in a semicolon file (German thousands) is read as 1.037 without a warning.
- Cause: values with exactly three digits cast no vote, so the point style wins. `0,125` is unambiguous, and an undecided file should at least warn. Choosing the comma style by hand gives the right result.

**H3. One stray quote silently swallows rows.** `backend/app/importer/sniff.py:123`
- Steps: 1,000 rows `n,"n in",n`, with row 200 written as `200,"5 in,200`. Expected: a warning or an error. Actual: 999 rows, no warning, imported without review. Item 200 gets the price of item 201, and item 201 is gone.
- With no later quote in the file, everything after the stray quote is lost: 3 of 20,000 rows were kept, and the only message was "1 rows have too few or too many fields".
- Cause: the CSV reader is not strict, and rows are not compared with the physical lines. Suggest warning when a quoted field spans many lines or the file ends inside quotes.

**H4. Excel amounts in euros, pounds or pesos are labelled USD.** `backend/app/importer/pipeline.py:214, 223`
- Steps: a workbook column with Excel's euro format `[$€-2] #,##0.00`. Expected EUR. Actual "USD", shown in the review and overview, without review.
- Same for `[$€-407]`, `[$£-809]`, `[$₱-3409]` and `[$CAD]`.
- Cause: the code looks for `$` first, and Excel writes every currency as `[$symbol-locale]`.

**H5. Phone: the overview scrolls sideways when a header or text value is long.** `frontend/src/pages/Overview.tsx:91`
- Steps: at 390x844, open a dataset with the header `Total net revenue after returns` (31 characters). Expected no overflow (NFR-12). Actual 49 px; 149 px at 43 characters, 183 px at 59; 95 px with 60-character text values. The edit dialog also opens partly off screen.
- Cause: the same as Phase 1 H1. The column grid has no `grid-cols-1`.

## Medium
**M1. CI would still fail on ruff.** `backend/app/db.py:8`, `scripts/seed_demo.py:13`, `tests/backend/conftest.py:11`, `tests/backend/integration/test_import.py:1`, `tests/backend/unit/test_import_structure.py:1`, `tests/backend/unit/test_import_types.py:1`
- Steps: run the CI command from the repository root. 6 x I001. The live repository also failed at the time, with 8.

**M2. Very large numbers fail the whole import with a generic error.** `backend/app/importer/types.py:202-204, 258`
- Steps: upload `part,qty` with `A,1E+20` and `B,5` (also `6.02e23`, or such numbers in Excel). Expected decimals. Actual: `FAILED`, "Processing failed unexpectedly. The error was logged."
- Cause: they count as whole numbers, then overflow `Int64`.

**M3. Above 100,000 rows, rare values are changed without a warning.** `backend/app/importer/types.py:175-180, 198`
- Steps: 400,000 rows, three of them with code `01234` and timestamp `2025-01-05 13:45:00` after row 250,000. Expected text and date-time. Actual: `1234` and `2025-01-05`, no warning about either column. Decimals missed the same way become NULL (with a warning) instead of making the column decimal.
- Cause: the type comes from a sample and the rest is not re-checked while converting.

**M4. Mixed `10%` and `10` in one column give 0.10 and 10.** `backend/app/importer/pipeline.py:231`
- Steps: ten values `1%` to `10%`, then ten plain values 11 to 20. Actual: 0.01 to 0.10, then 11 to 20, unit "%", no warning. Cause: `%` is removed from the mixed-unit check.

**M5. Headers that are years or months are treated as data.** `backend/app/importer/structure.py:38-41, 53-60`
- Steps: `Region,2023,2024,2025` or `Region,Jan 2025,Feb 2025`, also as Excel numbers or dates. Expected: row 1 is the header. Actual: "No header row was found"; columns are named `column_1…` and the header becomes a data row, adding 2,023 to that column's sum. Choosing "Row 1" by hand works.

**M6. A text placeholder in the first data row makes that row the header.** `backend/app/importer/structure.py:63-91`
- Steps: header `Name,City,Team,Score`, first row with Score `N/A`, then numbers. Actual: columns are called `al`, `paris`, `red`, `n_a`; the real header is listed as "Above header"; no warning. The review step does open.

**M7. Overflowing fields can be joined into a new number.** `backend/app/importer/pipeline.py:168`
- Steps: 100 rows of `region,revenue,qty`, one written as `X,1,500,250` (unquoted 1,500). Actual: revenue 1, qty **500250**. Only the general ragged-row warning appears. Cause: the parts are joined with a space, which is also a thousands separator.

**M8. Every open progress stream holds a database connection.** `backend/app/api/v1/imports.py:55`, `backend/app/db.py:29`
- Steps: open N streams of `/events` during an import. 14: fine. 18: `/auth/me` took 31 s. 40: errors 500, and **the import itself failed** with "Processing failed unexpectedly".
- Cause: the request's session stays open for the whole stream and the pool has 15 connections. The job then gets a pool `TimeoutError`, which is not retried.

**M9. Import speed misses the target of 2 minutes for 50 MB (NFR-4).** `backend/app/services/imports.py:60-100`
- Measured: 115 s reading, 117 s reading again, 57 s loading and profiling, total 4 min 52 s on the busy machine. CPU time alone: about 82 s per read plus 48 s to load, or 210 s. Every import parses the file twice. `sales_2025.xlsx` (51,742 rows) took 50 s plus 42 s. Measure again on an idle machine.

**M10. After "Keep previous import", the page shows the discarded settings.** `backend/app/services/imports.py:155-162`
- Steps: import with the ambiguous-date warning, re-import with "No header", then discard. Actual: the data is the old version, but the overview shows the discarded warnings (`NO_HEADER`, `MIXED_TYPES`), the date warning is gone, and Import settings shows "No header". Only the options are restored, not the warnings or the preview.

**M11. Choosing "Whole number" for long account numbers changes them silently.** `backend/app/importer/types.py:243-258`
- Steps: set a column with `1234567890123456789` to whole number. Actual: 1234567890123456768, and `9007199254740993` becomes `...992`; no warning. Cause: conversion through floating point.

**M12. Two-row Excel headers lose names merged downwards.** `backend/app/importer/structure.py:193-198`
- Steps: "Region" merged over rows 1 and 2, beside "2024" over H1 and H2. Expected `region`. Actual: `column_1`, with "1 columns have no name in the header". The group label is used only if the lower cell has text.

## Low
- **L1.** `(-5)` is read as +5 (`types.py:51`).
- **L2.** Phone numbers such as `+639171000000` become whole numbers and lose the plus sign.
- **L3.** Values with more than four decimals can be rounded: 1234567.891234 is stored as 1234567.8912, and 0.0000000001 as 0 (`loader.py:27`).
- **L4.** An "Average" row below the totals stays in the data, and a totals row followed by five notes is kept (with the subtotal warning).
- **L5.** Merged data cells (one "North" over five rows) give one value and four empty ones, without a warning.
- **L6.** A semicolon file with decimal commas *and* commas in every header was split on commas without a warning.
- **L7.** `9999-12-31` is not accepted as a date, so "valid to" columns become text. A column mixing day-first and month-first dates becomes text without a warning.
- **L8.** Space-separated thousands with a decimal comma (`1 101,50`) and Indian grouping (`₹1,23,456.00`) are not read as numbers.
- **L9.** Polish cp1250 text was read as UTF-8 with replacement characters. The encoding warning appears, but cp1250 is not offered in the list. UTF-16 without a BOM is refused as "binary data".
- **L10.** `GET .../rows` returns 500 for `sort=` (empty) and for `page=10000000000000000000`.
- **L11.** A header row beyond the end of the file (999 of 51) is accepted and means "no header". Other invalid options are accepted with 202 and then fail the dataset.
- **L12.** After a failed re-import the page offers only "Read the file again", which discards all corrections. The loaded data can be reached only by doing that and then choosing "Keep previous import".
- **L13.** Table descriptions (FR-IM-9) and the standard deviation (FR-IM-8) exist in the API but not in the UI.
- **L14.** Keyboard: after each correction the focus returns to the page body, so the user starts again from the top.
- **L15.** A file uploaded while the list is still loading is confirmed by a toast but does not appear until reload (seen twice under load).
- **L16.** Wording: "1 rows have", "1 columns have".
- **L17.** 12 correct parallel sign-ins by one user gave 3 x 429, because attempts count before they succeed.
- **L18.** Deep pages are slow on 1,000,000 rows: 5 s at page 20,000 and 7 s when sorted by text.

## Not tested
- Performance on an idle machine, and the 500,000 x 20 file named in NFR-4.
- Workbooks saved by real Excel or LibreOffice; all were written by openpyxl. Excel 1904 dates and very large workbooks.
- A real phone, Safari, Firefox and screen readers.
- Docker, nginx and CI on GitHub.
- Anomaly scan after import, starter questions and everything from Phase 3 on.
