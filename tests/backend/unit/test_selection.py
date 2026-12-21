"""A result of picked rows ("the 3 lowest") must not be described as if it were all the data (QA of Phase 7, H1)."""

from datetime import date

import pyarrow as pa
import pytest

from app.narrative import facts, sentences, templates
from app.narrative.selection import UNKNOWN, picked

LOWEST = "SELECT product, SUM(revenue) AS total_revenue FROM sales GROUP BY product ORDER BY total_revenue LIMIT 3"
THREE = {"product": ["Dock Air", "Keyboard Lite", "Keyboard Core"], "total_revenue": [5117.85, 5377.48, 5678.15]}


def compute(sql, truncated=False, **columns):
    return facts.compute(pa.table(columns), truncated, picked(sql))


@pytest.mark.parametrize("sql, limit, by, lowest", [
    (LOWEST, 3, "total_revenue", True),
    ("SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1 ORDER BY SUM(revenue) DESC LIMIT 3", 3, "r", False),
    ("SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1 ORDER BY 2 DESC LIMIT 3", 3, "r", False),
    ("WITH a AS (SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1) SELECT * FROM a ORDER BY a.r LIMIT 3", 3, "r", True),
    ("SELECT product, revenue FROM sales ORDER BY quantity LIMIT 3", 3, None, False),
    ("SELECT product, revenue * 2 AS revenue FROM sales s ORDER BY s.revenue LIMIT 3", 3, None, False),
    ("SELECT product, revenue FROM sales LIMIT 3", 3, None, False),
])
def test_how_the_rows_were_picked(sql, limit, by, lowest):
    assert picked(sql) == {"limit": limit, "by": by, "lowest": lowest}


@pytest.mark.parametrize("sql", [
    "SELECT * FROM (SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1 ORDER BY r LIMIT 3) ORDER BY r DESC",
    "SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1 ORDER BY r LIMIT 3 OFFSET 3",
    "SELECT product, revenue FROM sales QUALIFY ROW_NUMBER() OVER (ORDER BY revenue) <= 3",
    "SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1 HAVING SUM(revenue) < 100",
    "WITH a AS (SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1) SELECT * FROM a WHERE r < 100",
    "WITH t AS (SELECT product, SUM(revenue) AS total FROM sales GROUP BY 1) SELECT p.product, t.total FROM products p JOIN t ON p.product = t.product WHERE t.total < 500",
    "WITH t AS (SELECT product, SUM(revenue) AS total FROM sales GROUP BY 1) SELECT p.product, t.total FROM products p, t WHERE p.product = t.product AND t.total > 5 ORDER BY t.total LIMIT 2",
    "WITH t AS (SELECT product, SUM(revenue) AS total FROM sales GROUP BY 1), a AS (SELECT AVG(total) AS m FROM t) SELECT t.product, t.total FROM t JOIN a ON t.total < a.m",
    "WITH t(p, n) AS (SELECT product, SUM(revenue) FROM sales GROUP BY 1) SELECT p, n FROM t WHERE n < 500",
    "WITH t AS (SELECT 'x' AS p, 0 AS n UNION ALL SELECT product, SUM(revenue) FROM sales GROUP BY 1) SELECT p, n FROM t WHERE n < 500",
    "WITH t AS (SELECT region, MIN(revenue) AS revenue FROM sales GROUP BY 1) SELECT s.product, s.revenue FROM sales s JOIN t USING (region, revenue)",
    "SELECT product, revenue FROM sales s WHERE revenue = (SELECT MIN(revenue) FROM sales b WHERE b.region = s.region)",
    "SELECT product, revenue FROM sales s WHERE revenue = (SELECT MIN(revenue) FROM sales b WHERE year(b.d) = year(s.d))",
    "SELECT a.product, a.revenue FROM sales a LEFT JOIN sales b ON a.region = b.region AND b.revenue > a.revenue WHERE b.region IS NULL",
    "SELECT DISTINCT ON (region) region, product, revenue FROM sales ORDER BY region, revenue",
    "SELECT product, revenue FROM sales EXCEPT SELECT product, revenue FROM returns",
    "SELECT product, r FROM (SELECT product, SUM(revenue) AS r, RANK() OVER (ORDER BY SUM(revenue)) AS k FROM sales GROUP BY 1) WHERE k <= 3",
    "SELECT ((", ])
def test_other_ways_to_pick_rows_are_noticed(sql):
    assert picked(sql) == UNKNOWN


@pytest.mark.parametrize("sql", [
    None,
    "SELECT region, SUM(revenue) AS r FROM sales WHERE product = 'x' GROUP BY 1 ORDER BY r DESC",
    "SELECT region, SUM(revenue) AS r, RANK() OVER (ORDER BY SUM(revenue) DESC) AS k FROM sales GROUP BY 1 ORDER BY k",
    "SELECT p.category, SUM(s.revenue) AS r FROM sales s JOIN products p ON s.product = p.product WHERE s.quantity > 2 GROUP BY 1",
    "WITH a AS (SELECT region, revenue * 2 AS r FROM sales) SELECT region, SUM(r) AS r FROM a WHERE region <> 'x' GROUP BY 1",
    "WITH a AS (SELECT region, SUM(revenue) AS revenue FROM sales WHERE revenue > 0 GROUP BY 1) SELECT * FROM a WHERE revenue IS NOT NULL",
    "WITH m AS (SELECT MAX(d) AS last FROM sales) SELECT region, SUM(revenue) AS r FROM sales, m WHERE d >= m.last - INTERVAL 3 MONTH GROUP BY 1",
    "SELECT region, SUM(revenue) AS r FROM sales WHERE d >= (SELECT MAX(d) FROM sales) - INTERVAL 3 MONTH GROUP BY 1",
])
def test_a_complete_result(sql):
    assert picked(sql) is None


def test_a_limit_after_brackets():
    assert picked("(SELECT product, SUM(revenue) AS r FROM sales GROUP BY 1) ORDER BY r LIMIT 3") == {"limit": 3, "by": None, "lowest": False}


def test_a_capped_result_and_equal_values_are_not_all_the_data():
    capped = sentences.write(compute(LOWEST.replace(" LIMIT 3", ""), truncated=True, **THREE))
    assert "top_three" not in capped and capped["highest_and_lowest"].startswith("Among these 3 rows, ")
    ones = compute("SELECT product, COUNT(*) AS orders FROM sales GROUP BY 1 HAVING COUNT(*) = 1", product=["a", "b"], orders=[1, 1])
    assert templates.answer(ones, []) == "Among these 2 rows, orders is 1 in all 2 rows."


def test_the_lowest_are_called_the_lowest():
    result = compute(LOWEST, **THREE)
    offered = sentences.write(result)
    text = "The 3 lowest by total revenue: Dock Air (5,117.85), Keyboard Lite (5,377.48), Keyboard Core (5,678.15)."
    assert templates.answer(result, []) == offered["highest_and_lowest"] == text
    assert "top_three" not in offered and "is highest" not in " ".join(offered.values())


def test_the_highest_and_a_long_list():
    many = {"product": [f"P{i}" for i in range(10)], "units": list(range(100, 90, -1))}
    sql = "SELECT product, SUM(quantity) AS units FROM sales GROUP BY 1 ORDER BY units DESC LIMIT 10"
    assert templates.answer(compute(sql, **many), []) == "The 10 highest by units run from P0 (100) to P9 (91)."


def test_a_limit_that_leaves_nothing_out_changes_nothing():
    sql = LOWEST.replace("LIMIT 3", "LIMIT 10")
    assert templates.answer(compute(sql, **THREE), []).startswith("Keyboard Core is highest at 5,678.15; Dock Air is lowest")
    assert "top_three" in sentences.write(compute(sql, **THREE))


def test_rows_picked_in_another_way_are_only_compared_with_each_other():
    offered = sentences.write(compute("SELECT product, SUM(revenue) AS total_revenue FROM sales GROUP BY 1 HAVING SUM(revenue) < 6000", **THREE))
    assert offered["highest_and_lowest"].startswith("Among these 3 rows, Keyboard Core is highest at 5,678.15")
    assert "top_three" not in offered


def test_an_order_that_the_rows_do_not_show_is_not_claimed():
    """Empty values, a capped result, or rows in another order than the SQL promises."""
    empty = THREE | {"total_revenue": [None, 5377.48, 5678.15]}
    for result in (compute(LOWEST, **empty), compute(LOWEST, truncated=True, **THREE), compute(LOWEST.replace(" LIMIT", " DESC LIMIT"), **THREE)):
        assert "3 lowest" not in templates.answer(result, []) and "3 highest" not in templates.answer(result, [])


def test_months():
    months = {"month": [date(2025, m, 1) for m in (9, 10, 8)], "revenue": [130.0, 125.0, 110.0]}
    best = sentences.write(compute("SELECT date_trunc('month', d) AS month, SUM(revenue) AS revenue FROM sales GROUP BY 1 ORDER BY revenue DESC LIMIT 3", **months))
    assert best["highest_and_lowest"] == "The 3 highest by revenue: 2025-09 (130), 2025-10 (125), 2025-08 (110)."
    assert not any("change" in name or "biggest" in name for name in best)
    latest = sentences.write(compute("SELECT date_trunc('month', d) AS month, SUM(revenue) AS revenue FROM sales GROUP BY 1 ORDER BY month DESC LIMIT 3", **months))
    assert latest["change_over_time"].startswith("From 2025-08 to 2025-10, revenue went from 110 to 125")
    assert latest["highest_and_lowest"].startswith("Among these 3 rows, revenue is highest for 2025-09")
    best_only = sentences.write(compute("SELECT date_trunc('month', d) AS month, SUM(revenue) AS revenue FROM sales GROUP BY 1 HAVING SUM(revenue) > 100", **months))
    assert best_only["change_over_time"].startswith("Among these 3 rows, from 2025-08 to 2025-10")
    assert latest["biggest_increase"].startswith("Among these 3 rows, the largest increase")
