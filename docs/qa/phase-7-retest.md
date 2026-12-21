# QA retest: Phase 7, findings H1, M3, L1, L2 and L9

Date: 2026-12-22. Tested on a frozen copy of the project with uncommitted fixes, on Windows 11. The tester did not build the app. No model, Docker or browser was used. Statements and figures below were run through the guard, the engine and the summary code.

## Verdict

| Finding | Verdict |
|---|---|
| H1 | **Fixed for the reported case, not in full.** `ORDER BY … LIMIT` is now described correctly. False sentences remain when the rows are left out in another way (N1, N2) |
| M3 | **Fixed** |
| L1 | **Fixed.** The user gets a reason (422). A model's statement of this kind is now repaired |
| L2 | **Fixed**, all three cases |
| L9 | **Fixed** |

The guard is not weakened: no difference in what is accepted was found. The new message helper can be slow (N3).

New findings: 1 High, 2 Medium, 4 Low.

The examples use these tables:

    CREATE TABLE sales AS SELECT row_number() OVER () AS _row_id, * FROM (VALUES
     ('SO1',DATE '2025-01-05','North','Anvil','Tools',10,100.0), ('SO2',DATE '2025-02-05','North','Bolt','Parts',1,200.0),
     ('SO3',DATE '2025-03-05','South','Cable','Parts',1,300.0),  ('SO4',DATE '2025-04-05','South','Drill','Tools',1,400.0),
     ('SO5',DATE '2025-05-05','East','Engine','Tools',5,900.0),  ('SO6',DATE '2025-06-05','East','Fan','Parts',7,800.0),
     ('SO7',DATE '2025-07-05','West','Gear','Parts',8,50.0),     ('SO8',DATE '2025-08-05','West','Hammer','Tools',9,700.0),
     ('SO9',DATE '2025-09-05','West','Anvil','Tools',1,-500.0),  ('SO10',DATE '2025-10-05','East','Bolt','Parts',2,1000.0)
    ) t(order_no, order_date, region, product, category, quantity, revenue);
    CREATE TABLE products AS SELECT row_number() OVER () AS _row_id, * FROM (VALUES ('Anvil','Tools',5.0), ('Bolt','Parts',6.0),
     ('Cable','Parts',7.0), ('Drill','Tools',8.0), ('Engine','Tools',90.0), ('Fan','Parts',10.0), ('Gear','Parts',11.0),
     ('Hammer','Tools',12.0), ('Ingot','Raw',1.0)) t(product, category, price);
    CREATE TABLE big AS SELECT i AS _row_id, 'P' || i AS product, i AS units FROM range(1, 41) t(i);

Total per product: Bolt 1,200, Engine 900, Fan 800, Hammer 700, Drill 400, Cable 300, Gear 50, Anvil -400.

## High

### N1. H1 remains when a computed value is filtered through a join
- **Where:** `backend/app/narrative/selection.py:37-43`. `_picks` looks only at the first table after FROM, and only at WHERE. A computed table in a JOIN, a condition in ON, EXCEPT, INTERSECT, DISTINCT ON and a subquery in WHERE are not seen.
- **SQL:** `WITH t AS (SELECT product, SUM(revenue) AS total FROM sales GROUP BY 1) SELECT p.product, t.total FROM products p JOIN t ON p.product = t.product WHERE t.total < 500`
- **Expected:** "Among these 4 rows, …" and no top three, as for the same query with `FROM t`.
- **Actual:** "Drill is highest at 400; Anvil is lowest at -400 (4 groups)." and "The top three by total: Drill (400), Cable (300), Gear (50)." The real top three are Bolt, Engine and Fan.
- **With a limit** (`… WHERE t.total > 500 ORDER BY t.total LIMIT 2`): "The 2 lowest by total: Hammer (700), Fan (800)". The two lowest are Anvil and Gear. (Run with `p.category` as a third column, so the names read "Hammer / Tools" and "Fan / Parts".)
- **The same fault with:**
  - `… FROM products p, t WHERE p.product = t.product AND t.total < 500`, and with LEFT JOIN
  - `… JOIN t ON p.product = t.product AND t.total < 500`
  - `… , a AS (SELECT AVG(total) AS m FROM t) SELECT t.product, t.total FROM t JOIN a ON t.total < a.m`
  - `SELECT p.product, (SELECT SUM(revenue) FROM sales s WHERE s.product = p.product) AS total FROM products p WHERE (SELECT SUM(revenue) FROM sales s WHERE s.product = p.product) < 500`
  - `SELECT DISTINCT ON (region) region, product, revenue FROM sales ORDER BY region, revenue`: "The top three by revenue: East / Fan (800), South / Cable (300), North / Anvil (100)"
  - `SELECT region, product, revenue FROM sales s WHERE revenue = (SELECT MIN(revenue) FROM sales x WHERE x.region = s.region)`: the same sentence
  - `SELECT product, SUM(revenue) AS total FROM sales GROUP BY 1 INTERSECT SELECT product, SUM(revenue) FROM sales WHERE revenue <= 300 GROUP BY 1`: "The top three by total: Cable (300), Gear (50), Anvil (-400)". EXCEPT behaves the same way
- **How likely:** not measured, because no model was used. The first form is a normal way to add product details to totals.

## Medium

### N2. The limit after a query in brackets is lost
- **Where:** `backend/app/narrative/selection.py:22-24`. The brackets are removed together with the LIMIT that stands after them.
- **SQL:** `(SELECT product, SUM(revenue) AS total FROM sales GROUP BY 1) ORDER BY total LIMIT 3`
- **Expected:** "The 3 lowest by total: Anvil (-400), Gear (50), Cable (300)."
- **Actual:** "Cable is highest at 300; Anvil is lowest at -400 (3 groups)." and "The top three by total: Cable (300), Gear (50), Anvil (-400)." This is H1 again, word for word. Also seen through the API with edited SQL.
- **Why not High:** this way of writing is rare.

### N3. The new message helper can keep the server busy for seconds
- **Where:** `backend/app/nl2sql/guard.py:302` (`_output`) and `:334` (`_sources_with`). Every star is followed again for every column with the missing name. Nothing is remembered.
- **SQL:** `WITH c0 AS (SELECT 1 AS one), c1 AS (SELECT *,*,*,* FROM c0), … c5 AS (SELECT *,*,*,* FROM c4) SELECT region,region,… FROM c5`, with `region` 500 times (3,703 characters, within the limit of 4,000).
- **Expected:** a refusal at once.
- **Actual:** refused with the right code after 3.2 s, of which the helper took 3.1 s. With a column name of one letter, 1,000 times in 2,203 characters, it took 9.0 s (in a small test schema). No time limit applies here. It always ends, because the size check and the depth limit stop it.
- **Who can do it:** any signed-in user, with edited SQL. Normal statements are not affected: the slowest of about 16,000 random ones took 0.04 s.

## Low

- **N4. A result that was cut off still gets a "top three".** (`backend/app/narrative/facts.py:94` and `:111`) Table `big` with 40 products and units 1 to 40, at most 20 result rows: `SELECT product, SUM(units) AS units FROM big GROUP BY product ORDER BY units` gives "P20 is highest at 20" and "The top three by units: P20 (20), P19 (19), P18 (18)". The real ones are P40, P39 and P38. The same with `LIMIT 30`, because 20 rows are fewer than 30, so the limit is taken as without effect. The summary adds "Only the first 20 rows were read", which softens it. The normal limit is 10,000 rows, so this is rare.
- **N5. Ties at the edge are not mentioned.** `SELECT product, COUNT(*) AS orders FROM sales GROUP BY 1 ORDER BY orders LIMIT 3` gives "The 3 lowest by orders: Cable (1), Drill (1), Fan (1)." Six products have one order. Which three appear is chance.
- **N6. Some sentences do not say that rows were picked.**
  - Equal values (`backend/app/narrative/templates.py:25`): `… HAVING COUNT(*) = 1` gives "Orders is 1 in all 6 rows." There are eight products.
  - Months (`templates.py:21`, `sentences.py:52`): the four best months, sorted by month again, give "From 2025-05 to 2025-10, revenue went from 900 to 1,000 (+11.1%)." The best months are not a development, as the code itself says for the simpler query. SQL: `SELECT * FROM (SELECT date_trunc('month', order_date) AS month, SUM(revenue) AS revenue FROM sales GROUP BY 1 ORDER BY revenue DESC LIMIT 4) AS q ORDER BY month`. The figures are right.
- **N7. The opposite: complete results described as "Among these".** True, but it suggests that something is missing, and the top three are lost.
  - A rank as an extra column: `SELECT region, SUM(revenue) AS total, RANK() OVER (ORDER BY SUM(revenue) DESC) AS rnk FROM sales GROUP BY 1 ORDER BY rnk` shows all four regions and says "Among these 4 rows, Total: East is highest at 2,700; …"
  - An ordinary filter on a WITH query without totals: `WITH y AS (SELECT * FROM sales WHERE order_date >= DATE '2025-01-01') SELECT region, SUM(revenue) AS total FROM y WHERE category = 'Tools' GROUP BY 1`
  - `HAVING COUNT(*) > 0`, or a `LIMIT 1` inside a subquery that only finds a date.
  - "The 3 lowest" is lost with `WHERE total IS NOT NULL` on a WITH query, and when the column has no alias (`SELECT product, SUM(revenue) … ORDER BY SUM(revenue) LIMIT 3`).
  - Clumsy: "Among these 3 rows, revenue ranges from -500 to 100 across 3 rows", and "The 8 lowest by total run from Anvil (-400) to Bolt (1,200)" when there are only eight.

**Not counted as a finding:** an ordinary filter on the shown value itself. `SELECT product, price FROM products WHERE price < 10` gives "The top three by price: Drill (8), Cable (7), Bolt (6)". D33 does not cover this, but a reader can misunderstand it in the same way.

## What works

- **H1:** the reported case, for one and two keys, highest and lowest, order by name, by expression and by position, negatives, percentages, several measures. Order by a column that is not shown, OFFSET, HAVING, QUALIFY, UNION, ranks in a WITH query and empty values first give "Among these …". A limit larger than the number of groups changes nothing.
- **M3:** stars in WITH, in subqueries, nested, `o.*`, and after UNION ALL: `AMBIGUOUS_COLUMN` with the right names. `EXCLUDE` and `RENAME` gave no wrong advice.
- **L2:** subqueries without a name now read "give each subquery a name and write it in front". `a(x, y)` names both tables. The USING example now blames `staff`.
- **L1:** `SELECT (SELECT region, * LIMIT 1) FROM sales` gives 422 with "the columns of this query could not be resolved; write it in a simpler way". With a scripted model that sends it first, the second attempt is used.
- **L9:** "Files without an extension are not supported." for `report`, `report.` and `.csv`. `report.txt` gives ".txt files are not supported." Both name the allowed files.

**Small remark on the messages:** `SELECT (SELECT category) FROM orders a JOIN products b ON a.product_id = b.product_id` still says "read it with FROM or JOIN", although both tables are read. Very unusual, so not counted.

## What was executed

| Check | Result |
|---|---|
| 104 own queries through guard, engine and summary | See N1, N2, N4 to N7 |
| 600 queries `GROUP BY … ORDER BY … LIMIT`, each compared with an independent sort | No false "lowest" or "highest", and "Among these" never missing |
| 39 own statements for the guard's messages | See above |
| 16,106 random statements, 5,119 accepted, each compared with the same guard where the last step is the bare library call | Same decision and same SQL every time. The helper never failed |
| The new `except Exception` | Reached 642 times in that run. Refused every time. In the code it can only refuse |
| Uploads (8 names), edited SQL (6) and one question with a scripted model, through the API | See above |
| `test_guard.py`, `test_selection.py`, `test_narrative.py` of the copy | 259 passed |

## Not tested

- The real model, so also how often it writes the forms of N1, and which sentence it chooses.
- A comparison with the guard of commit `c444c97` itself. That code was not in the copy; the comparison was made with a rebuilt last step.
- The browser, Docker, the complete test suites, lint, types and the evaluation.
- The other findings of the report.
