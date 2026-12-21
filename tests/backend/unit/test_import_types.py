from datetime import datetime

import pandas as pd
import pytest

from app.importer import types


@pytest.mark.parametrize(("text", "style", "expected"), [
    ("1,234.50", "POINT", (1234.5, None)), ("1.234,50", "COMMA", (1234.5, None)), ("(500)", "POINT", (-500, None)),
    ("-500", "POINT", (-500, None)), ("500-", "POINT", (-500, None)), ("$1,200", "POINT", (1200, "USD")),
    ("12%", "POINT", (0.12, "%")), ("-$5", "POINT", (-5, "USD")), ("$-5.5", "POINT", (-5.5, "USD")),
    ("(€1.000,25)", "COMMA", (-1000.25, "EUR")), ("1 234 567", "POINT", (1234567, None)), ("99 EUR", "POINT", (99, "EUR")),
    ("1 234,5", "COMMA", (1234.5, None)), ("1e3", "POINT", (1000, None)), ("USD 12.5", "POINT", (12.5, "USD")),
    (".5", "POINT", (0.5, None)), ("+7", "POINT", (7, None)), ("−3", "POINT", (-3, None)), ("(-5)", "POINT", (-5, None)), ("₹1,23,456.50", "POINT", (123456.5, "INR")), ("12,5%", "COMMA", (0.125, "%")),
])
def test_numbers(text, style, expected):
    number, unit = types.parse_number(text, style)
    assert number == pytest.approx(expected[0]) and unit == expected[1]


@pytest.mark.parametrize("text", ["n/a", "", "-", "1,23", "12,34.5", "1.2.3", "abc12", "12abc", "$", "%", "inf", "nan", "2025-01-01", "--"])
def test_not_numbers(text):
    assert types.parse_number(text) is None


@pytest.mark.parametrize(("text", "order", "expected"), [
    ("2025-03-04", "DMY", datetime(2025, 3, 4)), ("04/03/2025", "DMY", datetime(2025, 3, 4)),
    ("04/03/2025", "MDY", datetime(2025, 4, 3)), ("4.3.25", "DMY", datetime(2025, 3, 4)),
    ("2025-03-04T10:20:30Z", "DMY", datetime(2025, 3, 4, 10, 20, 30)), ("3/4/2025 1:05 PM", "MDY", datetime(2025, 3, 4, 13, 5)),
    ("4 Mar 2025", "DMY", datetime(2025, 3, 4)), ("March 4, 2025", "DMY", datetime(2025, 3, 4)),
    ("Jan 2025", "DMY", datetime(2025, 1, 1)), ("12/31/1999 12:00 AM", "MDY", datetime(1999, 12, 31)),
])
def test_dates(text, order, expected):
    assert types.parse_datetime(text, order) == expected


@pytest.mark.parametrize("text", ["31/02/2025", "2025-13-01", "hello 5", "12", "1.5", "99/99/9999", "0001-01-01"])
def test_not_dates(text):
    assert types.parse_datetime(text) is None


def test_excel_serials_only_when_asked():
    assert types.parse_datetime(45720, serials=True) == datetime(2025, 3, 4)
    assert types.parse_datetime(45720) is None


def infer(values, style="POINT", order="DMY", flag=False):
    return types.infer(pd.Series(values, dtype=object), style, order, flag)


@pytest.mark.parametrize(("values", "expected"), [
    (["1", "2", "3"], "INTEGER"), (["1", "2.5"], "DECIMAL"), (["1.00", "2.00"], "DECIMAL"), (["00123", "00456"], "TEXT"),
    (["1234567890123456"], "TEXT"), ([1234567890123456], "TEXT"), (["yes", "no"], "BOOLEAN"), ([True, False], "BOOLEAN"),
    (["0", "1", "1"], "INTEGER"), (["2025-01-01", "2025-01-02"], "DATE"), (["2025-01-01 10:00", "2025-01-02"], "DATETIME"),
    (["a", "1"], "TEXT"), (["1E+20", "5"], "DECIMAL"), ([6.02e23, 4], "DECIMAL"),
    (["+639171000000", "+639171000001"], "TEXT"), (["2025-01-01", "9999-12-31"], "DATE"), ([None, None], "TEXT"), (["5%", "7%"], "DECIMAL"), ([1, 2.5], "DECIMAL"), (["1", "x"] * 5, "TEXT"),
    (["1"] * 99 + ["n/a"], "INTEGER"), (["1"] * 95 + ["n/a"] * 5, "TEXT"), (["2025-01-01"] * 96 + ["?"] * 4, "DATE"),
])
def test_inference(values, expected):
    assert infer(values) == expected


def test_zero_one_is_boolean_only_for_flag_names():
    assert infer(["0", "1"], flag=True) == "BOOLEAN"


def test_one_decimal_among_many_integers_is_not_lost():
    assert infer(["1"] * 999 + ["2.5"]) == "DECIMAL"


def test_failures_become_null_and_are_reported():
    raw = pd.Series(["1", "n/a", None, "n/a", "x"], dtype=object)
    out = types.convert(raw, "DECIMAL")
    assert out.failed.tolist() == [False, True, False, True, True]
    assert out.examples == ["n/a", "x"]
    assert out.values.isna().sum() == 4


def test_integer_override_does_not_round():
    out = types.convert(pd.Series(["1", "2.5"], dtype=object), "INTEGER")
    assert out.values.tolist()[0] == 1 and out.failed.tolist() == [False, True]


def test_date_order_and_decimal_votes():
    assert types.date_order_votes(["25/01/2025", "01/02/2025", "03/03/2025"]) == {"DMY": 1, "AMBIGUOUS": 1}
    assert types.date_order_votes(["01/25/2025"]) == {"MDY": 1}
    votes = types.decimal_style_votes(["1.234,50", "3,5", "1.5", "1,234", "x"])
    assert votes == {"COMMA": 2, "POINT": 1, "UNDECIDED": 1}


def test_large_columns_are_sampled_deterministically():
    column = pd.Series([str(i) for i in range(250_000)], dtype=object)
    assert len(types.sample_of(column)) == types.SAMPLE_ALL_BELOW
    assert types.sample_of(column).equals(types.sample_of(column))


@pytest.mark.parametrize(("values", "expected"), [
    (["0,125", "0,144"], {"COMMA": 2}), (["0.125"], {"POINT": 1}), (["1.234.567"], {"COMMA": 1}), (["1,234,567"], {"POINT": 1}),
    (["1.037", "2,074"], {"UNDECIDED": 2}), (["1 101,50"], {"COMMA": 1}),
])
def test_three_digit_groups_vote_only_when_unambiguous(values, expected):
    assert types.decimal_style_votes(values) == expected


def test_whole_numbers_stay_exact():
    raw = pd.Series(["1234567890123456789", "9007199254740993", "-9007199254740993", "1E+20", 9007199254740993, "12"], dtype=object)
    out = types.convert(raw, "INTEGER")
    assert out.values.dropna().tolist() == [1234567890123456789, 9007199254740993, -9007199254740993, 9007199254740993, 12]
    assert out.failed.tolist() == [False, False, False, True, False, False]


@pytest.mark.parametrize(("rare", "common", "expected"), [
    ("01234", "{i}", "TEXT"), ("2.5", "{i}", "DECIMAL"), ("1E+20", "{i}", "DECIMAL"), ("2025-01-05 13:45:00", "2025-01-05", "DATETIME"),
])
def test_rare_values_outside_the_sample_decide_the_type(rare, common, expected):
    values = [common.format(i=i % 5000 + 10) for i in range(220_000)]
    column = pd.Series(values, dtype=object)
    missed = sorted(set(range(60_000, 220_000)) - set(types.sample_of(column).index))[0]
    column[missed] = rare
    assert rare not in set(types.sample_of(column))
    assert types.infer(column, "POINT", "DMY") == expected
