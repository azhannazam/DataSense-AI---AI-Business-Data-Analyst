"""Chart rules (specification 9.7): every row of the rule table, the proposal check and the switcher."""

from datetime import date, datetime
from decimal import Decimal

import pyarrow as pa
import pytest

from app.charts import spec


def table(**columns):
    return pa.table(columns)


def months(n):
    return [date(2024 + i // 12, i % 12 + 1, 1) for i in range(n)]


CASES = [
    ("one number", table(total=[5]), "kpi"),
    ("one row, several numbers", table(a=[5], b=[6.5]), "bar"),
    ("time and number", table(month=months(10), revenue=[1.0] * 10), "line"),
    ("time and several numbers", table(month=months(10), a=[1.0] * 10, b=[2.0] * 10), "line"),
    ("time, category, number", table(month=[m for m in months(5) for _ in "ab"], region=list("ab") * 5, v=list(range(10))), "line"),
    ("few categories", table(region=list("abcd"), v=[1, 2, 3, 4]), "bar"),
    ("9 to 30 categories", table(p=[f"p{i}" for i in range(20)], v=list(range(20))), "hbar"),
    ("over 30 categories", table(p=[f"p{i}" for i in range(112)], v=list(range(112))), "hbar"),
    ("two categories", table(p=[f"p{i // 3}" for i in range(12)], r=list("abc") * 4, v=list(range(12))), "grouped_bar"),
    ("two numbers", table(x=[float(i) for i in range(20)], y=[float(i * i) for i in range(20)]), "scatter"),
    ("one numeric column", table(v=[float(i % 17) for i in range(60)]), "histogram"),
    ("no rows", table(region=pa.array([], pa.string()), v=pa.array([], pa.int64())), "none"),
    ("text only", table(region=list("abc")), "none"),
    ("too many time points", table(d=[datetime(2020, 1, 1 + i // 1440, i // 60 % 24, i % 60) for i in range(2500)], v=[1.0] * 2500), "none"),
    ("repeated categories", table(region=["a", "a", "b"], v=[1, 2, 3]), "none"),
    ("too many series", table(month=[m for m in months(3) for _ in range(9)], r=[f"r{i}" for i in range(9)] * 3, v=list(range(27))), "none"),
    ("year as number", table(year=[2023, 2024, 2025], v=[1.5, 2.5, 3.5]), "bar"),
]


@pytest.mark.parametrize(("data", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_rule_table(data, expected):
    chart, source = spec.choose(data, None)
    assert chart["type"] == expected and source == ("NONE" if expected == "none" else "RULES")
    assert chart["allowed"][-1] == "none"
    if expected not in ("none", "kpi"):
        fields = [chart["x"]["field"], *(m["field"] for m in chart["y"])]
        assert set(fields) <= set(chart["data"]["columns"]) and chart["title"]


def test_top_thirty_is_by_value_and_says_so():
    chart, _ = spec.choose(table(p=[f"p{i}" for i in range(112)], v=list(range(112))), None)
    assert len(chart["data"]["rows"]) == 30 and chart["data"]["rows"][0] == ["p111", 111]
    assert chart["note"] == "Showing top 30 of 112 categories" and chart["sort"] == "y_desc"


def test_a_valid_proposal_is_used():
    data = table(region=list("abcd"), revenue=[1.0, 2.0, 3.0, 4.0])
    chart, source = spec.choose(data, {"type": "hbar", "x": "region", "y": ["revenue"], "series": None, "title": "My title"})
    assert (chart["type"], chart["title"], source) == ("hbar", "Revenue by region", "LLM")


@pytest.mark.parametrize("proposal", [
    {"type": "pie"}, {"type": "scatter", "x": "region", "y": ["revenue"]}, {"type": "bar", "x": "nope", "y": ["revenue"]},
    {"type": "bar", "x": "region", "y": ["region"]}, {"type": "bar", "x": "revenue", "y": ["revenue"]},
    {"type": "bar", "x": "region", "y": "nope"}, {"type": None}, {"type": "bar", "x": "region", "y": ["revenue"], "series": "region"}, {},
])
def test_an_invalid_proposal_falls_back_to_the_rules(proposal):
    chart, source = spec.choose(table(region=list("abcd"), revenue=[1.0, 2.0, 3.0, 4.0]), proposal)
    assert (chart["type"], source) == ("bar", "RULES")


def test_switching_to_a_type_that_does_not_fit_is_refused():
    shape = spec.classify(table(region=list("abcd"), v=[1, 2, 3, 4]))
    with pytest.raises(spec.InvalidChart):
        spec.build(shape, "line")


def test_calendar_order_and_time_units():
    chart, _ = spec.choose(table(month=["March", "January", "February"], v=[3, 1, 2]), None)
    assert chart["x"]["order"] == ["January", "February", "March"] and chart["sort"] == "x_asc"
    for days, unit in ((months(5), "month"), ([date(2023, 1, 1), date(2024, 1, 1)], "year"), (months(12)[::3], "quarter"),
                       ([date(2025, 1, 6), date(2025, 1, 13)], "week"), ([date(2025, 1, 6), date(2025, 1, 7)], "day")):
        assert spec.granularity(days) == unit


def test_formats():
    def style(name, values):
        return spec.choose(table(region=[f"r{i}" for i in range(len(values))], **{name: values}), None)[0]["y"][0]["format"]

    assert style("orders", [1, 2]) == "number:0" and style("revenue", [Decimal("1.5"), Decimal("2.5")]) == "number:2"
    assert style("revenue", [2e7, 1.0]) == "compact" and style("share", [0.2, 0.8]) == "percent:1"
    assert style("revenue_pct", [20.0, 80.0]) == "percentvalue:1"


def test_measures_of_different_scale_do_not_share_an_axis():
    chart, _ = spec.choose(table(month=months(6), revenue=[9e6] * 6, orders=[40] * 6), None)
    assert [m["field"] for m in chart["y"]] == ["revenue"] and "Orders" in chart["note"]


def test_large_scatter_is_sampled_and_says_so():
    chart, _ = spec.choose(table(x=[float(i) for i in range(5000)], y=[float(i) for i in range(5000)]), None)
    assert len(chart["data"]["rows"]) == 2000 and "random sample" in chart["note"]


def test_histogram_counts_every_value():
    values = [float(i % 50) for i in range(500)] + [None, 900.0]
    chart, _ = spec.choose(table(v=values), None)
    assert sum(r[1] for r in chart["data"]["rows"]) == 501 and len(chart["data"]["rows"]) <= 40
    whole, _ = spec.choose(table(v=[i % 3 for i in range(40)]), None)
    assert sum(r[1] for r in whole["data"]["rows"]) == 40


def test_kpi_keeps_its_label():
    chart, _ = spec.choose(table(product=["Dock"], total=[12]), None)
    assert chart["type"] == "kpi" and chart["label"] == "Dock" and chart["value"] == 12


# --- found by QA in Phase 4


def chart_of(proposal=None, truncated=False, **columns):
    return spec.choose(table(**columns), proposal, truncated)[0]


def test_a_percent_sign_needs_a_clear_scale():
    def style(name, values):
        return chart_of(region=[f"r{i}" for i in range(len(values))], **{name: values})["y"][0]["format"]

    assert style("return_pct", [0.4, 0.8, 0.2]) == "number:2" and style("growth_share", [0.4, 1.2, 0.2]) == "number:2"
    assert style("share", [60.0, 40.0]) == "percentvalue:1" and style("discount_percent", [5.0, 12.5]) == "percentvalue:1"


@pytest.mark.parametrize("name", ["orders_this_month", "orders_last_year", "hours", "days_per_week"])
def test_amounts_with_a_period_in_the_name_are_charted(name):
    assert chart_of(region=list("abcd"), **{name: [8, 10, 9, 6]})["type"] == "bar"


def test_numbered_periods_are_labels():
    assert chart_of(week=list(range(1, 45)), v=[float(i) for i in range(44)])["x"]["field"] == "week"
    assert chart_of(month=[1, 2, 3], v=[3, 1, 2])["sort"] == "x_asc"


def test_identifiers_are_not_measured():
    both = chart_of(customer_id=[1001, 1002, 1003], customer_name=["A", "B", "C"], revenue=[5.0, 7.0, 6.0])
    assert (both["x"]["field"], [m["field"] for m in both["y"]]) == ("customer_name", ["revenue"])
    alone = chart_of(customer_id=list(range(1000, 1012)), revenue=[float(i) for i in range(12)])
    assert (alone["type"], alone["x"]["field"]) == ("hbar", "customer_id")


@pytest.mark.parametrize("texts", [["Jan 2025", "Feb 2025", "Oct 2025"], ["Q3 2024", "Q4 2024", "Q1 2025"], ["2024-Q4", "2025-Q1"], ["Mon", "Tue", "Sun"]])
def test_periods_written_as_text_are_in_calendar_order(texts):
    assert chart_of(period_name=texts[::-1], v=list(range(len(texts))))["x"]["order"] == texts
    assert spec.calendar_order(["May", "Marigold"]) is None and spec.calendar_order(["Jan 2025", "Feb"]) is None


def test_single_days_and_hours_are_not_months():
    assert spec.granularity([date(2025, 7, 1)], "order_date") == "day" and spec.granularity([date(2025, 7, 1)], "month") == "month"
    assert spec.granularity([datetime(2025, 7, 1, 9), datetime(2025, 7, 1, 10)]) == "day"


def test_missing_periods_keep_their_place():
    chart = chart_of(month=[date(2025, m, 1) for m in (1, 2, 3, 8, 12)], v=[1, 2, 3, 4, 5])
    assert len(chart["data"]["rows"]) == 12 and chart["note"] == "No data for 7 months"
    assert sum(r[1] is not None for r in chart["data"]["rows"]) == 5


def test_the_title_names_what_is_drawn_and_nothing_else():
    chart = chart_of({"type": "bar", "x": "region", "y": ["v"], "series": None, "title": "Profit by region"}, region=list("abc"), v=[1, 2, 3])
    assert chart["title"] == "V by region"


def test_a_measure_that_is_left_out_is_mentioned():
    chart = chart_of(None, region=list("abc"), orders=[1, 2, 3], returns=[3, 2, 1])
    assert chart["type"] == "bar" and chart["note"] == "Only in the table: Returns"


def test_an_empty_name_is_a_series_too():
    chart = chart_of(None, month=[date(2025, m, 1) for m in (1, 1, 2, 2)], region=["a", None, "a", None], v=[1, 2, 3, 4])
    assert chart["type"] == "line" and chart["series"]["field"] == "region"


def test_cut_off_results_are_marked_on_the_chart():
    assert "Only the first 60 rows" in chart_of(truncated=True, v=[float(i) for i in range(60)])["note"]


def test_empty_columns_and_odd_measures():
    assert chart_of(v=pa.array([None] * 40, pa.float64()))["type"] == "none"
    assert chart_of(returns=[0], orders=[40], revenue=[100])["y"][0]["field"] == "value"
    assert chart_of(revenue=[1e6], orders=[40])["type"] == "none"  # a table says it better than one bar
    whole = chart_of(v=[i % 4 for i in range(40)])
    assert all(" to " not in r[0] or int(r[0].split(" to ")[0]) < int(r[0].split(" to ")[1]) for r in whole["data"]["rows"])


@pytest.mark.parametrize("bad", [{"y": 5}, {"x": ["region"]}, {"series": {"a": 1}}])
def test_malformed_proposals_are_discarded(bad):
    chart, source = spec.choose(table(region=list("abc"), v=[1, 2, 3]), {"type": "bar", "x": "region", "y": ["v"], "series": None} | bad)
    assert (chart["type"], source) == ("bar", "RULES")
