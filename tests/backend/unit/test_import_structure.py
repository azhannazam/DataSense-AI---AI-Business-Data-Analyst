from datetime import datetime

import duckdb
import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.importer import naming
from app.importer.structure import analyse

BODY = [["2025-01-01", "North", "10", "1.5"], ["2025-01-02", "South", "20", "2.5"], ["2025-01-03", "East", "30", "3.5"]]
HEAD = ["Date", "Region", "Qty", "Amount"]


def reasons(found):
    return [(e.row, e.reason) for e in found.excluded]


def test_plain_table():
    found = analyse([HEAD, *BODY])
    assert (found.header_row, len(found.data), found.excluded) == (1, 3, [])
    assert [h[1] for h in found.headers] == HEAD


def test_title_blank_and_totals():
    found = analyse([["Report"], [], HEAD, *BODY, ["Total", None, "60", "7.5"], [], ["Printed by Ada"]])
    assert found.header_row == 3
    assert reasons(found) == [(1, "TITLE_ROW"), (7, "TOTALS_ROW"), (9, "FOOTER_ROW")]
    assert len(found.data) == 3


@pytest.mark.parametrize("row", [["Grand Total", None, "60", "7.5"], ["Subtotal", None, "60", None], [None, "SUM", "60", "7.5"],
                                 ["Total 2025", None, "60", "7.5"], [None, None, "60", "7.5"], ["total:", None, "1", None]])
def test_totals_variants(row):
    assert reasons(analyse([HEAD, *BODY, row])) == [(5, "TOTALS_ROW")]


@pytest.mark.parametrize("label", ["Total revenue", "Grand Total (USD)", "Overall total", "Summe", "Total sales", "Gesamt", "World"])
def test_complete_totals_row_is_recognised_by_label_or_sum(label):
    found = analyse([["Region", "Revenue"], ["North", "100"], ["South", "200"], ["East", "300"], [label, "600"]])
    assert reasons(found) == [(5, "TOTALS_ROW")] and len(found.data) == 3


def test_average_below_totals_and_many_notes():
    found = analyse([HEAD, *BODY, ["Total", None, "60", "7.5"], ["Average", None, "20", "2.5"], *[[f"note {i}"] for i in range(6)]])
    assert len(found.data) == 3 and [e.reason for e in found.excluded] == ["TOTALS_ROW"] * 2 + ["FOOTER_ROW"] * 6


def test_row_that_only_resembles_a_total_is_kept():
    assert len(analyse([["Region", "Revenue"], ["North", "100"], ["South", "200"], ["East", "300"], ["West", "601"]]).data) == 4
    assert len(analyse([["Item", "Qty"], *[["Total Care", str(i)] for i in (5, 9, 4)], ["Dock", "2"]]).data) == 4
    assert analyse([["Item", "Qty"], *[["Total Care", str(i)] for i in (5, 9, 4)], ["Dock", "2"]]).subtotals == 0


def test_subtotals_with_extra_words_are_counted():
    rows = [["Region", "Rep", "Qty"], ["N", "a", "1"], ["N", "b", "2"], ["North total", None, "3"], *[["S", "c", str(i)] for i in range(9)]]
    assert analyse(rows).subtotals == 1


@pytest.mark.parametrize("header", [
    ["Region", "2023", "2024", "2025"], ["Region", 2023, 2024, 2025], ["Region", "Jan 2025", "Feb 2025", "Mar 2025"],
    ["Region", datetime(2025, 1, 1), datetime(2025, 2, 1), datetime(2025, 3, 1)],
])
def test_years_and_months_are_headers(header):
    found = analyse([header, ["North", "10", "20", "30"], ["South", "11", "21", "31"]])
    assert found.header_row == 1 and len(found.data) == 2


def test_rows_of_years_are_not_headers():
    assert analyse([["North", "2023", "2024"], ["South", "2023", "2024"], ["East", "2023", "2024"]]).header_row is None


def test_placeholder_in_first_row_does_not_move_the_header():
    found = analyse([["Name", "City", "Team", "Score"], ["Al", "Paris", "Red", "N/A"], ["Bo", "Rome", "Blue", "5"], ["Cy", "Oslo", "Red", "7"], ["Di", "Bern", "Red", "9"]])
    assert found.header_row == 1 and len(found.data) == 4


def test_label_merged_downwards_names_its_column():
    found = analyse([["Region", "2024", None, "Note"], [None, "H1", "H2", None], ["North", "1", "2", "x"], ["South", "3", "4", "y"]])
    assert [h[1] for h in found.headers] == ["Region", "2024 H1", "2024 H2", "Note"]


def test_complete_row_named_total_is_data():
    assert analyse([HEAD, *BODY, ["2025-01-04", "Total Care", "60", "7.5"]]).excluded == []
    assert analyse([["Product", "Qty"], ["Cable", "1"], ["Dock", "2"], ["Total Care", "9"]]).excluded == []


def test_small_number_column_is_not_mistaken_for_totals():
    assert len(analyse([["n"], ["1"], ["2"], ["3"]]).data) == 3


def test_no_header():
    found = analyse(BODY)
    assert found.header_row is None and len(found.data) == 3
    assert naming.column_names(found.headers) == ["column_1", "column_2", "column_3", "column_4"]


def test_group_header_combines():
    found = analyse([[None, "Plan", None, "Actual", None], ["Dept", "H1", "H2", "H1", "H2"], ["A", "1", "2", "3", "4"]])
    assert found.multi_row
    assert [h[1] for h in found.headers] == ["Dept", "Plan H1", "Plan H2", "Actual H1", "Actual H2"]


def test_all_text_table_guesses_header():
    found = analyse([["Name", "City"], ["Ada", "Lisbon"], ["Ben", "Porto"]])
    assert found.header_row == 1 and found.header_guessed


def test_header_only_and_override():
    assert analyse([HEAD]).data == []
    assert analyse([HEAD, *BODY], header_override=0).header_row is None
    assert analyse([["junk", "x", "y", "z"], HEAD, *BODY], header_override=2).header_row == 2


def test_empty_columns_dropped_but_named_ones_kept():
    found = analyse([["a", None, "b", "c"], ["1", None, "2", None], ["3", None, "4", None]])
    assert [h[0] for h in found.headers] == [1, 3, 4]


def test_midtable_subtotals_are_counted():
    assert analyse([HEAD, *BODY, ["Subtotal", None, "60", None], *BODY, *BODY]).subtotals == 1


# --- names -------------------------------------------------------------------------------------------


def test_names():
    headers = [(1, "Order Date"), (2, "select"), (3, "2024 plan"), (4, ""), (5, "Größe (cm)"), (6, "売上"), (7, "order date")]
    assert naming.column_names(headers) == ["order_date", "c_select", "c_2024_plan", "column_4", "grosse_cm", "column_6", "order_date_2"]
    assert naming.table_names(["Sales 2025", "table", "sales-2025"]) == ["sales_2025", "t_table", "sales_2025_2"]


@given(st.lists(st.text(max_size=80), min_size=1, max_size=30))
def test_names_are_always_unique_and_usable(texts):
    names = naming.column_names(list(enumerate(texts, 1)))
    assert len(set(names)) == len(names)
    assert all(naming.IDENTIFIER.match(n) and len(n) <= naming.MAX_LENGTH for n in names)
    with duckdb.connect() as con:
        con.execute(f"CREATE TABLE t ({', '.join(n + ' INT' for n in names)})")
