"""Scans through the API: storage, review, questions, access. The model is scripted."""

import json

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.config import ROOT
from app.db import write_session
from app.models import AnomalyRun, Question
from app.services import question_runner
from tests.backend.conftest import code
from tests.fakes.fake_llm import current as llm

TRUTH = json.loads((ROOT / "evaluation/datasets/ground_truth.json").read_text(encoding="utf-8"))["datasets"]


def csv(spike=True, days=120):
    rng = np.random.default_rng(1)
    lines = ["day,region,revenue"]
    for i, day in enumerate(pd.date_range("2025-01-01", periods=days)):
        for region in ("North", "South"):
            for _ in range(5):
                value = rng.uniform(90, 110) * (3 if spike and i == 60 else 1)
                lines.append(f"{day.date()},{region},{value:.2f}")
    return "\n".join(lines) + "\n"


def imported(api, content=None, name="sales.csv"):
    dataset = api.upload(name, (content or csv()).encode()).json()
    api.drain()
    dataset = api.get(f"/datasets/{dataset['id']}").json()
    if dataset["status"] == "NEEDS_REVIEW":
        api.post(f"/datasets/{dataset['id']}/confirm-import")
        api.drain()
    return api.get(f"/datasets/{dataset['id']}").json()


def found(api, dataset, **params):
    return api.get(f"/datasets/{dataset['id']}/anomalies", params=params).json()


def ask(api, dataset, text, clarifies=None):
    session = api.post(f"/datasets/{dataset['id']}/sessions", json={}).json()["id"]
    body = {"text": text} | ({"clarification_of": clarifies} if clarifies else {})
    reply = api.post(f"/sessions/{session}/questions", json=body)
    question_id = int(reply.text.split('"question_id": ')[1].split("}")[0].split(",")[0])
    return api.get(f"/questions/{question_id}").json()


@pytest.fixture(autouse=True)
def clean_model():
    llm.reset()
    yield
    llm.reset()


def scan_reply(**values):
    return {"kind": "scan", "detectors": [], "table": None, "measure": None, "aggregation": None, "time_column": None,
            "granularity": None, "group_by": None, "not_applied": ""} | values


def test_scan_runs_after_import_and_finds_the_spike(admin):
    dataset = imported(admin)
    runs = admin.get(f"/datasets/{dataset['id']}/anomaly-runs").json()["items"]
    assert [(r["trigger"], r["status"]) for r in runs] == [("AUTO_SCAN", "SUCCEEDED")]
    items = found(admin, dataset, detector="TIME_SERIES")["items"]
    assert [(i["period_start"], i["severity"], i["column"]) for i in items] == [("2025-03-02", "HIGH", "revenue")]
    assert dataset["anomaly_count"] >= 1


def test_clean_data_stays_quiet(admin):
    listing = found(admin, imported(admin, csv(spike=False)))
    assert listing["total"] <= 2 and listing["by_severity"]["HIGH"] == 0, listing["items"]


def test_auto_scan_can_be_switched_off(admin):
    admin.put("/settings", json={"auto_scan_on_import": False})
    dataset = imported(admin)
    assert admin.get(f"/datasets/{dataset['id']}/anomaly-runs").json()["items"] == []


def test_detail_has_chart_band_and_rows(admin):
    dataset = imported(admin)
    item = found(admin, dataset, detector="TIME_SERIES")["items"][0]
    body = admin.get(f"/anomalies/{item['id']}").json()
    chart = body["chart"]
    assert chart["type"] == "line" and chart["annotations"] == [{"kind": "point", "x": "2025-03-02", "label": "Anomaly"}]
    assert len(chart["band"]) == len(chart["data"]["rows"]) == 120
    band = next(b for b in chart["band"] if b["x"] == "2025-03-02")
    assert band["high"] == pytest.approx(item["expected_high"], rel=1e-4) and band["high"] < item["observed"]
    assert body["row_total"] == 10 and all(r[1] == "2025-03-02" for r in body["rows"])


def test_dismissed_findings_stay_dismissed(admin):
    dataset = imported(admin)
    item = found(admin, dataset, detector="TIME_SERIES")["items"][0]
    reply = admin.post(f"/anomalies/{item['id']}/dismiss", json={"note": "Trade fair"})
    assert (reply.json()["status"], reply.json()["note"]) == ("DISMISSED", "Trade fair")
    assert admin.post(f"/datasets/{dataset['id']}/anomaly-runs", json={}).status_code == 202
    admin.drain()
    again = admin.get(f"/anomalies/{item['id']}").json()
    assert (again["status"], again["note"]) == ("DISMISSED", "Trade fair")
    assert found(admin, dataset, status="NEW", detector="TIME_SERIES")["total"] == 0
    # ... also after the file is imported again
    admin.put(f"/datasets/{dataset['id']}/import-options", json={"date_order": "DMY"})
    admin.drain()
    admin.post(f"/datasets/{dataset['id']}/confirm-import")
    admin.drain()
    assert found(admin, dataset, detector="TIME_SERIES")["items"][0]["status"] == "DISMISSED"
    assert admin.post(f"/anomalies/{item['id']}/reopen").json()["status"] == "NEW"


def test_repeated_scans_do_not_repeat_findings(admin):
    dataset = imported(admin)
    before = found(admin, dataset)["total"]
    for _ in range(2):
        admin.post(f"/datasets/{dataset['id']}/anomaly-runs", json={})
        admin.drain()
    assert found(admin, dataset)["total"] == before


def test_stricter_threshold_removes_unreviewed_findings(admin):
    dataset = imported(admin)
    admin.put("/settings", json={"timeseries_threshold": 20, "outlier_mad_threshold": 20, "iqr_multiplier": 20})
    admin.put("/settings", json={"min_points_for_detection": 10_000})
    admin.post(f"/datasets/{dataset['id']}/anomaly-runs", json={})
    admin.drain()
    # Exact duplicates do not depend on a threshold, and the planted day is far beyond even this one.
    left = found(admin, dataset)["items"]
    assert {i["detector"] for i in left} <= {"DUPLICATE_ROW", "TIME_SERIES"}
    assert all(abs(i["score"]) > 20 for i in left if i["detector"] == "TIME_SERIES")


@pytest.mark.parametrize(("body", "message"), [
    ({"detectors": ["MAGIC"]}, "no detector"), ({"table": "nope"}, "no table"), ({"measure": "nope"}, "No table has a column"),
    ({"table": "sales", "measure": "region"}, "not a number column"), ({"table": "sales", "time_column": "revenue"}, "not a date column"),
    ({"table": "sales", "group_by": "nope"}, "no column"),
])
def test_wrong_parameters_are_explained(admin, body, message):
    dataset = imported(admin)
    reply = admin.post(f"/datasets/{dataset['id']}/anomaly-runs", json=body)
    assert (reply.status_code, code(reply)) == (422, "INVALID_ANOMALY_PARAMS") and message in reply.json()["error"]["message"]


def test_explicit_scan_looks_only_where_asked(admin):
    admin.put("/settings", json={"auto_scan_on_import": False})
    dataset = imported(admin)
    body = {"detectors": ["TIME_SERIES"], "table": "sales", "measure": "revenue", "aggregation": "AVG", "time_column": "day",
            "granularity": "WEEK", "group_by": "region"}
    run_id = admin.post(f"/datasets/{dataset['id']}/anomaly-runs", json=body).json()["anomaly_run_id"]
    assert code(admin.post(f"/datasets/{dataset['id']}/anomaly-runs", json=body)) == "CONFLICT"
    admin.drain()
    assert admin.get(f"/anomaly-runs/{run_id}").json()["status"] == "SUCCEEDED"
    items = found(admin, dataset, run=run_id)["items"]
    assert {i["group"]["region"] for i in items} == {"North", "South"} and {i["detector"] for i in items} == {"TIME_SERIES"}
    assert admin.get(f"/anomalies/{items[0]['id']}").json()["chart"]["band"]


def test_question_is_answered_by_a_scan(admin):
    dataset = imported(admin)
    llm.queue(scan_reply(detectors=["TIME_SERIES"], table="sales", measure="revenue", aggregation="SUM", time_column="day",
                         granularity="DAY", not_applied="only North"))
    q = ask(admin, dataset, "Are there any anomalies in daily revenue?")
    assert (q["status"], q["intent"], q["row_count"], q["sql"]) == ("ANSWERED", "ANOMALY", 1, None)
    assert "Total revenue on 2025-03-02 was" in q["answer_text"] and q["chart"]["annotations"][0]["x"] == "2025-03-02"
    assert any("only North" in a for a in q["assumptions"])
    assert found(admin, dataset, run=q["anomaly_run_id"])["total"] == 1
    assert "Question: Are there any anomalies" in llm.calls[0][1]["content"]


def test_question_without_findings_says_so(admin):
    dataset = imported(admin, csv(spike=False))
    llm.queue(scan_reply(detectors=["TIME_SERIES"], measure="revenue"))
    q = ask(admin, dataset, "Any unusual days?")
    assert q["status"] == "ANSWERED" and q["answer_text"].startswith("No anomalies were found") and q["row_count"] == 0


def test_request_without_measure_asks_which_one(admin):
    content = "day,units,revenue\n" + "".join(f"2025-01-{i % 28 + 1:02},{i % 7},{i % 11}.5\n" for i in range(200))
    dataset = imported(admin, content)
    llm.queue(scan_reply(detectors=["TIME_SERIES"]))
    q = ask(admin, dataset, "Any unusual days?")
    assert (q["status"], q["options"]) == ("NEEDS_CLARIFICATION", ["units", "revenue"])


def test_impossible_parameters_are_returned_once_then_clarified(admin):
    dataset = imported(admin)
    llm.queue(scan_reply(measure="profit"), scan_reply(measure="margin"))
    q = ask(admin, dataset, "Outliers in profit?")
    assert q["status"] == "NEEDS_CLARIFICATION" and q["options"] == ["revenue"]
    assert "profit" in llm.calls[1][-1]["content"]


def test_plain_question_with_an_anomaly_word_becomes_a_query(admin):
    dataset = imported(admin)
    llm.queue(scan_reply(kind="question"), {"kind": "sql", "sql": "SELECT SUM(revenue) AS total FROM sales", "assumptions": []})
    q = ask(admin, dataset, "How much did revenue drop in March?")
    assert (q["intent"], q["row_count"]) == ("QUERY", 1)


def test_other_users(admin, other):
    dataset = imported(admin)
    item = found(admin, dataset)["items"][0]
    run_id = admin.get(f"/datasets/{dataset['id']}/anomaly-runs").json()["items"][0]["anomaly_run_id"]
    for url in (f"/datasets/{dataset['id']}/anomalies", f"/datasets/{dataset['id']}/anomaly-runs", f"/anomalies/{item['id']}",
                f"/anomaly-runs/{run_id}"):
        assert other.get(url).status_code == 404, url
    assert other.post(f"/datasets/{dataset['id']}/anomaly-runs", json={}).status_code == 404
    assert other.post(f"/anomalies/{item['id']}/dismiss", json={}).status_code == 404
    admin.patch(f"/datasets/{dataset['id']}", json={"visibility": "ALL"})
    assert other.get(f"/anomalies/{item['id']}").json()["is_owner"] is False
    assert other.post(f"/anomalies/{item['id']}/dismiss", json={}).status_code == 403
    assert other.post(f"/datasets/{dataset['id']}/anomaly-runs", json={}).status_code == 202


@pytest.mark.parametrize("name", ["sales", "hr", "expenses"])
def test_injected_anomalies_are_found_and_clean_files_stay_quiet(admin, name):
    """Acceptance criterion 13 on the synthetic files."""
    folder = ROOT / "evaluation" / "datasets"
    dataset = _workbook(admin, folder / f"{name}_anomalies.xlsx")
    items = [i for page in (1, 2) for i in found(admin, dataset, page=page, page_size=100)["items"]]
    for truth in TRUTH[f"{name}_anomalies"]:
        assert any(_same(i, truth) for i in items), truth
    assert found(admin, _workbook(admin, folder / f"{name}.xlsx"))["total"] <= 5


def _workbook(api, path):
    dataset = api.upload(path.name, path.read_bytes()).json()
    api.drain()
    api.post(f"/datasets/{dataset['id']}/confirm-import")
    api.drain()
    return api.get(f"/datasets/{dataset['id']}").json()


def _same(item, truth):
    if (item["table"], item["detector"]) != (truth["table"], truth["detector"]):
        return False
    if "start" in truth:
        return item["period_start"] <= truth["end"] and item["period_end"] >= truth["start"]
    if "value" in truth:
        return f"“{truth['value']}”" in item["explanation"]
    return bool(set(truth["row_ids"]) & set(item["row_ids"]))


# --- found by QA in Phase 5


def test_group_outliers_alone_include_the_extreme_ones(admin):
    dataset = imported(admin, csv(spike=False).rstrip("\n") + "\n2025-04-01,North,99999\n")
    llm.replies.append(scan_reply(detectors=["GROUP_OUTLIER"], table="sales", measure="revenue", group_by="region"))
    answer = ask(admin, dataset, "Find outliers in revenue by region")
    assert "99,999" in answer["answer_text"]


def test_no_all_clear_when_nothing_could_be_checked(admin):
    rows = "".join(f"2025-01-{i + 1:02d},{9000 if i == 7 else 100 + i}\n" for i in range(10))
    dataset = imported(admin, "day,revenue\n" + rows)
    llm.replies.append(scan_reply(detectors=["NUMERIC_OUTLIER"], table="sales", measure="revenue"))
    answer = ask(admin, dataset, "Any outliers in revenue?")
    assert "could not be checked" in answer["answer_text"] and "No anomalies" not in answer["answer_text"]


def test_dismissed_findings_are_only_counted_in_answers(admin):
    dataset = imported(admin)
    reply = scan_reply(detectors=["TIME_SERIES"], table="sales", measure="revenue")
    llm.replies += [reply, reply]
    assert "1 anomaly was found" in ask(admin, dataset, "Unusual days in revenue?")["answer_text"]
    for item in found(admin, dataset, detector="TIME_SERIES")["items"]:
        admin.post(f"/anomalies/{item['id']}/dismiss", json={})
    again = ask(admin, dataset, "Unusual days in revenue?")
    assert "dismissed" in again["answer_text"] and "anomaly was found" not in again["answer_text"] and again["row_count"] == 0


def test_the_number_of_rows_needs_no_measure(admin):
    dataset = imported(admin)
    llm.replies.append(scan_reply(detectors=["TIME_SERIES"], table="sales", aggregation="COUNT", granularity="DAY"))
    assert ask(admin, dataset, "Unusual number of orders per day?")["status"] == "ANSWERED"


def test_an_impossible_date_is_left_out_and_mentioned(admin):
    dataset = imported(admin, csv() + "2052-01-01,North,100\n")
    llm.replies.append(scan_reply(detectors=["TIME_SERIES"], table="sales", measure="revenue"))
    answer = ask(admin, dataset, "Unusual days in revenue?")
    assert "2025-03-02" in answer["answer_text"] and any("impossible" in a for a in answer["assumptions"])


def days(values, first="2025-01-01"):
    return [(str(d.date()), v) for d, v in zip(pd.date_range(first, periods=len(values)), values, strict=True)]


CASES = {
    "group with one value": ([*[("2025-01-01", "North", 100 + i % 9) for i in range(60)], *[("2025-01-01", "South", v) for v in [50] * 199 + [5000]]],
                             {"detectors": ["GROUP_OUTLIER"], "group_by": "region"}, "region South"),
    "small group": ([*[("2025-01-01", "North", 100 + i % 9) for i in range(60)], *[("2025-01-01", "South", v) for v in [50, 51, 52, 53, 5000]]],
                    {"detectors": ["GROUP_OUTLIER"], "group_by": "region"}, "region South"),
    "short series": ([*[(d, "North", v) for d, v in days([100 + i % 5 for i in range(90)])],
                      *[(d, "South", v) for d, v in days([100, 101, 102, 103, 9000, 100, 101, 102, 103, 104])]],
                     {"detectors": ["TIME_SERIES"], "group_by": "region", "granularity": "DAY"}, "region South"),
    "mostly one value": ([("2025-01-01", "North", v) for v in [1] * 160 + [2, 3] * 20 + [500]], {"detectors": ["NUMERIC_OUTLIER"]}, "the same"),
}


@pytest.mark.parametrize("name", CASES)
def test_what_was_not_checked_is_said(admin, name):
    rows, params, reason = CASES[name]
    dataset = imported(admin, "day,region,amount\n" + "".join(f"{d},{r},{v}\n" for d, r, v in rows))
    llm.replies.append(scan_reply(table="sales", measure="amount", **params))
    answer = ask(admin, dataset, "Any outliers in amount?")
    assert "could be checked" in answer["answer_text"] or "could not be checked" in answer["answer_text"], answer["answer_text"]
    assert any(a.startswith("Not checked") and reason in a for a in answer["assumptions"]), answer["assumptions"]


def test_the_automatic_scan_notes_columns_it_could_not_judge(admin):
    rows = "".join(f"{(1, 1, 1, 1, 2 + i % 3)[i % 5] if i != 7 else 500},{100 + i % 37}\n" for i in range(1000))
    dataset = imported(admin, "quantity,price\n" + rows)
    notes = admin.get(f"/datasets/{dataset['id']}/anomaly-runs").json()["items"][0]["summary"]["notes"]
    assert any("values of quantity are the same" in n["text"] for n in notes), notes


@pytest.mark.parametrize("what", ["cancel", "delete"])
def test_a_question_stopped_during_its_scan_leaves_no_findings(admin, monkeypatch, what):
    dataset = imported(admin)
    before = found(admin, dataset)["total"]
    real = question_runner.scan_tables

    def stopped(*args, **kwargs):
        outcome = real(*args, **kwargs)
        with write_session() as db:
            question = db.scalars(select(Question)).one()
            if what == "delete":
                db.delete(question)
            else:
                question.status = "CANCELLED"
        return outcome

    monkeypatch.setattr(question_runner, "scan_tables", stopped)
    llm.replies.append(scan_reply(detectors=["TIME_SERIES"], table="sales", measure="revenue", granularity="WEEK"))
    session = admin.post(f"/datasets/{dataset['id']}/sessions", json={}).json()["id"]
    admin.post(f"/sessions/{session}/questions", json={"text": "Unusual weeks in revenue?"})
    with write_session() as db:
        run = db.scalars(select(AnomalyRun).where(AnomalyRun.trigger == "QUESTION")).one()
        assert run.status == "FAILED"
    assert found(admin, dataset)["total"] == before


def test_the_scan_of_another_users_question_is_private(admin, other):
    dataset = imported(admin)
    llm.replies.append(scan_reply(detectors=["TIME_SERIES"], table="sales", measure="revenue"))
    run = ask(admin, dataset, "Unusual days in revenue?")["anomaly_run_id"]
    assert admin.patch(f"/datasets/{dataset['id']}", json={"visibility": "ALL"}).status_code == 200
    assert found(admin, dataset, run=run)["total"] == 1
    assert other.get(f"/datasets/{dataset['id']}/anomalies").status_code == 200
    assert other.get(f"/datasets/{dataset['id']}/anomalies", params={"run": run}).status_code == 404


@pytest.mark.parametrize(("rows", "granularity", "reason"), [
    ([*days([100 + i % 7 for i in range(281)], "2024-01-01"), ("2024-10-08", 50000)], "WEEK", "covers only part"),
    ([r for i, r in enumerate(days([100 + i % 7 for i in range(200)], "2024-01-01")) if pd.Timestamp(r[0]).dayofweek < 5 and not 70 <= i < 100],
     "DAY", "which has no rows"),
    ([*days([100 + i % 7 for i in range(120)], "2024-01-01"), ("", 70000)], "DAY", "1 row without a date"),
])
def test_periods_that_were_left_out_are_said(admin, rows, granularity, reason):
    dataset = imported(admin, "day,amount\n" + "".join(f"{d},{v}\n" for d, v in rows))
    llm.replies.append(scan_reply(detectors=["TIME_SERIES"], table="sales", measure="amount", granularity=granularity))
    answer = ask(admin, dataset, "Anything unusual over time?")
    assert "in the parts that could be checked" in answer["answer_text"], answer["answer_text"]
    assert any(reason in a for a in answer["assumptions"]), answer["assumptions"]
