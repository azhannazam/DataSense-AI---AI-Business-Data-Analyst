"""Section 13.2: for each detector an injected anomaly is found and clean data is left alone."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.anomaly import detectors as d
from app.anomaly.common import Thresholds, severity, show, show_outside
from app.anomaly.detectors.quality import distance
from app.anomaly.detectors.timeseries import aggregate, choose_granularity

T = Thresholds()
RNG = np.random.default_rng


def column(values, start=2):
    return pd.Series(list(values), index=range(start, start + len(values)))


def normal(n=500, seed=1, mean=100.0, spread=10.0):
    return RNG(seed).normal(mean, spread, n).clip(mean - 2.8 * spread, mean + 2.8 * spread)


# --- NUMERIC_OUTLIER ---------------------------------------------------------------------------------


def test_outliers_are_found_with_range_and_severity():
    values = normal()
    values[10], values[20] = 400, 155
    report = d.numeric_outliers(column(values), "unit_cost", T, "EUR")
    assert [f.row_ids for f in report.findings] == [[12], [22]]
    strong, weak = report.findings
    assert strong.severity == "HIGH" and weak.severity in ("LOW", "MEDIUM")
    assert strong.observed == 400 and 60 < strong.low < 75 and 125 < strong.high < 145
    assert "Unit cost in source row 12 is 400 EUR, far above the expected range" in strong.explanation


def test_clean_constant_and_short_columns_give_nothing():
    assert d.numeric_outliers(column(normal()), "x", T).findings == []
    assert d.numeric_outliers(column([5.0] * 200), "x", T).findings == []
    assert d.numeric_outliers(column([1, 2, 3, 900]), "x", T).findings == []
    assert d.numeric_outliers(column([None] * 50), "x", T).findings == []


def test_mad_zero_falls_back_to_quartile_fences():
    values = [0.0] * 160 + [float(i % 20 + 1) for i in range(100)] + [1e8]
    report = d.numeric_outliers(column(values), "fee", T)
    assert report.findings[0].observed == 1e8 and "Quartile fences" in report.findings[0].method


def test_skewed_values_are_judged_on_a_log_scale():
    values = np.exp(RNG(3).normal(5, 0.9, 2000).clip(2.4, 7.6))
    assert d.numeric_outliers(column(values), "amount", T).findings == []
    values[7] = 5_000_000
    found = d.numeric_outliers(column(values), "amount", T).findings
    assert [f.row_ids for f in found] == [[9]] and "log scale" in found[0].method


def test_one_extreme_value_does_not_switch_to_the_log_scale():
    values = RNG(4).uniform(30, 600, 300)
    values[0] = 30_000
    found = d.numeric_outliers(column(values), "amount", T).findings
    assert [f.row_ids for f in found] == [[2]] and "log" not in found[0].method


def test_heavy_tail_is_reported_once():
    values = np.concatenate([normal(900), np.linspace(500, 9000, 100)])
    report = d.numeric_outliers(column(values), "amount", T)
    assert report.findings == [] and "heavy-tailed" in report.notes[0]


# --- GROUP_OUTLIER -----------------------------------------------------------------------------------


def salaries():
    values = np.concatenate([normal(60, 1, 40_000, 2_000), normal(60, 2, 90_000, 4_000)])
    values[5] = 90_000  # ordinary overall, not for Support
    return column(values), column(["Support"] * 60 + ["Engineering"] * 60)


def test_value_ordinary_overall_but_not_in_its_group():
    values, groups = salaries()
    assert d.numeric_outliers(values, "salary", T).findings == []
    found = d.group_outliers(values, groups, "salary", "department", T).findings
    assert [(f.row_ids, f.group) for f in found] == [([7], {"department": "Support"})]
    assert "for department Support" in found[0].explanation
    assert d.group_outliers(values, groups, "salary", "department", T, exclude={7}).findings == []


def test_grouping_that_explains_nothing_is_skipped_unless_asked():
    values = normal(400)
    values[3] = 200
    groups = column(RNG(0).choice(["a", "b"], 400))
    assert d.group_outliers(column(values), groups, "x", "approver", T).findings == []
    assert len(d.group_outliers(column(values), groups, "x", "approver", T, always=True).findings) == 1


def test_small_groups_and_too_many_groups_are_skipped():
    values, _ = salaries()
    assert d.group_outliers(values, column([str(i) for i in range(120)]), "salary", "person", T).findings == []
    assert d.group_outliers(values, column(["a"] * 5 + ["b"] * 115), "salary", "x", T, always=True).findings == []


# --- TIME_SERIES -------------------------------------------------------------------------------------


def daily(days=180, seed=5, weekly=True, start="2025-01-01"):
    times = pd.Series(pd.date_range(start, periods=days))
    shape = np.array([1, 1.1, 1.1, 1, 1, 0.5, 0.4])[times.dt.dayofweek] if weekly else np.ones(days)
    return times, pd.Series(1000 * shape * RNG(seed).uniform(0.95, 1.05, days))


def test_spike_and_drop_are_found_on_their_day():
    times, values = daily()
    values[100] *= 3
    values[40] *= 0.2
    found = d.time_series(times, values, "revenue", T, time_column="day").findings
    assert {f.start for f in found} == {str(times[100].date()), str(times[40].date())}
    top = found[0]
    assert (top.start, top.severity, top.context["granularity"]) == (str(times[100].date()), "HIGH", "DAY")
    assert top.low < values[100] / 3 < top.high < top.observed


def test_weekends_are_not_anomalies():
    times, values = daily()
    assert d.time_series(times, values, "revenue", T).findings == []


def test_steady_growth_is_not_an_anomaly():
    times = pd.Series(pd.date_range("2021-01-01", periods=48, freq="MS"))
    values = pd.Series(np.arange(48) * 500 + RNG(1).uniform(950, 1050, 48))
    assert d.time_series(times, values, "revenue", T).findings == []


def test_constant_and_short_series_are_skipped():
    times, _ = daily(90)
    assert d.time_series(times, pd.Series([7.0] * 90), "x", T).findings == []
    assert d.time_series(times[:15], pd.Series(range(15)), "x", T).findings == []
    assert d.time_series(pd.Series([pd.NaT] * 30), pd.Series(range(30)), "x", T).findings == []


def test_period_that_only_holds_a_known_outlier_is_not_reported_again():
    times, values = daily()
    times = pd.concat([times, times, times, times[100:101]], ignore_index=True)
    values = pd.concat([values, values, values, pd.Series([50_000.0])], ignore_index=True)
    assert len(d.time_series(times, values, "revenue", T).findings) == 1
    assert d.time_series(times, values, "revenue", T, exclude={540}).findings == []


def test_period_made_of_odd_rows_is_still_a_finding():
    times, values = daily()
    times, values = pd.concat([times] * 3, ignore_index=True), pd.concat([values] * 3, ignore_index=True)
    odd = {100, 280, 460}
    values[list(odd)] *= 4
    assert [f.start for f in d.time_series(times, values, "revenue", T, exclude=odd).findings] == [str(times[100].date())]


def test_granularity_follows_the_data():
    assert choose_granularity(pd.Series(pd.date_range("2025-01-01", periods=90))) == "DAY"
    assert choose_granularity(pd.Series(pd.date_range("2025-01-01", periods=30, freq="W"))) == "WEEK"
    assert choose_granularity(pd.Series(pd.date_range("2022-01-01", periods=30, freq="MS"))) == "MONTH"
    assert choose_granularity(pd.Series(pd.date_range("2025-01-01", periods=8))) is None


def test_half_finished_last_month_is_not_a_drop():
    times = pd.Series(pd.date_range("2023-01-01", "2025-03-08"))
    totals = aggregate(times, pd.Series(1.0, index=times.index), "SUM", "MONTH")
    assert str(totals.index[-1]) == "2025-02" and str(totals.index[0]) == "2023-01"


def test_row_counts_and_averages():
    times, values = daily(120, weekly=False)
    many = pd.concat([times, pd.Series([times[60]] * 12)], ignore_index=True)
    found = d.time_series(many.repeat(5).reset_index(drop=True), None, "rows", T, how="COUNT").findings
    assert [f.observed for f in found] == [65] and found[0].explanation.startswith("Number of rows on")
    values[30] = 2000
    assert len(d.time_series(times, values, "price", T, how="AVG").findings) == 1


# --- quality -----------------------------------------------------------------------------------------


def test_duplicates():
    table = pd.DataFrame({"a": ["x", "y", "x", "z", "x"], "b": [1, 2, 1, None, 1]}, index=[2, 3, 4, 5, 6])
    found = d.duplicate_rows(table).findings
    assert [f.row_ids for f in found] == [[2, 4, 6]] and "3 times" in found[0].explanation
    assert d.duplicate_rows(table.drop_duplicates()).findings == []
    empty = pd.DataFrame({"a": [None, None], "b": ["q", "q"]}, index=[2, 3])
    assert len(d.duplicate_rows(empty).findings) == 1
    many = pd.DataFrame({"a": [i // 2 for i in range(200)]}, index=range(2, 202))
    summary = d.duplicate_rows(many).findings
    assert len(summary) == 1 and "100 different rows" in summary[0].explanation and summary[0].affected == 200


def test_typos_and_spelling_variants():
    labels = ["North"] * 500 + ["South"] * 480 + ["Nroth"] * 2 + ["SOUTH"] + ["Model 3"] * 300 + ["Model 4"]
    found = d.rare_categories(column(labels), "region", T).findings
    assert {f.context["value"]: f.context["similar"] for f in found} == {"Nroth": "North", "SOUTH": "South"}
    assert all(f.severity == "LOW" for f in found)


@pytest.mark.parametrize("rare", ["Madrid", "West", "Norway"])
def test_rare_but_different_labels_are_fine(rare):
    assert d.rare_categories(column(["North"] * 500 + ["East"] * 500 + [rare]), "region", T).findings == []


def test_edit_distance():
    assert distance("nroth", "north", 2) == 1 and distance("travle", "travel", 2) == 1
    assert distance("kitten", "sitting", 5) == 3 and distance("abc", "abcdefgh", 2) == 3


def test_missing_spike_is_one_run_of_periods():
    times = pd.Series(pd.date_range("2025-01-01", periods=120).repeat(30))
    values = pd.Series(["x"] * len(times), dtype=object)
    values[(times >= "2025-03-03") & (times <= "2025-03-05") & (RNG(1).random(len(times)) < 0.7)] = None
    values[::200] = None
    found = d.missing_spikes(values, times, "seller", T, "day").findings
    assert [(f.start, f.end) for f in found] == [("2025-03-03", "2025-03-05")]
    assert d.missing_spikes(pd.Series(["x"] * len(times)), times, "seller", T).findings == []
    evenly = pd.Series([None if i % 4 == 0 else "x" for i in range(len(times))])
    assert d.missing_spikes(evenly, times, "seller", T).findings == []


def test_invalid_numbers_and_percentages():
    values = normal(400)
    values[9] = -50
    found = d.invalid_values(column(values), "quantity", T).findings
    assert [f.row_ids for f in found] == [[11]] and "zero or more" in found[0].explanation
    assert d.invalid_values(column(normal(400, mean=0)), "balance", T).findings == []
    rates = [0.2] * 300 + [2.3]
    assert d.invalid_values(column(rates), "tax", T, unit="%").findings[0].observed == 2.3
    assert d.invalid_values(column([20.0] * 300 + [130.0]), "tax_pct", T).findings[0].high == 100
    assert d.invalid_values(column([20.0] * 300 + [130.0]), "price", T).findings == []


def test_invalid_dates():
    days = pd.Series(pd.date_range("2024-01-01", periods=300), index=range(2, 302))
    days.loc[5], days.loc[6] = pd.Timestamp("2052-03-01"), pd.Timestamp("1925-06-15")
    found = d.invalid_values(days, "hired", T, is_date=True, today=date(2025, 6, 1)).findings
    assert {f.row_ids[0] for f in found} == {5, 6}
    births = pd.Series(pd.date_range("1950-01-01", periods=300, freq="40D"))
    assert d.invalid_values(births, "born", T, is_date=True, today=date(2025, 6, 1)).findings == []


def test_isolation_forest_is_deterministic():
    table = pd.DataFrame({"a": normal(600, 1), "b": normal(600, 2), "c": normal(600, 3)}, index=range(2, 602))
    table.loc[50] = [190, 10, 190]
    first, second = (d.multivariate(table, T).findings for _ in range(2))
    assert first == second and first[0].row_ids == [50]
    assert d.multivariate(table[["a"]], T).findings == []


def test_wording_helpers():
    assert [severity(s) for s in (3.6, -5, 8)] == ["LOW", "MEDIUM", "HIGH"]
    assert [show(1234.5), show(0.125, "%"), show(3), show(0.00123), show(None)] == ["1,234.50", "12.5%", "3", "0.00123", "unknown"]


# --- found by QA in Phase 5


def test_what_could_not_be_checked_is_said():
    assert "only 4 values" in d.numeric_outliers(column([1, 2, 3, 900]), "x", T).skipped
    assert "same" in d.numeric_outliers(column([1.0] * 160 + [2.0] * 39 + [500.0]), "x", T).skipped
    days = column(pd.date_range("2025-01-01", periods=5))
    assert "at least 12" in d.time_series(days, column([1.0] * 5), "x", T).skipped
    assert d.numeric_outliers(column(normal()), "x", T).skipped is None


def test_eighteen_months_are_enough():
    months = column(pd.date_range("2024-01-01", periods=18, freq="MS"))
    values = normal(18, mean=1000, spread=20)
    values[9] = 9000
    assert [f.start for f in d.time_series(months, column(values), "revenue", T).findings] == ["2024-10-01"]


def test_one_mistyped_date_does_not_hide_unusual_days():
    days = pd.date_range("2025-01-01", periods=400).to_series().reset_index(drop=True)
    days[5] = pd.Timestamp("2052-01-06")
    assert choose_granularity(days) == "DAY"


def test_a_day_without_rows_is_found_but_not_a_day_that_is_always_empty():
    working = [x for x in pd.date_range("2025-01-01", periods=150) if x.dayofweek != 6]
    missing = pd.Timestamp("2025-04-16")
    times = column([x for x in working if x != missing for _ in range(20)])
    found = d.time_series(times, None, "rows", T, how="COUNT", granularity="DAY").findings
    assert [(f.start, f.observed) for f in found] == [("2025-04-16", 0.0)]


def test_growth_rates_may_be_negative_or_above_100():
    values = list(RNG(4).uniform(-20, 80, 496)) + [135.0] * 4
    assert d.invalid_values(column(values), "growth_pct", T).findings == []


def test_a_value_just_outside_never_reads_like_the_limit():
    assert show_outside(0.0912, 0.045, 0.0908, "%") == ("9.120%", "4.500%", "9.080%")
    assert show_outside(20.0, 1.0, 5.0) == ("20", "1", "5")
