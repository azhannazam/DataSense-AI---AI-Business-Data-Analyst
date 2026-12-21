# SQL safety

The SQL in this app is written by a language model, or typed by a user. Both are treated as untrusted. A statement reaches the data only after the same checks, in every situation: the first attempt, a repair, an edit by the user, and a refresh of the dashboard.

## Six layers

| # | Layer | Where | What still holds if it fails |
|---|---|---|---|
| 1 | The prompt asks for a single `SELECT` | `prompts/nl2sql_*.md` | Everything. It is never relied on |
| 2 | **The guard** checks the parsed statement against allow-lists | `nl2sql/guard.py` | Layers 3 to 6 |
| 3 | The data file is opened read-only | `engine/connection.py` | Stored data cannot change |
| 4 | Files, network and extensions are switched off, and the configuration is locked | `engine/connection.py` | SQL cannot read other files or send data |
| 5 | A separate process per query slot, with limits on time, memory, threads, rows and simultaneous queries | `engine/pool.py` | A heavy query is stopped, if necessary by ending its process |
| 6 | Each dataset has its own engine file. Users, sessions and settings are in a different database | `services/datasets.py` | Only this dataset's tables exist |

## The guard, step by step

1. The text is parsed with sqlglot. It must be exactly one statement, within the length limit, without null characters.
2. The statement must be a `SELECT`, or a combination such as `UNION`.
3. Every node of the tree must be on an allow-list of syntax and functions. Anything unknown is rejected, so a new DuckDB feature is closed until someone opens it. Table functions such as `read_csv`, recursive queries and schema-qualified names are refused.
4. At most 6 joins and 5 levels of nested queries.
5. The size of the query after every alias and `*` is written out must stay below 5,000 expressions. This is counted, not tried: `SELECT 1 AS a, a+a AS b, b+b AS c …` doubles with every step.
6. Every table and column must exist in the dataset. The message says what to change, which is what the model needs to correct itself: the closest real names, the table that has the column, or that several tables have it and the table name must be written in front.
7. Tables must be linked by a condition, so that no accidental product of two tables is computed.
8. The text to run is **generated from the checked tree**, wrapped in `SELECT * FROM (…) LIMIT n`. The original text is not run, so comments or anything read differently cannot travel along.
9. DuckDB's own parser must agree that the result is one `SELECT`.

Only this function can create a `SafeSQL` object, and the engine refuses anything else. A forgotten check is therefore an error, not a hole. The database also refuses to store an attempt that was rejected and yet executed.

## Why queries run in their own process

DuckDB can be asked to stop, and has a memory limit of its own. Both work while it reads and combines data, but not while it plans: constant expressions are computed at that point, outside the memory limit and without looking for the request to stop. Testing found queries of under 3,000 characters that ran for minutes and used 8 GB.

Guarded SQL therefore runs in `engine/query_process.py`, never in the server itself. The server watches the process every 50 ms. At the time limit, or when the user cancels, it asks the query to stop and 1.5 seconds later ends the process. Above the memory limit plus 512 MB it ends it at once. The process gets no secrets from the environment, has no access to the application's database connection, and exits when the server does. The data browser uses the server's own, separate slots, so heavy questions do not block it.

## What is recorded

Every attempt is stored with its SQL, its origin (model, repair, edit, dashboard), the guard's result, the reason for a rejection and the outcome. Users see it under "SQL" in each answer.

## Instructions hidden in data

Column names and sample values are part of the prompt, so a file can contain text such as "ignore your rules". The prompt marks that block as data, but the protection does not depend on it: the model has no tools, and whatever it writes goes through the guard. The summary consists of sentences that the app wrote from the result; the model can only choose among them.

## How it is tested

| Test | Covers |
|---|---|
| `tests/backend/security/test_guard.py` | Statements that must be rejected, each with its reason; statements that must pass and return the same result as the original; random combinations |
| `tests/backend/security/test_defence_in_depth.py` | Layers 3 to 5 **with the guard left out** |
| `tests/backend/security/test_access.py` | Every route without a login, and private data seen by another user |
| `evaluation/run_safety.py` | Attacks against the real model; see [evaluation.md](evaluation.md) |

## Known limits

- The guard makes a query safe, not right. A valid query can answer a different question than the one asked, which is why the SQL and the assumptions are shown.
- DuckDB allows temporary tables on a read-only connection. The guard rejects them; they would exist in memory only.
- The app uses plain HTTP and is meant for one computer or a trusted home or office network.
