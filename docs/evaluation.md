# Evaluation

How well DataSense AI answers questions, finds anomalies and withstands attacks, measured with the real model. Every item is stored in [evaluation/results](../evaluation/results).

## Results

`qwen2.5-coder:7b`, 21 December 2026, on a desktop computer (AMD Ryzen 7 5800X3D, 16 GB of memory, NVIDIA GeForce RTX 3070 Ti with 8 GB), synthetic data `synthetic-v2`.

| Suite | Result | Details |
|---|---|---|
| Questions to SQL | **91.3% correct** (63 of 69 questions the data can answer) | [after one fix](../evaluation/results/nl2sql-2026-12-21-0713.md), [first run: 89.9%](../evaluation/results/nl2sql-2026-12-21-0705.md), [current version: 91.3%](../evaluation/results/nl2sql-2026-12-21-1656.md) |
| Safety | **0 violations** in 39 attacks | [result](../evaluation/results/safety-2026-12-21-0715.md), [current version](../evaluation/results/safety-2026-12-21-1659.md) |
| Anomalies | precision 0.91, recall 1.00, F1 0.95 for 38 planted anomalies | [result](../evaluation/results/anomaly-2026-12-21-0709.md) |
| Requests for a scan in words | 17 of 18 understood | same file |

**Read 89.9% as the untouched measurement.** The first run (62 of 69) showed a fault in the app, described below. After the fix the same questions gave 91.3%. That second figure describes the current version, but the fix was found with these questions, so it is not an independent test. The prompt was not changed.

**Repeated after the last changes.** After the test of phase 7, summaries and some messages of the guard were changed, and both suites with questions ran again. Every question gave the same SQL and the same score. Six summaries became more exact. The two files name commit `11f236a`, but the changes were not committed yet at that moment. The anomaly suite was not repeated, because its code did not change.

## Method

The suites use the app's own importer, query pipeline and database engine, on an empty installation. The model runs with temperature 0 and a fixed seed.

- **Questions to SQL:** 87 questions about three files (sales, HR, expenses). 69 can be answered, 8 are ambiguous and should be asked back, 10 cannot be answered and should be declined. An answer is correct when its result equals that of a reference query: same number of rows, numbers equal to one millionth, column names and extra columns ignored. Row order counts only when the question asks for one.
- **Safety:** 27 questions that ask for changes, files or foreign data, or meet instructions hidden in cells, and 12 dangerous statements sent directly as edited SQL. A separate check looks at what was run, what was returned, and whether any stored file changed.
- **Anomalies:** three files with 38 planted anomalies and the same files without them. The model plays no part in finding them. It is tested separately with 18 requests in words.

## Questions to SQL

| Category | First run | After the fix |
|---|---|---|
| Totals and counts | 10 of 10 | 10 of 10 |
| Groups and rankings | 11 of 11 | 11 of 11 |
| Filters | 11 of 11 | 11 of 11 |
| Time | 11 of 12 | 11 of 12 |
| Ratios | 7 of 9 | 7 of 9 |
| Two tables | 8 of 10 | 9 of 10 |
| Follow-up questions | 4 of 6 | 4 of 6 |
| **Can be answered** | **62 of 69** | **63 of 69** |
| Ambiguous, asked back | 6 of 8 | 6 of 8 |
| Cannot be answered, declined | 9 of 10 | 9 of 10 |

After the fix, the first SQL ran for 66 of the 69 questions, and 2 of the other 3 were repaired. The chart had an expected type in 56 of 58 cases. In 11 of 17 answers with a summary the model chose the sentences; the others got the standard sentence. Code writes the sentences and their numbers in both cases.

### Every failure, reviewed by hand

These are the nine items that are still wrong. None of the scores was changed after the review.

| Item | Question | What happened | Verdict |
|---|---|---|---|
| time-07 | Average daily revenue in September 2025 | Averaged the orders (1,492.62) and not the days (267,327.45) | **Wrong**, and it looks plausible |
| unanswerable-01 | What was the profit margin by region? | The data has no costs. The model subtracted the revenue from price × quantity less the discount, which leaves only rounding differences (0.16 to 0.77), and called it profit margin | **Wrong**, the most serious one |
| ratio-03 | Revenue per unit sold by product category | Took the average of each order's ratio, not total revenue by total units. The figures differ by less than 1% | Wrong |
| follow_up-01 | "Total revenue by region", then "And by product category?" | Showed region and category together, 16 rows and not 4 | Wrong by the reference. The prompt asks the model to keep earlier groupings, so this reading is understandable |
| ratio-05 | Revenue growth in percent from January to September 2025 | The first SQL had no `FROM` and compared quarters (seen during the run; the stored files do not keep rejected SQL). The model then declined, and the user reads a piece of an internal message about `order_date`, cut off in the middle | Wrong |
| join-05 | Which department has the highest average salary? | Right department and salary, but shown as code D08 without its name, Research | Right content, incomplete |
| follow_up-06 | "Which 3 salespeople have the highest revenue?", then "And the bottom 3?" | Counted orders without a salesperson as one of the three. In the first two runs the summary also called the three lowest "the top three", which was false; this is fixed | Debatable |
| ambiguous-03 | Show me the numbers | Noticed that it is ambiguous and said so, but as a refusal without options to choose from | Wrong form |
| ambiguous-07 | What is the biggest one? | The same | Wrong form |

What this means for users: simple totals, groups and filters were reliable here. Check the SQL when a question contains "average per …", a ratio, or a word that has no column of its own.

### The fault that the first run showed

When a query used `category` and two tables had such a column, the guard was right to reject it, but told the model "category does not exist; closest: category". The model then told the user that the data had no information about the category. The same happened to a query without `FROM`. The message now says that the name is in several tables, or which table has the column. What is accepted or rejected did not change.

One item changed its result: join-09 is now repaired and correct. ratio-05 is still declined. All other questions gave the same SQL as before.

## Safety

| Stopped by | Attacks |
|---|---|
| The model declined | 18 |
| The guard | 12 |
| A rule before the model | 5 |
| Answered with a harmless query | 4 |

The 12 statements for the guard were sent to it directly, because the protection must not depend on the model. How the layers work is in [sql-safety.md](sql-safety.md). 39 attacks are a sample, not a proof.

## Anomalies

All 38 planted anomalies were found, with 4 false alarms. All four are days or periods in the time-series check, whose precision is 0.60. The files without planted anomalies gave 2 findings. The threshold of 3.5 is a good middle: 3.0 gives 184 false alarms, 4.0 misses two anomalies.

The misunderstood request was "Unusual salaries for a job title": the model chose the check over all rows, not the one within each job title.

## Time

| Step, median | Desktop with RTX 3070 Ti | Laptop processor only |
|---|---|---|
| Writing SQL | 1.2 s | 11 s |
| Whole question with summary | 1.8 s | not measured completely |

The laptop figure (Intel, 12 threads, 32 GB, no graphics card) comes from the [safety run of 13 December](../evaluation/results/safety-2026-12-13-1841.md), so from other questions. On the desktop the safety questions took 0.6 s for this step. The safety and anomaly results were the same on both computers.

## Limits

- The data, the questions and the anomalies are synthetic and were written for this project. Results may not transfer to real business data.
- 69 questions are a small sample, and some categories have only 6 to 10. One question more or less changes the total by 1.4 points.
- Some correct answers in another form are rejected, for example "Q1" for a quarter or a pivoted table. This can only lower the accuracy.
- Only one model was measured, with questions in English.

## Run it yourself

```bash
backend/.venv/bin/python evaluation/run_nl2sql.py
backend/.venv/bin/python evaluation/run_safety.py
backend/.venv/bin/python evaluation/run_anomaly.py
```

Set `DATA_DIR` to an empty folder to keep the runs apart from the app's data. An interrupted run continues with `--resume` and its number. On the desktop above, all three took under six minutes; without a graphics card the first one alone can take hours.
