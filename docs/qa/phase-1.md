# QA report: Phase 1 (Foundation)

Independent test of a frozen copy, 2026-12-13, on Windows 11 with Python 3.12.9 and Chromium. Only reproduced behaviour is listed as a defect.

## Verdict on milestone M1: Pass with issues
Signing in, uploading and seeing the file listed works at 1366x820 and 390x844. On the phone, a file name of about 33 characters or more pushes every card's Delete button towards or off the right edge (H1). No Critical defects. No cross-user access or privilege escalation was found.

## What was executed
| Check | Result |
|---|---|
| Existing backend tests | 17 passed, 90% coverage |
| Existing Playwright suite (ports 8202/3202) | 7 passed (setup, 3 desktop, 3 phone) |
| CI commands: eslint, prettier, tsc, build | pass |
| CI commands: ruff, mypy, `npm test` | **fail** (H4) |
| Schema against section 6.3 | all 26 spec objects present; only `questions` differs (2 extra columns); 13 invalid inserts/updates/deletes all rejected; model columns and nullability match |
| CSRF | 6 of 6 header-less writes refused with 403 |
| Roles | 6 admin calls: 403 as analyst, 401 anonymous |
| Cross-user | private GET/PATCH/DELETE 404; shared PATCH/DELETE 403; `owner_id` in body refused |
| Races that held | 8 parallel setups: 1 created. Same file x20: one 201, 19 x 409. Same username x10: 1 created. Two admins demoting each other: one refused |
| Mixed load, 100 requests, 20 at once (20 MB uploads, writes, reads) | 100 succeeded |
| Hostile uploads | 18 odd file names, 10 CSV bodies, 10 crafted workbooks, 400 mutated workbooks. No path escape; an 810 MB zip bomb was refused; rejected files were cleaned up |
| UI | own browser scripts at 1366x820, 390x844, 360x740; 34 screenshots taken, 12 inspected; no requests to other hosts |

## High
**H1. Phone: ordinary file names make the page scroll sideways and hide Delete on every card.** `frontend/src/pages/Datasets.tsx:132`
- Steps: at 390x844, upload `Regional_Sales_Performance_Report_2025_Q3.csv` (45 characters).
- Expected: the name is truncated, with no sideways scroll (NFR-12). Actual: 103 px overflow and Delete starts at x=440. Overflow was 0 px at 29 characters, 15 px at 33, 52 px at 38 and 737 px at about 130. All cards widen, including short-named ones.
- Likely cause: the one-column grid has no `minmax(0,1fr)` track, so `truncate` never applies.

**H2. Settings: typing a decimal with a zero after the point stores a different number.** `frontend/src/pages/Settings.tsx:205-210`
- Steps: clear "IQR multiplier", type `1.05`, save. Expected 1.05. Actual: "Settings saved", and the stored value is **15**.
- Also: 0.01 becomes 1, 0.05 becomes 5, 3.05 becomes 35, 2.05 becomes 25. Values such as 2.5, 10.5 and 0.2 are fine. Out-of-range results are refused, but in-range ones are saved silently. A rare-category share of 0.01 cannot be typed.
- Cause: the text is converted with `Number()` on each keystroke, so "1.0" becomes "1".

**H3. Datasets cannot be renamed or shared in the UI.** `frontend/src/pages/Datasets.tsx:154-191`
- The only control on a card is Delete. `PATCH /datasets/{id}` works, but nothing in the frontend calls it. Both are in Phase 1 scope and Must requirements (FR-AU-3, FR-IM-11).

**H4. CI would fail on its first run, apart from the known missing folders.** `.github/workflows/ci.yml`
- `npm test`: "No test files found", exit 1.
- mypy: 4 errors (`app/logs.py:26`, `app/jobs/worker.py:93` and `:118`, `app/api/v1/system.py:41`).
- ruff: 3 import-order errors (`alembic/env.py`, `app/api/v1/auth.py`, `tests/backend/conftest.py`).

## Medium
**MED1. Parallel sign-ins cause "database is locked" errors, also for other users.** `backend/app/api/v1/auth.py:47-48`, `backend/app/db.py:38-39`
- Steps: send simultaneous logins. 20 and 30 were fine; 40 gave 10 x 500; 50 gave 8; 60 valid logins gave 11; 120 gave 25. During 60 anonymous logins, an admin's settings save failed with 500 after 5.75 s.
- Cause: the write lock is held while Argon2 runs. Section 11.2's three "DB busy" retries are not implemented, and a busy database is reported as `INTERNAL_ERROR`.
- One burst of 50 uploads also gave 14 x 500. Three later bursts of 50 had none, so that case is intermittent.

**MED2. The login limit can be passed with parallel requests.** `backend/app/api/v1/auth.py:46-50`, `backend/app/security.py:103-115`
- Steps: 40 simultaneous wrong passwords for one user. Expected: about 5 x 401, then 429. Actual: 40 x 401, all checked. The check and the failure count are separate steps.

**MED3. Signing out does not end the session.** `backend/app/security.py:57-58`
- Steps: copy `ds_session`, sign out, send the old cookie to `/auth/me`. Expected 401. Actual 200. It stays valid until idle expiry (12 h, renewed by use) or a password change.

**MED4. A failed sign-out looks successful.** `frontend/src/components/AppShell.tsx:42-48`
- Steps: make `/auth/logout` return 500 and click Sign out. Actual: the sign-in page appears with no error; reloading returns to Datasets, still signed in. Risky on a shared computer.

**MED5. Deletion can fail permanently and leave the file on disk.** `backend/app/jobs/worker.py:68-81`, `backend/app/jobs/handlers.py:30-36`
- Steps: keep `original.csv` open for 12 s, delete the dataset, then release it. Actual: the job is `FAILED` after 2 attempts, the dataset stays `DELETING` and hidden, and the file remains, also after a restart. The user was told "Dataset deleted" (FR-IM-11).

**MED6. Oversized files get the wrong message in the browser.** `backend/app/main.py:51-53`, `frontend/src/api/client.ts` (`uploadFile`)
- Steps: choose a 60 MB CSV. Expected: "larger than the 50 MB limit". Actual, 4 of 4 times through the Vite proxy: "The upload was interrupted. Try again." Retrying can never work. The API called directly gives the right message. The page does not check the size first.

**MED7. Crafted workbooks return 500 instead of `CORRUPT_FILE`.** `backend/app/services/uploads.py:82-93`
- Steps: set "version needed" to 99 in the ZIP directory (`NotImplementedError`), or use an invalid UTF-8 entry name (`UnicodeDecodeError`). 8 of 400 mutated workbooks also did this. Only `BadZipFile` is caught.

**MED8. Upload left behind when the database is locked.** `backend/app/api/v1/datasets.py:17-18`
- Steps: hold a write lock and upload. Actual: 500 after 5.5 s, and the file stays in `data/incoming`, also after a restart. Nothing cleans that folder.

**MED9. Phone: the Users page scrolls sideways.** `frontend/src/pages/Settings.tsx:247-268`
- 179 px overflow at 390 wide, 209 px at 360. Role menus are cut to "Ana" / "Ad". Likely cause: the visually hidden "Actions" label escapes the table's scroll box.

## Low
- **L1. Raw tracebacks are logged.** Unhandled errors print a full plain-text traceback with the exception message, next to the JSON entry that deliberately leaves it out (`app/logs.py:18`, `app/errors.py:67`). No passwords, hashes, cookies or data values were found in the log, but the safeguard is bypassed. These responses also lack the security headers and `X-Request-ID`, and have no request log entry.
- **L2. Very large ids return 500.** `GET /datasets/99999999999999999999`, the same id on `PATCH /users/`, and `/audit?page=99999999999999999999`.
- **L3. The size pre-check can be bypassed.** `Transfer-Encoding: Chunked` (capital C) passes `app/main.py:76`: an anonymous 120 MB body was read in full before the 401. Anonymous uploads under 50 MB are also read before the 401.
- **L4. The audit integrity message overstates.** Dropping the trigger and deleting the newest 5 entries still shows "no entry was changed or removed" (`app/services/audit.py:39-46`, `Settings.tsx:400`).
- **L5. Audit gaps.** Blocked (429) sign-ins and wrong current passwords are not recorded; failed sign-ins for unknown names store no name or address; settings changes store keys but not values; an empty settings save is recorded as a change.
- **L6. Dataset ids are reused.** Deleting the newest dataset and uploading again gave id 631 twice, so audit entries for that id are ambiguous.
- **L7. Wrong current password is not limited** on `/auth/password`: 15 of 15 attempts were checked.
- **L8. Anyone can lock a user out.** After 6 wrong attempts the correct password gets 429 for 5 minutes. Behind the proxy all clients share one address, so the per-address key does not help.
- **L9. Valid CSVs refused.** A header starting with `MZ` or `PAR1` (for example `MZone,revenue`) is "not CSV text" (`uploads.py:16-17`). Conversely, a blank or BOM-only CSV, and binary data after the first 8 KB, are accepted.
- **L10. Model name is barely checked.** `"   "` and a name with a NUL character were saved (`services/settings.py:16`).
- **L11. Existing uploads will not import later.** The placeholder job finishes as `SUCCEEDED` while the dataset stays `QUEUED` (632 of 632), so Phase 2 has no job left to run for them (`jobs/handlers.py:18`).
- **L12. Stale or missing UI feedback.** Dropping 3 files uploads 1 with no notice. An error from one delete dialog shows in the next dataset's dialog. Unsaved settings are lost on switching tabs. Removing your own admin role needs no confirmation and leaves the admin tabs visible. An expired session on a form shows "Sign in to continue." without redirecting. Bounds errors show raw keys (`display_rows: ...`).
- **L13. Keyboard.** Focus goes to the page body after closing a dialog; arrow keys do not move between settings tabs; the focus ring on the dark sidebar has 2.47:1 contrast (3:1 needed).
- **L14. Phone: the AI model status is hidden** (`AppShell.tsx:68`), so "AI model offline" is never shown there.
- **L15. Undocumented deviation.** The migration cites D3 (two extra `questions` columns), but `docs/technical-design.md` lists only D1 and D2.
- **L16. Wrong message.** A JSON body over 1 MB is refused with "The file is larger than the 50 MB limit."

## Not tested
- A real phone over Wi-Fi, Safari or Firefox, and screen readers. Phone results are Chromium emulation.
- Docker, nginx and a production build being served (not present yet), so MED6 and L8 may differ there.
- CI on GitHub: its commands were run locally on Windows only, without the docker and secret-scan jobs.
- Waiting out the real 12-hour session expiry and the 5-minute login lock.
- Import, questions, charts and anomalies (later phases).
