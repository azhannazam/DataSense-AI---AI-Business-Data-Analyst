# QA report: Phase 7 (deployment and documentation)

Date: 2026-12-22. Tested on a clone of commit `c444c97`, on Windows 11 with Docker Desktop. The tester did not build the app. Changes made in the project during the test were not looked at.

## Verdict: M7 is not met yet

Docker and the installation without Docker both work, data is kept, and no way around the guard or the access rules was found. All published figures are right. What stands in the way:

- One High finding: for questions about the lowest values, the summary can say the opposite of the truth (H1).
- AC-26 (demo video) is not met, and the v1.0.0 tag is missing.
- A real phone and use without internet were not checked.

Findings: 1 High, 3 Medium, 9 Low.

## Acceptance criteria

"CI" means the run on GitHub for this commit, which passed in all five jobs (as reported to the tester, not looked up). "Evaluation" means the stored item files, recomputed here.

| ID | Verdict | Evidence |
|---|---|---|
| AC-1 | Met | In Docker, two sample files were imported and 14 wrong files refused, each with a clear message |
| AC-2 | Met | Both files stopped for review and were confirmed. Corrections by the user: CI only |
| AC-3 | Met | Profile and data browser read through the API, 51,742 rows |
| AC-4 | Met | Real model in Docker: revenue by region last quarter, equal to the independent figures in `tests/e2e/journey.ts` |
| AC-5 | Met | SQL, assumptions, row count, table and CSV seen |
| AC-6 | Met | 8 forbidden or unknown statements refused in Docker, security tests passed, 0 violations in the evaluation |
| AC-7 | Met, with L1 | Evaluation: 2 of 3 failed statements repaired, none ended in a made-up answer |
| AC-8 | Met | One question asked back, one declined with a reason. Evaluation: 6 of 8 and 9 of 10 |
| AC-9 | Met | "As a monthly trend instead" kept the quarter and the regions. Evaluation: 4 of 6 |
| AC-10 | Met | Bar and line chart chosen. Switching: CI only |
| AC-11 | **Not met in full** | The numbers match, but a sentence around them can be false (H1) |
| AC-12 | Met | Scan after import, on request, and from a question, with the expected range |
| AC-13 | Met | 9 unusual periods, 6 duplicates, "Nroth" and "SOUTH" found in the sample file |
| AC-14 | Not checked in full | The steps worked through the API. No browser and no phone were used |
| AC-15 | Met in the documents | Every figure recomputed. The evaluation page was not opened |
| AC-16 | Not checked in full | No key or cloud service is needed, and the built pages load nothing from outside. The network was not switched off |
| AC-17 | Met | 26 requests by a second user for private data: all 404 or 403. Admin pages: 403 |
| AC-18 | Met | Checked in Docker with an address where nothing answers |
| AC-19 | Met | Files have the same checksum after all questions. The table has the same number of rows, and its first 200 rows are identical |
| AC-20 | Met, with M1 | Fresh clone, own port. Image layers were partly cached, so a really clean machine was not tested |
| AC-21 | Met | CI |
| AC-22 | Met | CI runs `check_coverage.py` with these limits. Not measured again |
| AC-23 | Met, with L6 | All files that section 14 requires exist |
| AC-24 | Met | Ten sections, screenshots, figures with model, hardware, data version and date |
| AC-25 | Met, with L4 | The limits and thresholds named there were compared with the code |
| AC-26 | **Not met** | No video is linked. Screenshots are |
| AC-27 | Met | The secrets job passed. The data files are synthetic according to their generator and the README |

## High

### H1. "The top three" are the three worst
- **Where:** `backend/app/narrative/sentences.py:48`, `backend/app/narrative/templates.py:29`. An older fault, not from this phase.
- **Steps:** import `sales_2025.xlsx`, ask "Which 3 products had the lowest revenue?" (real model).
- **Expected:** a summary that says these are the three lowest.
- **Actual:** "The top three by total revenue: Keyboard Core (5,678.15), Keyboard Lite (5,377.48), Dock Air (5,117.85)." SQL, table and figures are right. The sentence is the first thing a user reads, and it is false.
- **Also in the stored evaluation:** `follow_up-06` ("And the bottom 3?") has the same sentence. `group_rank-06` ("Which 3 products sold the fewest units?") is counted as correct and says "CRM Lite is highest at 839".
- **Cause:** the sentences describe the rows of the result, and do not know that the query kept only some of them (`ORDER BY … LIMIT`). Decision D27 says that such a sentence "cannot be false about the result". It is true for the result and false for the data.

## Medium

### M1. The README never says how to get the code
- **Where:** `README.md:68-81`.
- **Steps:** follow sections 6 and 7 from the start.
- **Expected:** `git clone …` and `cd …`, as in section 15.3 of the specification.
- **Actual:** after `ollama pull` comes `docker compose up --build -d`, which fails outside the project folder.

### M2. The README's check fails after a correct installation
- **Where:** `README.md:97`.
- **Steps:** follow "Without Docker" up to `python scripts/check_env.py`.
- **Expected:** all "ok".
- **Actual:** "[MISSING] Backend packages", exit code 1, and Ollama is not checked. The command uses the Python of the system, not the one where the packages are. With `backend/.venv/Scripts/python` everything is "ok".

### M3. D32: the misleading message remains for `SELECT *` in a WITH or subquery
- **Where:** `backend/app/nl2sql/guard.py:314`. `named_selects` returns only `*` there, so the helper does not see the columns.
- **Steps:** `WITH a AS (SELECT * FROM orders) SELECT category FROM a JOIN products b ON a.product_id = b.product_id`, where both tables have `category`.
- **Expected:** `AMBIGUOUS_COLUMN`: write the table in front.
- **Actual:** "category is not available in this part of the query; category is a column of orders, products, so read it with FROM or JOIN". Both are already read. The model gets wrong advice, which is the kind of fault D32 was made for.

## Low

- **L1. An unusual statement gives "Something went wrong" (500).** `SELECT (SELECT region, * LIMIT 1) FROM sales` as edited SQL. The SQL library fails inside `qualify` (`guard.py:346`) with an error that the guard does not catch. Nothing runs, so it is safe, but the user gets no reason. Read in the code only: a model's SQL of this kind would not be repaired. Not caused by D32.
- **L2. Other wrong messages of D32** (`guard.py:301-319`):
  - Subqueries without a name: "in more than one table of this query (, ); write … for example .category".
  - `SELECT product_id FROM staff WHERE EXISTS (SELECT product_id FROM orders JOIN products USING (product_id))`: the message blames the inner part, which is right. The fault is that `staff` has no such column.
  - Names given as `a(x, y)`: "x does not exist", although two tables have it.
- **L3. The review in `docs/evaluation.md` leaves things out.**
  - `follow_up-06` (line 55) is called debatable. The false summary (H1) is not mentioned.
  - `ratio-05` (line 53) is "still declined", but the user now reads a piece of the internal message, cut in the middle: "The query cannot be executed because it references a column 'order_date' that is not available … the query should includ".
  - The first SQL of `ratio-05` is described, but the item files do not store rejected statements, so a reader cannot check it.
  - `unanswerable-01` (line 50): the SQL also contained the discount.
- **L4. Outdated texts.** `docs/implementation-progress.md` says that CI has not run on GitHub and that Docker is not installed (lines 12, 26, 87). `docs/project-understanding.md:28` still describes the number check that D27 replaced.
- **L5. Settings without effect.** Without Docker, `HOST`, `FRONTEND_PORT` and `BACKEND_PORT` in `.env` do nothing. `.env.example` does not say so. The README also does not name the address to open.
- **L6. Structure.** `tests/fixtures/` and several files of section 14 (such as `charts/validate.py`, `narrative/numbers.py`, `anomaly/explain.py`) do not exist or were merged. Only some of this is listed as a deviation.
- **L7. Versions are not fixed without Docker.** The README does not use `backend/constraints.txt`, so FastAPI, Starlette and PyArrow were newer than in the Docker image. It worked today.
- **L8. Two useful scripts are not documented.** `create_admin.py --reset-password` is the only help when the administrator forgets the password. `seed_demo.py` loads the samples and works in Docker.
- **L9. "Files without an extension files are not supported."** (`backend/app/services/uploads.py`, `receive`)

## Is the evaluation report honest?

Yes, on the main point. It names 89.9% as the untouched measurement, says that the fix was found with the same questions, and links both runs. Comparing the runs item by item confirms it: only `join-09` changed its SQL or its score. The nine failures are listed completely and judged fairly, apart from L3.

## What was executed

| Check | Result |
|---|---|
| `docker compose up --build -d` in a fresh clone, port 3307 | Healthy after 1 min 38 s, with cached base layers |
| Users in the containers | uid 1000 and uid 101, not root |
| Ports | Only the frontend is published, on 127.0.0.1 |
| `down`, then `up` | Datasets, 51,742 rows, 28 findings, users and checksums unchanged, audit chain unbroken |
| Limits in `.env`: upload size, rows, columns, result rows, query time | All five take effect, with clear messages |
| Ollama out of reach | Import, profile, browser, history, edited SQL, pins, export and scans work. A question fails after 0.9 s with "Ollama is not running" |
| Without Docker: Python 3.12, `npm ci`, both servers | Works. Port 3000 was taken, so Vite used 3001. An import and scan through it worked |
| `npm run build` | Works |
| `tests/backend/security` and `test_scripts.py` | Passed |
| Figures in README section 9 and `docs/evaluation.md` against the item files | All equal: 62 and 63 of 69, each category, 66 first attempts, 56 of 58 charts, 11 of 17 summaries, safety, anomalies at 3.0, 3.5 and 4.0, 17 of 18 requests |
| Relative links in README, `docs` and the results | None broken |
| Guard: about 90 own statements | See M3, L1, L2 |
| Guard: about 20,000 random statements, with and without the D32 helper | Same decision every time. The helper never failed. 12 statements failed in the library, before the helper (L1) |
| Guard: five very long statements | At most 1.4 s, and 1.3 s without the helper |
| Six questions with the real model | Five good answers, one with H1. Another program used the graphics card, so the times (25 to 98 s) say nothing about speed |

## Not tested

- The app in a browser on the Docker images, a real phone, screen readers.
- Use with the network switched off, macOS, Linux, a computer without cached images.
- The complete test suites, lint, types and coverage. They were reported as passed.
- The evaluation page and a new evaluation run.
- The reference answers of the evaluation. They were checked in Phase 6.

The containers, volume and images of this test were removed, and its servers were stopped. Entries in Docker's build cache may remain.
