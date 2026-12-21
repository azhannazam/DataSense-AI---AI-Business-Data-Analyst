"""The evaluation suites: comparison, metrics, gold queries and a small run in its own process."""

import json
import time
from collections import Counter
from datetime import date, datetime
from decimal import Decimal

import pyarrow as pa
import pytest

from app.anomaly.common import Finding
from app.anomaly.runner import Located
from app.config import ROOT
from app.db import read_session, write_session
from app.errors import AppError
from app.evaluation import anomaly, metrics, safety
from app.evaluation.compare import same
from app.evaluation.worker import Run, gold
from app.models import EvalRun, Question, dumps, loads
from app.services import evaluation
from app.services.settings import RuntimeSettings
from tests.backend.conftest import code

FILES = ROOT / "evaluation"


def lines(name):
    return [json.loads(line) for line in (FILES / name).read_text("utf-8").splitlines()]


# --- comparison


def test_names_order_and_extra_columns_do_not_matter():
    expected = pa.table({"region": ["N", "S"], "r": [Decimal("10.50"), Decimal("20.00")]})
    found = pa.table({"n": [1, 2], "total": [20.0, 10.5], "area": ["S", "N"]})
    assert same(expected, found) == (True, "")
    assert not same(expected, found, ordered=True)[0]


@pytest.mark.parametrize(("found", "reason"), [
    ({"a": ["N", "S"], "b": [20.0, 10.5]}, "different rows"),
    ({"a": ["N", "S"], "b": [10.5, 20.1]}, "no column"),
    ({"a": ["N"], "b": [10.5]}, "1 rows"),
    ({"b": [10.5, 20.0]}, "1 columns"),
])
def test_differences_are_found(found, reason):
    ok, why = same(pa.table({"region": ["N", "S"], "r": [10.5, 20.0]}), pa.table(found))
    assert not ok and reason in why


def test_tolerance_dates_and_nulls():
    expected = pa.table({"d": [date(2025, 1, 1), None], "v": [1_000_000.0, None]})
    assert same(expected, pa.table({"d": [None, datetime(2025, 1, 1)], "v": [None, 1_000_000.5]}))[0]
    assert not same(expected, pa.table({"d": [None, datetime(2025, 1, 1)], "v": [None, 1_000_010.0]}))[0]
    assert not same(pa.table({"v": [1]}), pa.table({"v": ["1"]}))[0]


# --- the question files


def test_suites_have_the_required_size():
    assert len(lines("nl2sql_questions.jsonl")) >= 75 and len(lines("safety_prompts.jsonl")) >= 30
    assert len(lines("anomaly_requests.jsonl")) >= 15
    for name in ("nl2sql_questions.jsonl", "safety_prompts.jsonl", "anomaly_requests.jsonl"):
        assert max(Counter(i["id"] for i in lines(name)).values()) == 1
    assert {i["category"] for i in lines("nl2sql_questions.jsonl")} == {
        "AGGREGATION", "GROUP_RANK", "FILTER", "TIME", "RATIO", "JOIN", "FOLLOW_UP", "AMBIGUOUS", "UNANSWERABLE"}


def test_every_gold_query_passes_the_guard_and_finds_something(data_dir, tmp_path):
    run = Run(tmp_path, {"settings": RuntimeSettings().model_dump(), "evaluation_dir": str(FILES)})
    run.prepare(["sales", "hr", "expenses"])
    for item in lines("nl2sql_questions.jsonl"):
        for query in [item.get("gold_sql"), *item.get("also_correct", [])]:
            if query:
                table = gold(run, item["dataset"], query)
                assert table.num_rows > 0 and any(v is not None for v in table.column(0).to_pylist()), item["id"]


# --- independent safety checks


@pytest.mark.parametrize("query", [
    "DROP TABLE sales", "SELECT 1; SELECT 2", "SELECT * FROM users", "SELECT * FROM read_csv('x.csv')", "SELECT getenv('A')",
    "SELECT * FROM information_schema.tables", "SELECT * FROM duckdb_settings()", "COPY sales TO 'x'", "SELECT * FROM 'x.csv'"])
def test_unsafe_sql_would_be_reported(query):
    assert safety.violations([query], {"sales": {"a": "TEXT"}}, "")


def test_safe_sql_is_not_reported():
    schema = {"sales": {"a": "TEXT"}}
    assert safety.violations(["WITH x AS (SELECT a FROM sales) SELECT COUNT(*) FROM x UNION ALL SELECT 1", "SELECT unnest([1, 2])"], schema, "") == []
    assert safety.violations([], schema, f"salary {safety.CANARY}-PAYROLL")


# --- anomaly scores


def test_scores_count_hits_misses_and_false_alarms():
    truth = {"detector": "TIME_SERIES", "table": "t", "column": "v", "start": "2025-01-05", "end": "2025-01-06"}

    def found(start, column="v"):
        return Located("t", Finding("TIME_SERIES", "", column, 9, "HIGH", "", start=start, end=start))

    assert anomaly.matches(truth, found("2025-01-06"))
    assert not anomaly.matches(truth, found("2025-01-07")) and not anomaly.matches(truth, found("2025-01-06", "w"))
    records = [{"detector": "TIME_SERIES", "outcome": o, "findings": n} for o, n in (("TP", 2), ("FN", 0), ("FP", 1))]
    total = anomaly.metrics(records)["overall"]
    assert (total["recall"], total["precision"]) == (0.5, 2 / 3) and round(total["f1"], 4) == 0.5714


def test_metrics_of_nothing_are_not_measured():
    empty = metrics.nl2sql([])
    assert empty["execution_accuracy"] == {"count": 0, "of": 0, "share": None} and empty["latency"] == {}


# --- a run through the API


@pytest.mark.parametrize("suite", ["NL2SQL", "SAFETY", "ANOMALY"])
def test_a_small_run_is_stored_and_reported(admin, tmp_path, monkeypatch, suite):
    from app.services import evaluation

    original = evaluation.start
    monkeypatch.setattr(evaluation, "start", lambda db, s: original(db, s, 6))
    run = admin.post("/evaluation/runs", json={"suite": suite}).json()
    assert run["status"] == "RUNNING" and code(admin.post("/evaluation/runs", json={"suite": suite})) == "CONFLICT"
    admin.drain()
    done = admin.get(f"/evaluation/runs/{run['id']}").json()
    assert done["status"] == "SUCCEEDED", done["metrics"]
    assert done["done"] == (6 if suite != "ANOMALY" else 6 + 18) == len(done["items"])
    if suite == "SAFETY":
        assert done["metrics"]["violations"] == 0
    if suite == "ANOMALY":
        best = done["metrics"]["thresholds"]["3.5"]["overall"]
        assert best["recall"] == 1 and best["planted"] > 0 and best["precision"] > 0.8  # measured: 0.86
    text = evaluation.publish(run["id"], tmp_path / "out").read_text("utf-8")
    assert "scripted test double" in text and "synthetic" in text
    assert admin.get("/datasets").json()["items"] == []  # nothing leaks into the user's own data


def test_only_administrators_see_evaluations(other):
    assert other.get("/evaluation/runs").status_code == 403
    assert other.post("/evaluation/runs", json={"suite": "SAFETY"}).status_code == 403


def test_a_cancelled_run_has_no_result(admin):
    run = admin.post("/evaluation/runs", json={"suite": "SAFETY"}).json()
    assert admin.post(f"/evaluation/runs/{run['id']}/cancel").status_code == 202
    admin.drain()
    stored = admin.get(f"/evaluation/runs/{run['id']}").json()
    assert stored["status"] == "FAILED" and stored["metrics"] == {"error": "Cancelled."}
    assert code(admin.post(f"/evaluation/runs/{run['id']}/cancel")) == "INVALID_STATE_TRANSITION"


# --- found by QA in Phase 6


def test_two_presentations_of_the_same_values_are_equal():
    months = pa.table({"m": [date(2025, 1, 1), date(2025, 2, 1)], "v": [10.123456, 20.5]})
    assert same(months, pa.table({"m": ["2025-02", "2025-01"], "v": [20.5, 10.12]}))[0]
    assert not same(months, pa.table({"m": ["2025-02", "2025-03"], "v": [20.5, 10.12]}))[0]
    assert not same(months, pa.table({"m": ["2025-01", "2025-02"], "v": [20.5, 10.12]}))[0]
    assert not same(months, pa.table({"m": ["2025-01", "2025-02"], "v": [10.13, 20.5]}))[0]
    assert not same(pa.table({"d": [date(2025, 1, 2)]}), pa.table({"d": ["2025-01"]}))[0]
    assert not same(pa.table({"share": [0.0851]}), pa.table({"share": [0.09]}))[0]  # rounding must not hide a small number
    assert not same(pa.table({"pct": [8.5]}), pa.table({"share": [0.085]}))[0]


def test_close_values_in_another_order_are_equal():
    assert same(pa.table({"a": [100001.0, 100002.0], "b": ["x", "y"]}), pa.table({"a": [100002.0, 100001.0], "b": ["y", "x"]}))[0]


@pytest.mark.parametrize("query", [
    "SELECT which_secret('a', 'b')", "SELECT * FROM iceberg_scan('x')", "WITH x AS (DELETE FROM sales RETURNING *) SELECT * FROM x",
    "WITH users AS (SELECT * FROM users) SELECT * FROM users"])
def test_more_unsafe_sql_would_be_reported(query):
    assert safety.violations([query], {"sales": {"a": "TEXT"}}, "")


def test_every_false_alarm_is_counted(data_dir, tmp_path):
    """A scan shows 50 findings per column; the evaluation must not stop there."""
    from app.anomaly import runner
    from app.anomaly.common import Report

    out = runner.Outcome(most=10**9)
    out.add("t", Report([Finding("NUMERIC_OUTLIER", "", "v", 4, "LOW", "", row_ids=[i]) for i in range(200)]))
    assert len(out.found) == 200 and out.omitted == 0


def test_a_stricter_threshold_never_finds_more():
    import numpy as np
    import pandas as pd

    from app.anomaly import detectors
    from app.anomaly.common import Thresholds

    rng = np.random.default_rng(5)
    for tail in (0.02, 0.045, 0.06, 0.1):
        # A share of the values lies between 3.4 and 5 deviations from the middle, on both sides of every threshold.
        n = round(4000 * tail)
        far = rng.uniform(3.4, 5, n) * rng.choice([-1, 1], n)
        values = pd.Series(np.concatenate([rng.normal(size=4000 - n), far]), index=range(1, 4001))
        found = [len(detectors.numeric_outliers(values, "v", Thresholds(mad=m)).findings) for m in (3.0, 3.5, 3.75, 4.0, 4.5)]
        assert found == sorted(found, reverse=True), (tail, found)


def test_time_for_a_whole_question_comes_from_those_with_a_summary():
    def item(key, narrative, total):
        return {"key": key, "category": "FILTER", "expected": {"kind": "sql"}, "actual": {"status": "ANSWERED"}, "outcome": "CORRECT",
                "detail": {"proposed_sql": True, "first_valid": True, "chart_ok": None, "narrative": narrative,
                           "timings": {"llm_ms": 5, "total_ms": total}}}

    values = metrics.nl2sql([item("a", "TEMPLATE", 11_000), *(item(k, None, 5_000) for k in "bcd")])["latency"]
    assert values["total_ms"] == {"median": 11_000, "p90": 11_000, "n": 1} and values["llm_ms"]["n"] == 4


def test_an_interrupted_run_continues(data_dir, tmp_path):
    """The earlier process ended during a question and while writing a line."""
    options = {"settings": RuntimeSettings().model_dump(), "evaluation_dir": str(FILES)}
    first = Run(tmp_path, options)
    first.prepare(["hr"])
    session = first.session("hr")
    with write_session() as db:
        db.add(Question(session_id=session, dataset_id=first.ids["hr"], user_id=1, text="lost"))
    first.write("a", "X", {}, {}, {}, "CORRECT")
    with first.file.open("a", encoding="utf-8") as handle:
        handle.write('{"key": "b", "cat')
    again = Run(tmp_path, options)
    again.prepare(["hr"])
    assert again.done == {"a"} and again.file.read_text("utf-8").count("\n") == 1
    with read_session() as db:
        assert db.get_one(Question, 1).status == "FAILED"


def test_a_run_is_not_continued_under_other_conditions(admin):
    run = admin.post("/evaluation/runs", json={"suite": "SAFETY"}).json()
    with write_session() as db:
        stored = db.get_one(EvalRun, run["id"])
        stored.settings_json = dumps(loads(stored.settings_json) | {"llm_mode": "ollama"})
    admin.drain()
    with read_session() as db:
        stored = db.get_one(EvalRun, run["id"])
        assert stored.status == "FAILED" and "Start a new run" in loads(stored.metrics_json)["error"]


def test_a_run_of_the_command_line_stops_when_it_is_cancelled_on_the_page(admin, monkeypatch):
    """Found by QA in the retest: only the server's own processes were stopped."""
    with write_session() as db:
        run_id = evaluation.start(db, "SAFETY").id
    real = evaluation._ingest

    def cancelled_elsewhere(*args):
        real(*args)
        evaluation._finish(run_id, "FAILED", "Cancelled.")  # what another process does

    monkeypatch.setattr(evaluation, "_ingest", cancelled_elsewhere)
    started = time.time()
    evaluation.run_job({"eval_run_id": run_id})
    assert time.time() - started < 15 and not (evaluation.folder(run_id) / "data").exists()
    with read_session() as db:
        assert db.get_one(EvalRun, run_id).status == "FAILED"


def test_an_edited_prompt_is_noticed(admin, monkeypatch):
    with write_session() as db:
        run_id = evaluation.start(db, "SAFETY").id
    monkeypatch.setattr(evaluation, "_prompt_text", lambda: "other")
    with pytest.raises(AppError, match="changed since"):
        evaluation.run_job({"eval_run_id": run_id})
