import hashlib
import io
from datetime import date

import duckdb
import openpyxl
import pytest
from backend.conftest import code
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.config import ROOT, get_config
from app.importer import loader, pipeline

CSV = "date,region,amount\n2025-01-13,North,10.5\n2025-01-14,South,20\n2025-01-15,East,30\n"


def ready(api, content: bytes | str, name="data.csv"):
    body = content.encode() if isinstance(content, str) else content
    dataset = api.upload(name, body).json()
    api.drain()
    return api.get(f"/datasets/{dataset['id']}").json()


def confirmed(api, content, name="data.csv"):
    dataset = ready(api, content, name)
    if dataset["status"] == "NEEDS_REVIEW":
        assert api.post(f"/datasets/{dataset['id']}/confirm-import").status_code == 202
        api.drain()
        dataset = api.get(f"/datasets/{dataset['id']}").json()
    assert dataset["status"] == "READY", dataset
    return dataset


def rows(api, dataset, table=0, **params):
    table_id = dataset["tables"][table]["id"]
    return api.get(f"/datasets/{dataset['id']}/tables/{table_id}/rows", params=params).json()


def codes(dataset):
    return {w["code"] for w in dataset["warnings"]}


def book(**sheets) -> bytes:
    out, workbook = io.BytesIO(), openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, values in sheets.items():
        sheet = workbook.create_sheet(name)
        for row in values:
            sheet.append(row)
    workbook.save(out)
    return out.getvalue()


def test_clean_csv_imports_without_review(admin):
    dataset = ready(admin, CSV)
    assert (dataset["status"], dataset["total_rows"], dataset["warnings"]) == ("READY", 3, [])
    page = rows(admin, dataset)
    assert page["rows"][0] == [2, "2025-01-13", "North", "10.50"]
    columns = admin.get(f"/datasets/{dataset['id']}/schema").json()["tables"][0]["columns"]
    assert [(c["data_type"], c["semantic_role"]) for c in columns] == [("DATE", "TIME"), ("TEXT", "DIMENSION"), ("DECIMAL", "MEASURE")]
    assert columns[2]["mean"] == pytest.approx(60.5 / 3)
    assert columns[2]["median"] == 20


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_delimiters(admin, delimiter):
    assert ready(admin, CSV.replace(",", delimiter))["column_count"] == 3


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "latin-1"])
def test_encodings(admin, encoding):
    dataset = confirmed(admin, "city,n\nMálaga,1\nKöln,2\n".encode(encoding))
    assert [r[1] for r in rows(admin, dataset)["rows"]] == ["Málaga", "Köln"]


def test_quoted_newlines_and_delimiters(admin):
    dataset = confirmed(admin, 'name,n\n"a, ""b""\nc",1\nplain,2\n')
    assert rows(admin, dataset)["rows"] == [[2, 'a, "b"\nc', 1], [3, "plain", 2]]


def test_ragged_rows(admin):
    good = "".join(f"x{i},{i},z\n" for i in range(100))
    dataset = confirmed(admin, "a,b,c\n" + good + "short,5\nlong,6,p,q,r\n")
    assert "RAGGED_ROWS" in codes(dataset)
    last = rows(admin, dataset, sort="_row_id", direction="desc")["rows"]
    assert last[0][3] == "p, q, r" and last[1][3] is None
    broken = "a,b,c\n" + "x,1,2\n" * 20 + "y,1\n" * 20
    failed = ready(admin, broken, "broken.csv")
    assert (failed["status"], failed["error_code"]) == ("FAILED", "CORRUPT_FILE")


def test_totals_row_does_not_double_the_sum(admin, data_dir):
    content = book(Sales=[["Report"], [], ["Day", "Region", "Revenue"], [date(2025, 1, 1), "N", 100.0], [date(2025, 1, 2), "S", 50.5],
                          [date(2025, 1, 3), "E", 49.5], ["Total", None, 200.0]])
    dataset = ready(admin, content, "s.xlsx")
    assert dataset["status"] == "NEEDS_REVIEW"
    preview = admin.get(f"/datasets/{dataset['id']}/import-preview").json()
    assert [(e["row"], e["reason"]) for e in preview["tables"][0]["excluded_rows"]] == [(1, "TITLE_ROW"), (7, "TOTALS_ROW")]
    admin.post(f"/datasets/{dataset['id']}/confirm-import")
    admin.drain()
    with duckdb.connect(str(data_dir / "datasets" / str(dataset["id"]) / "data.duckdb"), read_only=True) as con:
        assert float(con.execute("SELECT sum(revenue) FROM sales").fetchone()[0]) == 200.0
        assert con.execute("SELECT min(_row_id), max(_row_id) FROM sales").fetchone() == (4, 6)


def test_workbook_sheets(admin):
    workbook = openpyxl.load_workbook(io.BytesIO(book(One=[["a", "b"], ["x", 1]], Hidden=[["h"], [1]], Empty=[], Two=[["c", "d"], ["y", 2]])))
    workbook["Hidden"].sheet_state = "hidden"
    workbook["Two"]["B3"] = "=SUM(B2:B2)"
    workbook["Two"]["A3"] = "z"
    out = io.BytesIO()
    workbook.save(out)
    dataset = confirmed(admin, out.getvalue(), "b.xlsx")
    assert [t["table_name"] for t in dataset["tables"]] == ["one", "two"]
    assert "UNCALCULATED_FORMULAS" in codes(dataset)


def test_merged_group_header(admin):
    workbook = openpyxl.load_workbook(io.BytesIO(book(B=[[None, "Plan", None, "Actual", None], ["Dept", "H1", "H2", "H1", "H2"], ["A", 1, 2, 3, 4]])))
    workbook["B"].merge_cells("B1:C1")
    workbook["B"].merge_cells("D1:E1")
    out = io.BytesIO()
    workbook.save(out)
    dataset = confirmed(admin, out.getvalue(), "b.xlsx")
    assert "MULTI_ROW_HEADER" in codes(dataset)
    assert [c["name"] for c in rows(admin, dataset)["columns"]][1:] == ["dept", "plan_h1", "plan_h2", "actual_h1", "actual_h2"]


def test_ambiguous_dates_can_be_switched(admin):
    dataset = ready(admin, "day,n\n01/02/2025,1\n03/04/2025,2\n")
    assert "AMBIGUOUS_DATE_ORDER" in codes(dataset)
    url = f"/datasets/{dataset['id']}"
    assert admin.put(f"{url}/import-options", json={"date_order": "MDY"}).status_code == 202
    assert code(admin.get(f"{url}/import-preview")) == "DATASET_NOT_READY"
    admin.drain()
    assert admin.get(f"{url}/import-preview").json()["warnings"] == []
    admin.post(f"{url}/confirm-import")
    admin.drain()
    assert rows(admin, admin.get(url).json())["rows"][0][1] == "2025-01-02"


def test_overrides_exclusion_and_reimport_keep_edits(admin):
    dataset = ready(admin, "code,n,note\n1,10,a\n2,20,b\n")
    url = f"/datasets/{dataset['id']}"
    column = admin.get(f"{url}/schema").json()["tables"][0]["columns"][1]
    assert admin.patch(f"{url}/columns/{column['id']}", json={"description": "Units sold"}).status_code == 200
    options = {"tables": {"data": {"columns": {"1": {"data_type": "TEXT"}, "3": {"excluded": True}}}}}
    admin.put(f"{url}/import-options", json=options)
    admin.drain()
    assert admin.get(url).json()["status"] == "NEEDS_REVIEW"
    admin.post(f"{url}/confirm-import")
    admin.drain()
    table = admin.get(f"{url}/schema").json()["tables"][0]
    assert [(c["column_name"], c["data_type"], c["description"]) for c in table["columns"]] == [("code", "TEXT", None), ("n", "INTEGER", "Units sold")]
    assert table["excluded_columns"] == ["note"]


def test_discard_reimport_restores_the_working_dataset(admin):
    dataset = ready(admin, CSV)
    url = f"/datasets/{dataset['id']}"
    admin.put(f"{url}/import-options", json={"tables": {"data": {"header_row": 0}}})
    admin.drain()
    assert admin.post(f"{url}/discard-import").json()["status"] == "READY"
    assert rows(admin, admin.get(url).json())["total"] == 3


def test_bad_options(admin):
    dataset = ready(admin, CSV)
    url = f"/datasets/{dataset['id']}"
    assert code(admin.put(f"{url}/import-options", json={"delimiter": "x"})) == "VALIDATION_ERROR"
    admin.put(f"{url}/import-options", json={"tables": {"nope": {}}})
    admin.drain()
    assert admin.get(url).json()["error_code"] == "VALIDATION_ERROR"
    assert code(admin.post(f"{url}/confirm-import")) == "INVALID_STATE_TRANSITION"


def test_limits(admin, monkeypatch):
    monkeypatch.setattr(get_config(), "max_rows_per_table", 2)
    assert ready(admin, CSV)["error_code"] == "TOO_MANY_ROWS"
    monkeypatch.setattr(get_config(), "max_rows_per_table", 100)
    monkeypatch.setattr(get_config(), "max_columns_per_table", 2)
    assert ready(admin, CSV + "\n")["error_code"] == "TOO_MANY_COLUMNS"
    monkeypatch.setattr(get_config(), "max_sheets", 1)
    assert ready(admin, book(A=[["a"], [1]], B=[["b"], [2]]), "m.xlsx")["error_code"] == "TOO_MANY_SHEETS"


def test_encrypted_workbook_is_reported(admin):
    content = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64 + "EncryptedPackage".encode("utf-16-le")
    assert ready(admin, content, "locked.xlsx")["error_code"] == "FILE_ENCRYPTED"


@pytest.mark.parametrize(("content", "expected_rows"), [
    ("only\n", 0), ("n\n1\n2\n3\n", 3), ("select,order,group\na,1,2\nb,3,4\n", 2), ("a,b\n1,\n2,\n", 2), ("a,a,\n1,2,3\n4,5,6\n", 2),
])
def test_edge_files(admin, content, expected_rows):
    dataset = confirmed(admin, content)
    assert dataset["total_rows"] == expected_rows
    assert rows(admin, dataset)["total"] == expected_rows


def test_browser_sort_filter_and_injection(admin):
    dataset = ready(admin, CSV)
    page = rows(admin, dataset, sort="amount", direction="desc", page_size=1)
    assert (page["rows"][0][2], page["total"]) == ("East", 3)
    assert rows(admin, dataset, filter_column="region", filter_value="OUT")["total"] == 1
    assert rows(admin, dataset, filter_column="region", filter_value="' OR 1=1 --")["total"] == 0
    assert rows(admin, dataset, sort='amount"; DROP TABLE data; --')["error"]["code"] == "VALIDATION_ERROR"


def test_failed_load_keeps_previous_data(admin, monkeypatch):
    dataset = ready(admin, CSV)
    url = f"/datasets/{dataset['id']}"
    admin.put(f"{url}/import-options", json={})
    admin.drain()
    monkeypatch.setattr("app.importer.loader.profile", lambda *a: 1 / 0)
    admin.post(f"{url}/confirm-import")
    admin.drain()
    assert admin.get(url).json()["status"] == "FAILED"
    assert admin.post(f"{url}/discard-import").json()["status"] == "READY"
    assert rows(admin, admin.get(url).json())["total"] == 3


def test_interrupted_import_resumes(admin):
    from app.jobs import worker

    dataset = admin.upload("data.csv", CSV.encode()).json()
    assert worker.claim(worker.LANES["data"]).job_type == "PARSE_DATASET"  # the process dies here
    assert admin.drain() == 0
    worker.requeue_stale()
    admin.drain()
    assert admin.get(f"/datasets/{dataset['id']}").json()["status"] == "READY"


def test_events_stream_ends_when_settled(admin):
    dataset = ready(admin, CSV)
    text = admin.get(f"/datasets/{dataset['id']}/events").text
    assert text.startswith("event: status") and '"READY"' in text


@pytest.mark.parametrize(("name", "tables", "total"), [
    ("sales_2025.xlsx", ["sales"], 51742), ("hr.xlsx", ["employees", "departments"], 328),
    ("expenses.xlsx", ["expenses_2025", "vendors", "budgets"], 1547), ("orders.csv", ["orders"], 800),
])
def test_sample_files(admin, name, tables, total):
    """Milestone M2, including that the original file is never changed (AC-19)."""
    content = (ROOT / "sample-data" / name).read_bytes()
    dataset = confirmed(admin, content, name)
    assert [t["table_name"] for t in dataset["tables"]] == tables
    assert dataset["total_rows"] == total
    stored = next(get_config().dataset_dir(dataset["id"]).glob("original.*"))
    assert hashlib.sha256(stored.read_bytes()).digest() == hashlib.sha256(content).digest()


safe_text = st.text(st.characters(whitelist_categories=("Lu", "Ll")), min_size=3, max_size=12)


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.tuples(safe_text, st.integers(-10**9, 10**9), st.decimals(-10**6, 10**6, places=2), st.dates(date(1950, 1, 1), date(2100, 1, 1))),
                min_size=2, max_size=20))
def test_round_trip_property(tmp_path, data):
    import csv as csv_module

    path = tmp_path / "t.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv_module.writer(handle)
        writer.writerow(["label_col", "whole_col", "amount_col", "day_col"])
        writer.writerows((f"w {a}", b, c, d.isoformat()) for a, b, c, d in data)
    parsed = pipeline.parse(path, "CSV", "t")
    loader.build(tmp_path / "t.duckdb", parsed.tables)
    with duckdb.connect(str(tmp_path / "t.duckdb"), read_only=True) as con:
        got = con.execute(f"SELECT * EXCLUDE (_row_id) FROM {parsed.tables[0].table_name} ORDER BY _row_id").fetchall()
    assert [(a, int(b), float(c), d) for a, b, c, d in got] == [(f"w {a}", b, float(c), d) for a, b, c, d in data]


# --- Phase 2 QA findings ------------------------------------------------------------------------------


def test_stray_quote_loses_no_rows(admin):
    lines = [f'{i},"{i} in",{i}' for i in range(1, 1001)]
    lines[199] = '200,"5 in,200'
    dataset = ready(admin, "n,size,price\n" + "\n".join(lines) + "\n")
    assert (dataset["status"], codes(dataset)) == ("NEEDS_REVIEW", {"STRAY_QUOTES"})
    assert admin.post(f"/datasets/{dataset['id']}/confirm-import").status_code == 202
    admin.drain()
    dataset = admin.get(f"/datasets/{dataset['id']}").json()
    page = rows(admin, dataset, page=2, page_size=199)["rows"]
    assert dataset["total_rows"] == 1000 and page[0][1:] == [200, "5 in", 200] and page[1][1:] == [201, "201 in", 201]


def test_stray_quote_without_a_partner(admin):
    body = "".join(f"{i},a{i},{i}\n" for i in range(5000))
    dataset = confirmed(admin, 'n,size,price\n1,"x,2\n' + body)
    assert dataset["total_rows"] == 5001


def test_lines_joined_by_a_stray_quote_are_reported(admin):
    dataset = ready(admin, 'n,size,price\n1,a,1\n2,"5 in,2\n3,6 in",3\n4,b,4\n')
    assert codes(dataset) == {"JOINED_LINES"}


def test_decimal_commas_with_three_digits(admin):
    dataset = confirmed(admin, "item;weight\n" + "".join(f"i{n};0,{n}\n" for n in range(125, 145)))
    assert float(rows(admin, dataset)["rows"][0][2]) == 0.125
    assert "DECIMAL_STYLE_GUESSED" in codes(ready(admin, "item;amount\na;1.037\nb;2.074\n"))


@pytest.mark.parametrize(("number_format", "unit"), [
    ("[$€-2] #,##0.00", "EUR"), ("[$£-809]#,##0.00", "GBP"), ("[$₱-3409]#,##0.00", "PHP"), ("[$CAD] #,##0.00", "CAD"),
    ("[$$-409]#,##0.00", "USD"), ("[$$-C09]#,##0.00", "AUD"), ('"$"#,##0.00', "USD"), ("#,##0.00 €", "EUR"), ("0.0%", "%"),
    ("[$-409]#,##0.00", None), ("#,##0.00", None),
])
def test_excel_currency_formats(number_format, unit):
    assert pipeline.excel_unit(number_format) == unit


def test_huge_numbers_import_as_decimals(admin):
    dataset = confirmed(admin, "part,qty\nA,1E+20\nB,5\n")
    assert dataset["total_rows"] == 2


def test_far_future_dates_are_dates(admin):
    dataset = confirmed(admin, "item,valid_to\na,2025-01-31\nb,9999-12-31\n")
    assert rows(admin, dataset)["rows"][1][2] == "9999-12-31"


def test_mixed_percentages_are_reported(admin):
    dataset = ready(admin, "k,rate\n" + "".join(f"a{i},{i}%\n" for i in range(1, 11)) + "".join(f"b{i},{i}\n" for i in range(11, 21)))
    assert "MIXED_PERCENT" in codes(dataset)


def test_overflow_does_not_create_a_number(admin):
    body = "".join(f"r{i},{i},5\n" for i in range(100))
    dataset = confirmed(admin, "region,revenue,qty\n" + body + "X,1,500,250\n")
    assert rows(admin, dataset, direction="desc")["rows"][0][3] is None


def test_discard_restores_warnings_and_preview(admin):
    dataset = confirmed(admin, "day,region,qty\n01/02/2025,N,1\n03/04/2025,S,2\n")
    before = admin.get(f"/datasets/{dataset['id']}/import-preview").json()
    options = {"tables": {"data": {"header_row": 0}}}
    assert admin.put(f"/datasets/{dataset['id']}/import-options", json=options).status_code == 202
    admin.drain()
    assert admin.post(f"/datasets/{dataset['id']}/discard-import").json()["warnings"] == dataset["warnings"]
    after = admin.get(f"/datasets/{dataset['id']}/import-preview").json()
    assert after["tables"] == before["tables"] and not after["options"].get("tables")


def test_header_row_beyond_the_file(admin):
    dataset = confirmed(admin, CSV)
    admin.put(f"/datasets/{dataset['id']}/import-options", json={"tables": {"data": {"header_row": 999}}})
    admin.drain()
    failed = admin.get(f"/datasets/{dataset['id']}").json()
    assert failed["status"] == "FAILED" and "only 4 rows" in failed["error_message"]


def test_browser_refuses_odd_parameters(admin):
    dataset = confirmed(admin, CSV)
    url = f"/datasets/{dataset['id']}/tables/{dataset['tables'][0]['id']}/rows"
    for params in ({"sort": ""}, {"page": 10**19}, {"page": 0}):
        assert admin.get(url, params=params).status_code == 400


def test_confirming_does_not_read_the_file_twice(admin, monkeypatch):
    calls = []
    original = pipeline.parse
    monkeypatch.setattr(pipeline, "parse", lambda *a, **k: calls.append(1) or original(*a, **k))
    confirmed(admin, CSV)
    assert len(calls) == 1
