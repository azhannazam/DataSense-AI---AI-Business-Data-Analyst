# Anomaly detection

Anomalies are found by statistics. The language model never decides that something is an anomaly, and it never supplies a number. It is used in one place only: to turn a question such as "any unusual days in revenue?" into the parameters of a scan, which are checked against the dataset before anything runs.

A finding is a reason to look, not proof of an error or of fraud.

## How a scan runs

1. A scan is queued after every import (setting `auto_scan_on_import`), by **Run scan**, or by a question.
2. The runner reads the needed columns from the read-only DuckDB file with SQL written by the application, not by the model.
3. Each detector is a pure function over a Pandas column and returns findings.
4. Findings are stored with a key made of the detector, table, column, group, and period or rows. A later scan updates the same finding instead of adding a copy, so a dismissed finding stays dismissed.
5. After a complete scan, unreviewed findings that no longer occur are removed. Reviewed ones are kept.

Code: `backend/app/anomaly/` (`runner.py`, `detectors/`, `charts.py`, `request.py`) and `backend/app/services/anomalies.py`.

## Detectors

| Detector | Looks at | Flags when |
|---|---|---|
| `NUMERIC_OUTLIER` | each measure | modified z-score `0.6745 × (x − median) / MAD` beyond 3.5. If the MAD is 0: outside `Q1 − 3·IQR … Q3 + 3·IQR` |
| `TIME_SERIES` | each measure per period | robust z of the difference from the rolling baseline beyond 3.5 |
| `GROUP_OUTLIER` | a measure within one value of a dimension (at most 30 groups) | same as the numeric outlier, inside the group |
| `DUPLICATE_ROW` | whole rows | two or more rows identical in every column. Above 50 sets, one summary |
| `RARE_CATEGORY` | text dimensions | a label below 0.5% of the rows that is one or two letters away from a frequent one, or differs only in case or spacing |
| `MISSING_SPIKE` | empty cells per period | a share of at least 20% that is more than 3 times the column's overall share |
| `INVALID_VALUE` | numbers and dates | a value that breaks a rule which at least 99% of the column follows: not negative, a percentage in range, a date from 1990 until today |
| `MULTIVARIATE` (off by default) | all measures of a row together | the top 0.5% of an Isolation Forest with a fixed seed |

The thresholds are settings. Columns with fewer than 20 values are skipped, and time checks need 12 periods. What could not be checked is said in the answer: "nothing unusual" is only claimed for checks that ran.

**Severity** follows the score: low below 5, medium from 5, high from 8. Duplicates, gaps and impossible values are always medium, labels always low.

### Details that matter

- **Skewed amounts.** Positive values with a long right tail are judged on a log scale. The scale is used only when it makes the middle 80% of the values more symmetric, so that a few extreme values cannot switch it on and hide themselves.
- **Time series.** The period is chosen from the data: days if there are at least 60 with at most 30% gaps, otherwise weeks, otherwise months, with at least 12 periods. The baseline is the median of neighbouring periods without the period itself, after a robust straight trend is removed. Daily data with enough weeks is compared with the same weekday, so quiet weekends are not flagged. Incomplete first and last weeks or months are left out of totals. Impossible dates are left out of period checks, and a missing period counts as 0 when that period normally has data.
- **One problem, one finding.** A value reported as impossible is not reported again as an outlier, and one to three odd rows are left out when their period is judged. When odd rows make up most of a period, the period itself is reported.
- **Groups.** A grouping that explains less than 5% of the differences between rows is skipped, because it would only repeat the column-wide check with less data. A grouping the user asks for is always used.
- **Labels.** Short labels allow fewer differences, swapped neighbouring letters count as one, and labels whose digits differ ("Model 3", "Model 4") are never matched.
- **Volume.** At most 50 findings per detector and column; the rest are counted. If more than 5% of a column would be flagged, the scan says that the distribution is heavy-tailed and lists nothing.

## Explanations

Every explanation is a template filled with the computed numbers. The specification also allows the model to rephrase them. This is not done: it would add minutes on a computer without a GPU and no information.

## Questions about anomalies

Words such as "anomaly", "unusual" or "spike" send a question here. The model fills in the detectors, table, measure, date column, period and group from a list of names that exist. Unknown names or unsuitable types are refused with a reason, and the model gets one chance to correct itself. If it is unclear which number to check, the app asks. If the model judges the question to be an ordinary one, it goes to the normal query path. "Which month had the biggest drop?" asks for a figure, not for something unusual, so it is answered with SQL.

## Limits

- A change that lasts (a new price level) is flagged at most at its edge, because the baseline moves with it.
- A scan sees one table at a time.
- Yearly seasonality needs several years of data and is not modelled, so a yearly peak can be flagged.
- Filters in a question ("only for 2024") are not applied to a scan. The answer says so.
- The published precision and recall come from synthetic files with planted anomalies and may not transfer to real data.

Findings from questions join the same list. A question about daily revenue can therefore add findings that the automatic scan did not have.
