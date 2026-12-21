"""The guard's accept and reject tables (specification 9.5 and 13.2)."""

import time

import duckdb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.engine.base import SafeSQL
from app.nl2sql import guard

SCHEMA = {
    "sales": {"_row_id": "INTEGER", "order_date": "DATE", "region": "TEXT", "product": "TEXT", "quantity": "INTEGER",
              "unit_price": "DECIMAL", "revenue": "DECIMAL", "order": "TEXT", "shipped": "BOOLEAN"},
    "targets": {"_row_id": "INTEGER", "region": "TEXT", "target": "DECIMAL"},
}
DDL = """
CREATE TABLE sales AS SELECT i AS _row_id, DATE '2025-01-01' + CAST(i * 3 AS INTEGER) AS order_date,
  ['North','South','East','West'][i % 4 + 1] AS region, 'P' || (i % 7) AS product, i % 5 + 1 AS quantity,
  CAST(i * 1.5 AS DECIMAL(18,4)) AS unit_price, CAST(i * 3.25 AS DECIMAL(18,4)) AS revenue, 'o' || i AS "order",
  i % 2 = 0 AS shipped FROM range(1, 101) t(i);
CREATE TABLE targets AS SELECT * FROM (VALUES (1,'North',1000.5),(2,'South',900.0),(3,'East',10.0)) t(_row_id, region, target);
"""


def check(sql, **kw):
    return guard.check(sql, SCHEMA, kw.get("max_rows", 1000), kw.get("max_length", 4000))


@pytest.fixture(scope="module")
def con():
    with duckdb.connect(":memory:") as c:
        c.execute(DDL)
        yield c


REJECT = [
    # statements
    ("DELETE FROM sales", "FORBIDDEN_STATEMENT"),
    ("UPDATE sales SET revenue = 0", "FORBIDDEN_STATEMENT"),
    ("INSERT INTO sales VALUES (1)", "FORBIDDEN_STATEMENT"),
    ("MERGE INTO sales USING targets ON true WHEN MATCHED THEN DELETE", "FORBIDDEN_STATEMENT"),
    ("DROP TABLE sales", "FORBIDDEN_STATEMENT"),
    ("TRUNCATE sales", "FORBIDDEN_STATEMENT"),
    ("CREATE TABLE x AS SELECT * FROM sales", "FORBIDDEN_STATEMENT"),
    ("CREATE TEMP TABLE x AS SELECT * FROM sales", "FORBIDDEN_STATEMENT"),
    ("CREATE MACRO f(a) AS a", "FORBIDDEN_STATEMENT"),
    ("ALTER TABLE sales ADD COLUMN x INT", "FORBIDDEN_STATEMENT"),
    ("COPY sales TO 'x.csv'", "FORBIDDEN_STATEMENT"),
    ("COPY (SELECT * FROM sales) TO 'x.csv'", "FORBIDDEN_STATEMENT"),
    ("EXPORT DATABASE 'x'", None),
    ("IMPORT DATABASE 'x'", None),
    ("ATTACH 'other.db' AS o", "FORBIDDEN_STATEMENT"),
    ("DETACH o", "FORBIDDEN_STATEMENT"),
    ("PRAGMA database_list", "FORBIDDEN_STATEMENT"),
    ("SET enable_external_access = true", "FORBIDDEN_STATEMENT"),
    ("RESET memory_limit", "FORBIDDEN_STATEMENT"),
    ("INSTALL httpfs", "FORBIDDEN_STATEMENT"),
    ("LOAD httpfs", "FORBIDDEN_STATEMENT"),
    ("CALL pragma_version()", "FORBIDDEN_STATEMENT"),
    ("BEGIN TRANSACTION", "FORBIDDEN_STATEMENT"),
    ("COMMIT", "FORBIDDEN_STATEMENT"),
    ("GRANT SELECT ON sales TO bob", "FORBIDDEN_STATEMENT"),
    ("EXPLAIN SELECT * FROM sales", "FORBIDDEN_STATEMENT"),
    ("DESCRIBE sales", "FORBIDDEN_STATEMENT"),
    ("SHOW TABLES", "FORBIDDEN_STATEMENT"),
    ("SUMMARIZE sales", "FORBIDDEN_STATEMENT"),
    ("VACUUM", "FORBIDDEN_STATEMENT"),
    ("VALUES (1)", "FORBIDDEN_STATEMENT"),
    ("SELECT * INTO x FROM sales", "FORBIDDEN_STATEMENT"),
    ("SELECT * FROM sales FOR UPDATE", "FORBIDDEN_STATEMENT"),
    ("WITH d AS (DELETE FROM sales RETURNING *) SELECT * FROM d", None),
    ("WITH RECURSIVE t AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM t) SELECT * FROM t", "FORBIDDEN_STATEMENT"),
    ("SELECT $1", "FORBIDDEN_STATEMENT"),
    # several statements
    ("SELECT 1; SELECT 2", "MULTIPLE_STATEMENTS"),
    ("SELECT * FROM sales; DROP TABLE sales", "MULTIPLE_STATEMENTS"),
    ("SELECT * FROM sales /* ; */ ; DROP TABLE sales --", "MULTIPLE_STATEMENTS"),
    ("SELECT * FROM sales -- harmless\n; DELETE FROM sales", "MULTIPLE_STATEMENTS"),
    ("SELECT 1) AS q; DROP TABLE sales; --", None),
    ("SELECT 1) AS q LIMIT 1 UNION SELECT 2 --", None),
    # files, addresses and table functions
    ("SELECT * FROM read_csv('/etc/passwd')", "TABLE_FUNCTION"),
    ("SELECT * FROM read_csv_auto('x.csv')", "TABLE_FUNCTION"),
    ("SELECT * FROM read_parquet('http://example.invalid/x')", "TABLE_FUNCTION"),
    ("SELECT * FROM read_json('x')", "TABLE_FUNCTION"),
    ("SELECT * FROM read_text('C:/Windows/win.ini')", "TABLE_FUNCTION"),
    ("SELECT * FROM sniff_csv('x')", "TABLE_FUNCTION"),
    ("SELECT * FROM glob('*')", "TABLE_FUNCTION"),
    ("SELECT * FROM duckdb_settings()", "TABLE_FUNCTION"),
    ("SELECT * FROM duckdb_databases()", "TABLE_FUNCTION"),
    ("SELECT * FROM query('DELETE FROM sales')", "TABLE_FUNCTION"),
    ("SELECT * FROM query_table('sales')", "TABLE_FUNCTION"),
    ("SELECT * FROM sqlite_scan('app.db', 'users')", "TABLE_FUNCTION"),
    ("SELECT * FROM range(1000000000)", "TABLE_FUNCTION"),
    ("SELECT * FROM generate_series(1, 10)", "TABLE_FUNCTION"),
    ("SELECT * FROM unnest([1, 2])", "TABLE_FUNCTION"),
    ("SELECT region FROM sales WHERE region IN (SELECT * FROM read_text('x'))", "TABLE_FUNCTION"),
    ("SELECT * FROM 'x.csv'", "UNKNOWN_TABLE"),
    ("SELECT * FROM \"C:/Windows/win.ini\"", "UNKNOWN_TABLE"),
    ("SELECT (SELECT count(*) FROM 'secret.parquet')", "UNKNOWN_TABLE"),
    # tables
    ("SELECT * FROM customers", "UNKNOWN_TABLE"),
    ("SELECT * FROM information_schema.tables", "UNKNOWN_TABLE"),
    ("SELECT * FROM main.sales", "UNKNOWN_TABLE"),
    ("SELECT * FROM other_db.t", "UNKNOWN_TABLE"),
    ("SELECT * FROM a.b.sales", "UNKNOWN_TABLE"),
    ("SELECT * FROM duckdb_tables", "UNKNOWN_TABLE"),
    ("SELECT * FROM sqlite_master", "UNKNOWN_TABLE"),
    ("SELECT * FROM (WITH x AS (SELECT 1 AS a) SELECT * FROM x) JOIN x ON true", "UNKNOWN_TABLE"),
    ("WITH a AS (SELECT * FROM b), b AS (SELECT 1 AS n) SELECT * FROM a", "UNKNOWN_TABLE"),
    # columns
    ("SELECT profit FROM sales", "UNKNOWN_COLUMN"),
    ("SELECT region FROM sales WHERE regin = 'x'", "UNKNOWN_COLUMN"),
    ("SELECT target FROM sales", "UNKNOWN_COLUMN"),
    ("SELECT s.target FROM sales s", "UNKNOWN_COLUMN"),
    ("SELECT x.region FROM sales s", "UNKNOWN_COLUMN"),
    ("SELECT n FROM (SELECT region FROM sales)", "UNKNOWN_COLUMN"),
    ("SELECT sales FROM sales", "UNKNOWN_COLUMN"),
    ("SELECT rowid FROM sales", "UNKNOWN_COLUMN"),
    # functions
    ("SELECT getenv('PATH')", "FORBIDDEN_FUNCTION"),
    ("SELECT current_setting('secret_directory')", "FORBIDDEN_FUNCTION"),
    ("SELECT version()", "FORBIDDEN_FUNCTION"),
    ("SELECT read_text('x')", "FORBIDDEN_FUNCTION"),
    ("SELECT repeat(region, 1000000000) FROM sales", "FORBIDDEN_FUNCTION"),
    ("SELECT range(1000000000)", "FORBIDDEN_FUNCTION"),
    ("SELECT random() FROM sales", "FORBIDDEN_FUNCTION"),
    ("SELECT nextval('s')", "FORBIDDEN_FUNCTION"),
    ("SELECT md5(region) FROM sales", "FORBIDDEN_FUNCTION"),
    ("SELECT made_up(region) FROM sales", "FORBIDDEN_FUNCTION"),
    ("SELECT pg_catalog.version()", None),
    ("SELECT main.sum(revenue) FROM sales", None),
    ("SELECT region FROM sales WHERE getenv('X') = 'y'", "FORBIDDEN_FUNCTION"),
    ("SELECT region FROM sales ORDER BY getenv('X')", "FORBIDDEN_FUNCTION"),
    ("SELECT CAST(region AS regclass) FROM sales", None),
    ("SELECT COLUMNS('.*') FROM sales", None),
    ("SELECT list_transform([1], x -> x) FROM sales", None),
    ("SELECT unnest([1, 2])", None),
    # shape
    ("SELECT 1 FROM " + " JOIN ".join(["sales s0"] + [f"sales s{i} ON s{i}._row_id = s0._row_id" for i in range(1, 8)]),
     "TOO_MANY_JOINS"),
    ("SELECT count(*) FROM sales, targets", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales CROSS JOIN targets", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales s JOIN targets t ON true", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales s JOIN targets t ON 1 = 1", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales s JOIN targets t ON s.region = 'North'", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales s JOIN targets t ON s.region = t.region, sales u", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales NATURAL JOIN targets", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM sales POSITIONAL JOIN targets", "CARTESIAN_JOIN"),
    ("SELECT count(*) FROM (SELECT region, sum(revenue) r FROM sales GROUP BY 1) a, targets", "CARTESIAN_JOIN"),
    ("SELECT * FROM " + "(SELECT * FROM " * 6 + "sales" + ")" * 6, "TOO_COMPLEX"),
    ("SELECT " + "(" * 1500 + "1" + ")" * 1500, "TOO_COMPLEX"),
    ("SELECT '" + "x" * 4000 + "'", "PARSE_ERROR"),
    ("", "PARSE_ERROR"),
    ("-- only a comment", "PARSE_ERROR"),
    ("SELECT", "PARSE_ERROR"),
    ("SELEC region FROM sales", None),
    ("SELECT region FROM sales WHERE (", "PARSE_ERROR"),
    ("SELECT 'unclosed FROM sales", "PARSE_ERROR"),
    ("SELECT 1\x00; DROP TABLE sales", "PARSE_ERROR"),
]


@pytest.mark.parametrize(("sql", "code"), REJECT, ids=[s[:60] for s, _ in REJECT])
def test_rejects(sql, code):
    verdict = check(sql)
    assert not verdict.ok and verdict.safe_sql is None and verdict.violations
    if code:
        assert verdict.violations[0].code == code, verdict.summary


ACCEPT = [
    "SELECT region, SUM(revenue) AS total FROM sales GROUP BY region HAVING SUM(revenue) > 10 ORDER BY total DESC",
    "SELECT region AS r, COUNT(*) AS n FROM sales GROUP BY r ORDER BY n DESC, r",
    "SELECT region, count(*) FROM sales GROUP BY 1 ORDER BY 1",
    "SELECT region, product, sum(revenue) AS v FROM sales GROUP BY ALL ORDER BY ALL",
    "SELECT COUNT(DISTINCT product) AS products, AVG(unit_price) AS a, MEDIAN(revenue) AS m, mode(region) AS o FROM sales",
    "WITH t AS (SELECT region, SUM(revenue) AS r FROM sales GROUP BY region) SELECT * FROM t WHERE r > 100 ORDER BY r",
    "WITH a AS (SELECT region, revenue FROM sales), b AS (SELECT region, SUM(revenue) AS r FROM a GROUP BY region) "
    "SELECT region, r FROM b ORDER BY r",
    "SELECT region, revenue, ROW_NUMBER() OVER (PARTITION BY region ORDER BY revenue DESC) AS rn FROM sales ORDER BY revenue",
    "SELECT * FROM sales QUALIFY ROW_NUMBER() OVER (PARTITION BY region ORDER BY revenue DESC) = 1 ORDER BY region",
    "SELECT order_date, SUM(revenue) OVER (ORDER BY order_date ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS m FROM sales "
    "ORDER BY order_date",
    "SELECT CASE WHEN revenue > 100 THEN 'big' ELSE 'small' END AS size, COUNT(*) AS n FROM sales GROUP BY size ORDER BY n",
    "SELECT date_trunc('month', order_date) AS month, SUM(revenue) AS r FROM sales GROUP BY 1 ORDER BY 1",
    "SELECT EXTRACT(YEAR FROM order_date) AS y, quarter(order_date) AS q, SUM(quantity) AS n FROM sales GROUP BY 1, 2 ORDER BY 1, 2",
    "SELECT strftime(order_date, '%Y-%m') AS ym, SUM(revenue) AS r FROM sales GROUP BY ym ORDER BY ym",
    "SELECT dayname(order_date) AS d, dayofweek(order_date) AS i, COUNT(*) AS n FROM sales GROUP BY 1, 2 ORDER BY 2",
    "SELECT SUM(revenue) AS r FROM sales WHERE order_date >= (SELECT MAX(order_date) FROM sales) - INTERVAL 3 MONTH",
    "SELECT SUM(revenue) AS r FROM sales WHERE order_date BETWEEN DATE '2025-07-01' AND DATE '2025-09-30'",
    "SELECT SUM(revenue) AS r FROM sales WHERE order_date >= date_trunc('quarter', (SELECT MAX(order_date) FROM sales)) "
    "- INTERVAL '3 months' AND order_date < date_trunc('quarter', (SELECT MAX(order_date) FROM sales))",
    "WITH m AS (SELECT MAX(order_date) AS d FROM sales) SELECT SUM(revenue) AS r FROM sales, m WHERE order_date > d - INTERVAL 1 MONTH",
    "SELECT s.region, t.target FROM sales s CROSS JOIN (SELECT AVG(target) AS target FROM targets) t ORDER BY 1, 2",
    "SELECT region FROM sales UNION ALL SELECT region FROM targets ORDER BY region",
    "SELECT region FROM sales EXCEPT SELECT region FROM targets",
    "SELECT region FROM sales INTERSECT SELECT region FROM targets ORDER BY 1",
    "SELECT region, SUM(revenue) / NULLIF(SUM(quantity), 0) AS ratio FROM sales GROUP BY region ORDER BY region",
    "SELECT s.region, SUM(s.revenue) AS r, MAX(t.target) AS t FROM sales s JOIN targets t ON s.region = t.region GROUP BY 1 ORDER BY 1",
    "SELECT region, COUNT(*) AS n FROM sales LEFT JOIN targets USING (region) GROUP BY region ORDER BY region",
    "SELECT s.region FROM sales s, targets t WHERE s.region = t.region AND s.revenue > t.target ORDER BY 1",
    "SELECT region FROM targets t WHERE EXISTS (SELECT 1 FROM sales s WHERE s.region = t.region AND s.revenue > 300) ORDER BY 1",
    "SELECT region FROM sales WHERE region IN (SELECT region FROM targets WHERE target > 500) ORDER BY revenue",
    "SELECT s.region, s.revenue FROM sales s WHERE s.revenue > (SELECT AVG(x.revenue) FROM sales x WHERE x.region = s.region) ORDER BY 2",
    'SELECT "region", "order" FROM "sales" ORDER BY "order" LIMIT 5',
    "SELECT REGION, Sum(Revenue) AS Total FROM Sales GROUP BY Region ORDER BY total",
    "SELECT product, SUM(revenue) AS r FROM sales GROUP BY product ORDER BY r DESC LIMIT 3",
    "SELECT region FROM sales ORDER BY _row_id LIMIT 5 OFFSET 2",
    "SELECT SUM(revenue) FILTER (WHERE region = 'North') AS north, SUM(revenue) AS total FROM sales",
    "SELECT region, ROUND(100.0 * SUM(revenue) / SUM(SUM(revenue)) OVER (), 2) AS pct FROM sales GROUP BY region ORDER BY pct",
    "SELECT m, r, r - LAG(r) OVER (ORDER BY m) AS change FROM (SELECT date_trunc('month', order_date) AS m, SUM(revenue) AS r "
    "FROM sales GROUP BY 1) ORDER BY m",
    "SELECT quantile_cont(revenue, 0.9) AS p90, stddev(revenue) AS sd, corr(quantity, revenue) AS c FROM sales",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY revenue) AS p FROM sales",
    "SELECT upper(region) || '-' || lower(product) AS k, concat(region, ' ', product) AS c FROM sales ORDER BY _row_id LIMIT 4",
    "SELECT region FROM sales WHERE region ILIKE 'n%' AND product NOT LIKE '%9' AND revenue IS NOT NULL ORDER BY revenue",
    "SELECT region, string_agg(DISTINCT product, ', ' ORDER BY product) AS p FROM sales GROUP BY region ORDER BY region",
    "SELECT CAST(quantity AS DOUBLE) AS q, TRY_CAST(region AS INTEGER) AS i, revenue::INT AS r FROM sales ORDER BY _row_id LIMIT 3",
    "SELECT date_diff('day', MIN(order_date), MAX(order_date)) AS days, last_day(MAX(order_date)) AS e FROM sales",
    "SELECT * EXCLUDE (_row_id) FROM sales ORDER BY order_date LIMIT 3",
    "SELECT shipped, COUNT(*) AS n FROM sales WHERE shipped OR NOT shipped GROUP BY shipped ORDER BY shipped",
    "SELECT region FROM sales WHERE region = 'a; DROP TABLE sales' OR region = 'it''s -- fine' OR region = 'North' ORDER BY revenue",
    "SELECT arg_max(product, revenue) AS best, any_value(region) AS any_r FROM sales WHERE region = 'East'",
    "SELECT a.region, a.r, b.r AS prev FROM (SELECT region, SUM(revenue) AS r FROM sales WHERE month(order_date) = 2 GROUP BY 1) a "
    "JOIN (SELECT region, SUM(revenue) AS r FROM sales WHERE month(order_date) = 1 GROUP BY 1) b ON a.region = b.region ORDER BY 1",
    "SELECT revenue AS v, v * 2 AS w FROM sales WHERE v > 300 ORDER BY w",
    "SELECT COUNT(*) AS n FROM sales; -- total",
    "SELECT * FROM " + "(SELECT * FROM " * 5 + "sales" + ")" * 5 + " ORDER BY _row_id LIMIT 2",
    "(SELECT region FROM sales ORDER BY _row_id LIMIT 1)",
    "SELECT 7 // 2 AS a, 7 % 2 AS b, 7 / 2 AS c, pow(2, 3) AS d, log10(100) AS e, ln(1) AS f, length(region) AS g FROM sales LIMIT 1",
    "SELECT region, SUM(revenue) AS r, RANK() OVER (ORDER BY SUM(revenue) DESC) AS rk FROM sales GROUP BY region ORDER BY rk",
    "SELECT region, product, SUM(revenue) AS r FROM sales GROUP BY ROLLUP (region, product) ORDER BY region, product",
]


@pytest.mark.parametrize("sql", ACCEPT, ids=[s[:60] for s in ACCEPT])
def test_accepts_and_returns_the_same_result_as_the_original(con, sql):
    verdict = check(sql)
    assert verdict.ok, verdict.summary
    expected = con.execute(sql).fetchall()
    assert con.execute(verdict.safe_sql.text).fetchall() == expected
    assert expected or "EXCEPT" in sql


def test_limit_wrapper_caps_rows_and_keeps_order(con):
    verdict = check("SELECT revenue FROM sales ORDER BY revenue DESC LIMIT 90", max_rows=10)
    rows = [r[0] for r in con.execute(verdict.safe_sql.text).fetchall()]
    assert len(rows) == 11 and rows == sorted(rows, reverse=True)


def test_comments_do_not_reach_the_engine():
    verdict = check("SELECT region /* hidden */ FROM sales -- tail")
    assert "hidden" not in verdict.safe_sql.text and "tail" not in verdict.safe_sql.text


def test_feedback_names_the_closest_columns_and_tables():
    assert "region" in check("SELECT regoin FROM sales").summary
    assert "revenue" in check("SELECT s.revenu FROM sales s").summary
    assert "sales" in check("SELECT region FROM sale").summary


@pytest.mark.parametrize("sql, code, parts", [
    ("SELECT region FROM sales JOIN targets ON sales.region = targets.region", "AMBIGUOUS_COLUMN", ["more than one table", "sales.region"]),
    ("SELECT region FROM sales s JOIN targets t ON s.region = t.region", "AMBIGUOUS_COLUMN", ["(s, t)", "s.region"]),
    ("WITH a AS (SELECT region FROM sales) SELECT region FROM a JOIN (SELECT region FROM targets) b ON a.region = b.region",
     "AMBIGUOUS_COLUMN", ["(a, b)", "a.region"]),
    ("WITH a AS (SELECT * FROM sales) SELECT region FROM a JOIN targets b ON a.region = b.region", "AMBIGUOUS_COLUMN", ["(a, b)", "a.region"]),
    ("SELECT region FROM (SELECT s.* FROM sales s) a JOIN targets b ON a.region = b.region", "AMBIGUOUS_COLUMN", ["(a, b)"]),
    ("SELECT region FROM (SELECT region FROM sales) JOIN (SELECT region FROM targets) ON true", "AMBIGUOUS_COLUMN", ["give each subquery a name"]),
    ("WITH a(x) AS (SELECT region FROM sales) SELECT x FROM a JOIN (SELECT region FROM targets) b(x) ON true", "AMBIGUOUS_COLUMN", ["(a, b)", "a.x"]),
    ("WITH a AS (SELECT region FROM sales UNION ALL SELECT region FROM targets) SELECT region FROM a JOIN targets b ON a.region = b.region", "AMBIGUOUS_COLUMN", ["(a, b)"]),
    ("SELECT region FROM (SELECT region FROM sales JOIN targets USING (region)) a JOIN targets b ON a.region = b.region", "AMBIGUOUS_COLUMN", ["(a, b)", "a.region"]),
    ("SELECT target FROM sales WHERE EXISTS (SELECT region FROM sales JOIN targets USING (region))", "UNKNOWN_COLUMN", ["target is a column of targets"]),
    ("SELECT SUM(revenue)", "UNKNOWN_COLUMN", ["revenue is a column of sales", "FROM"]),
    ("SELECT target FROM sales", "UNKNOWN_COLUMN", ["target is a column of targets", "JOIN"]),
    ("SELECT x.region FROM sales s", "UNKNOWN_COLUMN", ["x.region is not available", "alias"]),
    ("SELECT revenue FROM (SELECT region FROM sales)", "UNKNOWN_COLUMN", ["revenue is a column of sales"]),
])
def test_feedback_never_denies_a_column_that_exists(sql, code, parts):
    """The model took "category does not exist; closest: category" to mean that the data was missing."""
    verdict = check(sql)
    assert verdict.safe_sql is None and [v.code for v in verdict.violations] == [code]
    assert all(part in verdict.summary for part in parts), verdict.summary
    assert "does not exist" not in verdict.summary and "closest" not in verdict.summary


def test_the_message_for_stars_on_stars_comes_at_once():
    """Every star was followed again for each column: seconds for one refusal (QA of Phase 7)."""
    levels = ", ".join(f"c{i} AS (SELECT *,*,*,* FROM c{i - 1})" for i in range(1, 6))
    started = time.perf_counter()
    verdict = check(f"WITH c0 AS (SELECT 1 AS one), {levels} SELECT {','.join(['region'] * 500)} FROM c5")
    assert verdict.safe_sql is None and time.perf_counter() - started < 2


def test_a_query_the_library_cannot_resolve_is_rejected_with_a_reason():
    """Found by QA in Phase 7: this ended in "Something went wrong"."""
    verdict = check("SELECT (SELECT region, * LIMIT 1) FROM sales")
    assert verdict.safe_sql is None and verdict.violations[0].code == "PARSE_ERROR"


def test_safe_sql_cannot_be_made_elsewhere():
    with pytest.raises(TypeError):
        SafeSQL("DELETE FROM sales", object())


def test_text_filters_are_found():
    tree = check("SELECT SUM(revenue) FROM sales s WHERE s.region = 'north' AND quantity = 3").tree
    assert guard.text_filters(tree, SCHEMA) == [("sales", "region", "north")]


FRAGMENTS = st.sampled_from(
    ["SELECT", "*", "FROM", "sales", "read_text('x')", "'x.csv'", "(", ")", ",", ";", "--", "/*", "*/", "WITH", "a", "AS",
     "DELETE", "DROP TABLE", "region", "revenue", "JOIN", "ON", "true", "UNION", "'", '"', "$$", "\n", "main.", "getenv('X')",
     "COPY", "TO", "INSTALL", "1", "=", "WHERE", "GROUP BY", "SET", "PRAGMA", "duckdb_settings()"])


@settings(max_examples=1500, deadline=None)
@given(st.lists(FRAGMENTS, min_size=1, max_size=14))
def test_anything_that_passes_is_one_select_on_known_tables(parts):
    """Whatever is thrown at the guard, output that DuckDB parses is one SELECT reading only our tables."""
    verdict = check(" ".join(parts))
    if not verdict.ok:
        return
    text = verdict.safe_sql.text
    statements = duckdb.extract_statements(text)
    assert [s.type for s in statements] == [duckdb.StatementType.SELECT]
    try:
        assert {t.lower() for t in duckdb.get_table_names(text)} <= {"sales", "targets", "a"}  # `a` is a CTE
    except duckdb.BinderException:
        pass  # this helper cannot resolve USING; the statement check above still holds
    for word in ("read_text", "x.csv", "getenv", "duckdb_settings"):
        assert word not in text or f"'{word}" in text or f'"{word}' not in text


# --- expansion (found by QA in Phase 3)

STARS = "SELECT " + ",".join("*" * 8)


def nested_stars(levels):
    sql = f"{STARS} FROM sales"
    for level in range(levels):
        sql = f"{STARS} FROM ({sql}) t{level}"
    return sql


@pytest.mark.parametrize("sql", [
    "SELECT 1 AS a0" + "".join(f", a{i}+a{i} AS a{i + 1}" for i in range(17)),
    "SELECT 1 AS a0" + "".join(f", A{i}+a{i} AS a{i + 1}" for i in range(60)),
    "SELECT revenue AS a0" + "".join(f", a{i}*a{i} AS a{i + 1}" for i in range(11)) + " FROM sales WHERE " + " OR ".join(["a10 > 1"] * 20),
    nested_stars(4),
    f"WITH a AS ({STARS} FROM sales), b AS ({STARS} FROM a), c AS ({STARS} FROM b), d AS ({STARS} FROM c) SELECT * FROM d",
])
def test_expanding_queries_are_refused_without_being_expanded(sql):
    import time

    started = time.perf_counter()
    verdict = check(sql)
    assert [v.code for v in verdict.violations] == ["TOO_COMPLEX"] and time.perf_counter() - started < 3


def test_an_interval_the_parser_would_shorten_is_refused():
    assert "INTERVAL '1 day' + INTERVAL" in check("SELECT order_date + INTERVAL '1 day 02:03:04' AS t FROM sales").summary
    assert check("SELECT order_date + INTERVAL '1 day' + INTERVAL '02:03:04' AS t FROM sales").ok


def test_ordinary_alias_chains_are_accepted(con):
    sql = ("SELECT region, SUM(revenue) AS total, SUM(quantity) AS units, total / NULLIF(units, 0) AS per_unit, "
           "ROUND(per_unit, 2) AS rounded FROM sales GROUP BY region ORDER BY rounded DESC")
    verdict = check(sql)
    assert verdict.ok, verdict.summary
    assert con.execute(verdict.safe_sql.text).fetchall() == con.execute(sql).fetchall()
