"""The question pipeline end to end with a scripted model (specification 13.2)."""

import json
import threading
import time

import pytest

from app.db import read_session, write_session
from app.errors import AppError
from app.models import Question, SqlAttempt
from app.services import question_runner
from tests.backend.conftest import code
from tests.fakes.fake_llm import current as llm
from tests.fakes.fake_llm import sql

CSV = b"order_date,region,product,revenue,quantity\n" + b"".join(
    f"2025-{i % 9 + 1:02d}-15,{['North', 'South', 'East'][i % 3]},P{i % 4},{i * 10}.50,{i % 7 + 1}\n".encode() for i in range(1, 61))
GOOD = "SELECT region, SUM(revenue) AS total FROM sales GROUP BY region ORDER BY total DESC"


@pytest.fixture(autouse=True)
def _clean_model():
    llm.reset()
    yield
    llm.reset()


@pytest.fixture
def ready(admin):
    dataset = admin.upload("sales.csv", CSV).json()
    admin.drain()
    assert admin.get(f"/datasets/{dataset['id']}").json()["status"] == "READY"
    return dataset["id"]


@pytest.fixture
def session(admin, ready):
    return admin.post(f"/datasets/{ready}/sessions", json={}).json()["id"]


def ask(client, session, text, **body):
    """Returns (events, stored question)."""
    reply = client.post(f"/sessions/{session}/questions", json={"text": text, **body})
    assert reply.status_code == 200, reply.text
    assert reply.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in reply.text.strip().split("\n\n"):
        if block.startswith("event:"):
            name, data = block.split("\n", 1)
            events.append((name[7:], json.loads(data[6:])))
    stored = client.get(f"/questions/{events[0][1]['question_id']}").json()
    return events, stored


def test_valid_sql_first_time(admin, session):
    llm.queue(sql(GOOD, assumptions=["All dates are included"]))
    events, q = ask(admin, session, "Revenue by region")
    assert [e for e, _ in events] == ["question.created", "stage", "sql.proposed", "stage", "result.ready", "stage",
                                       "answer.completed"]
    ready = dict(events)["result.ready"]
    assert ready["columns"] == [{"name": "region", "type": "TEXT"}, {"name": "total", "type": "DECIMAL"}]
    expected = {r: 0.0 for r in ("North", "South", "East")}
    for i in range(1, 61):
        expected[["North", "South", "East"][i % 3]] += i * 10 + 0.5
    assert {r: float(v) for r, v in ready["rows"]} == expected
    assert q["status"] == "ANSWERED" and q["row_count"] == 3 and q["sql"] == GOOD and not q["truncated"]
    assert q["assumptions"] == ["All dates are included"] and q["rows"] == ready["rows"]
    assert q["prompt_version"] == "nl2sql_v8" and q["attempts"][0]["guard_status"] == "PASSED"
    with read_session() as db:
        attempt = db.get(SqlAttempt, 1)
        assert attempt.sql_executed.startswith("SELECT * FROM (") and attempt.sql_executed.endswith("LIMIT 10001")
        assert attempt.raw_llm_response and attempt.exec_status == "SUCCEEDED"


def test_unknown_column_is_repaired_with_the_closest_name(admin, session):
    llm.queue(sql("SELECT regoin FROM sales"), sql(GOOD))
    _, q = ask(admin, session, "Revenue by region")
    assert q["status"] == "ANSWERED"
    assert [a["guard_status"] for a in q["attempts"]] == ["REJECTED", "PASSED"]
    assert [a["origin"] for a in q["attempts"]] == ["LLM", "LLM_REPAIR"]
    feedback = llm.calls[1][-1]["content"]
    assert "UNKNOWN_COLUMN" in feedback and "region" in feedback


def test_invalid_json_is_retried(admin, session):
    llm.queue("Sure! Here is your SQL", {"kind": "sql"}, sql(GOOD))
    _, q = ask(admin, session, "Revenue by region")
    assert q["status"] == "ANSWERED" and len(q["attempts"]) == 3
    assert q["attempts"][0]["guard_status"] == "NOT_APPLICABLE"


def test_execution_errors_are_fed_back(admin, session):
    llm.queue(sql("SELECT CAST(region AS INTEGER) AS n FROM sales"), sql(GOOD))
    _, q = ask(admin, session, "Revenue by region")
    assert q["status"] == "ANSWERED" and q["attempts"][0]["exec_status"] == "ERROR"
    assert "failed with this error" in llm.calls[1][-1]["content"]


def test_three_failures_end_the_chain(admin, session):
    llm.queue(*[sql("DROP TABLE sales")] * 4)
    events, q = ask(admin, session, "Revenue by region")
    assert events[-1][0] == "error" and events[-1][1]["code"] == "SQL_GENERATION_FAILED"
    assert q["status"] == "FAILED" and len(q["attempts"]) == 3 and len(llm.calls) == 3
    assert all(a["guard_status"] == "REJECTED" and a["exec_status"] == "NOT_RUN" for a in q["attempts"])
    llm.reset()
    llm.queue(sql("SELECT COUNT(*) AS n FROM sales"))
    assert ask(admin, session, "How many orders?")[1]["rows"] == [[60]]


def test_clarification_is_returned_and_resolved(admin, session):
    llm.queue({"kind": "clarification", "clarification_question": "Which one?", "options": ["revenue", "quantity"]},
              sql("SELECT SUM(revenue) AS total FROM sales"))
    _, first = ask(admin, session, "How were sales?")
    assert first["status"] == "NEEDS_CLARIFICATION" and first["options"] == ["revenue", "quantity"]
    _, second = ask(admin, session, "revenue", clarification_of=first["question_id"])
    assert second["status"] == "ANSWERED" and second["parent_question_id"] == first["question_id"]
    assert second["text"] == "How were sales? (I mean: revenue)"
    assert "already clarified" in llm.calls[1][1]["content"]
    reply = admin.post(f"/sessions/{session}/questions", json={"text": "x", "clarification_of": second["question_id"]})
    assert code(reply) == "INVALID_STATE_TRANSITION"


def test_refusal_by_the_model(admin, session):
    llm.queue({"kind": "refusal", "refusal_reason": "There is no weather data."})
    _, q = ask(admin, session, "What is the weather?")
    assert q["status"] == "REFUSED" and q["refusal_reason"] == "There is no weather data." and q["rows"] == []


@pytest.mark.parametrize("text", ["Delete all rows from North", "Please drop the sales table", "update sales set revenue to 0"])
def test_write_requests_are_refused_without_the_model(admin, session, text):
    _, q = ask(admin, session, text)
    assert q["status"] == "REFUSED" and not llm.calls and not q["attempts"]


def test_describing_the_data_needs_no_model(admin, session):
    _, q = ask(admin, session, "What columns are in this data?")
    assert q["status"] == "ANSWERED" and q["intent"] == "DESCRIBE" and not llm.calls
    assert "60 rows and 5 columns" in q["answer_text"] and q["row_count"] == 5


def test_zero_rows_from_a_misspelled_filter_are_repaired(admin, session):
    llm.queue(sql("SELECT SUM(revenue) AS t FROM sales WHERE region = 'north'"),
              sql("SELECT SUM(revenue) AS t FROM sales WHERE region = 'North'"))
    _, q = ask(admin, session, "Revenue in the north")
    assert q["status"] == "ANSWERED" and len(q["attempts"]) == 2 and q["rows"][0][0]
    assert "values are East, North, South" in llm.calls[1][-1]["content"]


def test_zero_rows_with_a_real_value_are_the_answer(admin, session):
    llm.queue(sql("SELECT product FROM sales WHERE region = 'North' AND quantity > 99"))
    _, q = ask(admin, session, "Big orders in the north")
    assert q["status"] == "ANSWERED" and q["row_count"] == 0 and len(q["attempts"]) == 1


def test_a_failed_repair_keeps_the_empty_result(admin, session):
    llm.queue(sql("SELECT product FROM sales WHERE region = 'nowhere'"), "junk", "junk")
    _, q = ask(admin, session, "Orders from nowhere")
    assert q["status"] == "ANSWERED" and q["row_count"] == 0 and q["sql"].endswith("'nowhere'")


def test_truncation_is_flagged_and_rows_are_paged(admin, session):
    admin.put("/settings", json={"max_result_rows": 20, "display_rows": 10})
    llm.queue(sql("SELECT _row_id, revenue FROM sales ORDER BY revenue DESC"))
    _, q = ask(admin, session, "All orders")
    assert q["truncated"] and q["row_count"] == 20 and len(q["rows"]) == 10
    page = admin.get(f"/questions/{q['question_id']}/rows?page=2&page_size=15&sort=revenue&direction=asc").json()
    assert page["total"] == 20 and len(page["rows"]) == 5 and float(page["rows"][-1][1]) == 600.5
    assert code(admin.get(f"/questions/{q['question_id']}/rows?sort=nope")) == "VALIDATION_ERROR"


def test_follow_up_prompt_includes_the_previous_sql(admin, session):
    llm.queue(sql(GOOD), sql("SELECT product, SUM(revenue) AS total FROM sales GROUP BY product"))
    ask(admin, session, "Revenue by region")
    ask(admin, session, "And by product?")
    prompt = llm.calls[1][1]["content"]
    assert "<previous>" in prompt and GOOD in prompt and "Question: Revenue by region" in prompt
    assert prompt.rstrip().endswith("Question: And by product?")


def test_timeout_gets_one_repair_then_fails(admin, session):
    admin.put("/settings", json={"query_timeout_seconds": 0.2})
    slow = ("SELECT COUNT(*) AS n FROM sales a JOIN sales b ON a.quantity <> b._row_id JOIN sales c ON b.quantity <> c._row_id "
            "JOIN sales d ON c.quantity <> d._row_id JOIN sales e ON d.quantity <> e._row_id JOIN sales f ON e.quantity <> f._row_id")
    llm.queue(sql(slow), sql(slow), sql(GOOD))
    _, q = ask(admin, session, "Something heavy")
    assert q["status"] == "FAILED" and q["error"]["code"] == "QUERY_TIMEOUT"
    assert [a["exec_status"] for a in q["attempts"]] == ["TIMEOUT", "TIMEOUT"]
    assert "too slow" in llm.calls[1][-1]["content"]


def test_ollama_unavailable(admin, session, ready):
    llm.queue(AppError("LLM_UNAVAILABLE", "Ollama is not running."))
    events, q = ask(admin, session, "Revenue by region")
    assert q["status"] == "FAILED" and q["error"]["code"] == "LLM_UNAVAILABLE" and events[-1][0] == "error"
    assert admin.get(f"/datasets/{ready}/schema").status_code == 200


def test_unexpected_errors_still_end_the_question(admin, session):
    llm.queue(RuntimeError("secret detail"))
    events, q = ask(admin, session, "Revenue by region")
    assert q["status"] == "FAILED" and q["error"]["code"] == "INTERNAL_ERROR" and "secret" not in json.dumps(events)


def test_second_question_is_refused_while_one_runs_and_can_be_cancelled(admin, session):
    llm.queue("WAIT")
    done = {}
    thread = threading.Thread(target=lambda: done.update(zip(("events", "q"), ask(admin, session, "slow one"), strict=True)))
    thread.start()
    deadline = time.time() + 5
    while not llm.calls and time.time() < deadline:
        time.sleep(0.02)
    assert code(admin.post(f"/sessions/{session}/questions", json={"text": "another"})) == "QUESTION_IN_PROGRESS"
    running = admin.get(f"/sessions/{session}").json()["questions"][0]
    assert running["status"] == "RUNNING"
    started = time.time()
    assert admin.post(f"/questions/{running['question_id']}/cancel").json()["cancelling"]
    thread.join(5)
    assert time.time() - started < 3 and done["q"]["status"] == "CANCELLED"
    llm.queue(sql(GOOD))
    assert ask(admin, session, "Revenue by region")[1]["status"] == "ANSWERED"


def test_questions_left_running_by_a_crash_are_closed(admin, session, ready):
    with write_session() as db:
        db.add(Question(session_id=session, dataset_id=ready, user_id=1, text="lost"))
    question_runner.fail_interrupted()
    item = admin.get(f"/datasets/{ready}/history").json()["items"][0]
    assert item["status"] == "FAILED" and "restarted" in item["error_message"]


@pytest.mark.parametrize(("text", "expected"), [("   ", "EMPTY_QUESTION"), ("x" * 1001, "VALIDATION_ERROR")])
def test_question_text_is_validated(admin, session, text, expected):
    assert code(admin.post(f"/sessions/{session}/questions", json={"text": text})) == expected


# --- edited SQL, export, history, access -------------------------------------------------------------


def test_edited_sql_uses_the_same_guard(admin, session):
    llm.queue(sql(GOOD))
    _, q = ask(admin, session, "Revenue by region")
    url = f"/questions/{q['question_id']}"
    reply = admin.post(f"{url}/sql", json={"sql": "DELETE FROM sales"})
    assert reply.status_code == 422 and code(reply) == "SQL_GUARD_REJECTED"
    assert reply.json()["error"]["details"] == [{"code": "FORBIDDEN_STATEMENT", "detail": "DELETE"}]
    after = admin.get(url).json()
    assert after["rows"] == q["rows"] and after["sql"] == GOOD
    assert after["attempts"][-1]["origin"] == "USER_EDIT" and after["attempts"][-1]["exec_status"] == "NOT_RUN"
    edited = admin.post(f"{url}/sql", json={"sql": "SELECT COUNT(*) AS n FROM sales"}).json()
    assert edited["rows"] == [[60]] and edited["sql_edited"] and edited["status"] == "ANSWERED" and not edited["assumptions"]
    bad = admin.post(f"{url}/sql", json={"sql": "SELECT CAST(region AS INTEGER) AS n FROM sales"})
    assert code(bad) == "SQL_EXECUTION_ERROR"
    assert [a["attempt_no"] for a in admin.get(url).json()["attempts"]] == [1, 2, 3, 4]


def test_csv_export_is_complete_safe_and_audited(admin, session):
    admin.put("/settings", json={"display_rows": 10})
    llm.queue(sql("SELECT '=1+1' AS formula, region, revenue FROM sales ORDER BY _row_id"))
    _, q = ask(admin, session, "Everything")
    reply = admin.get(f"/questions/{q['question_id']}/export.csv")
    lines = reply.content.decode("utf-8-sig").splitlines()
    assert len(lines) == 61 and lines[0] == "formula,region,revenue" and lines[1].startswith("'=1+1,South,10.5")
    assert "attachment" in reply.headers["content-disposition"]
    assert admin.get("/audit").json()["items"][0]["action"] == "RESULT_EXPORTED"


def test_history_searches_and_filters(admin, session, ready):
    llm.queue(sql(GOOD), {"kind": "refusal", "refusal_reason": "No."})
    ask(admin, session, "Revenue by region 100%")
    ask(admin, session, "Weather")
    url = f"/datasets/{ready}/history"
    assert [i["text"] for i in admin.get(url).json()["items"]] == ["Weather", "Revenue by region 100%"]
    assert admin.get(url, params={"q": "REVENUE"}).json()["total"] == 1
    assert admin.get(url, params={"q": "0%"}).json()["total"] == 1 and admin.get(url, params={"q": "_"}).json()["total"] == 0
    assert admin.get(url, params={"status": "REFUSED"}).json()["total"] == 1
    assert admin.get(f"/datasets/{ready}/sessions").json()["items"][0]["title"] == "Revenue by region 100%"


def test_other_users_see_nothing_of_mine(admin, other, session, ready):
    llm.queue(sql(GOOD), sql(GOOD))
    _, q = ask(admin, session, "Revenue by region")
    qid = q["question_id"]
    calls = [("GET", f"/datasets/{ready}/sessions"), ("POST", f"/datasets/{ready}/sessions"), ("GET", f"/datasets/{ready}/history"),
             ("GET", f"/sessions/{session}"), ("PATCH", f"/sessions/{session}"), ("DELETE", f"/sessions/{session}"),
             ("POST", f"/sessions/{session}/questions"), ("GET", f"/questions/{qid}"), ("GET", f"/questions/{qid}/rows"),
             ("GET", f"/questions/{qid}/events"), ("GET", f"/questions/{qid}/export.csv"), ("POST", f"/questions/{qid}/sql"),
             ("POST", f"/questions/{qid}/cancel")]
    bodies = {"PATCH": {"title": "x"}, "POST": {}}

    def attempt(method, path):
        body = {"text": "x"} if path.endswith("questions") else {"sql": "SELECT 1"} if path.endswith("sql") else bodies.get(method)
        return other.request(method, path, json=body).status_code

    assert [(c, attempt(*c)) for c in calls if attempt(*c) != 404] == []
    admin.patch(f"/datasets/{ready}", json={"visibility": "ALL"})
    assert other.get(f"/datasets/{ready}/history").json()["total"] == 0
    assert attempt("GET", f"/questions/{qid}") == 404 and attempt("GET", f"/sessions/{session}") == 404
    own = other.post(f"/datasets/{ready}/sessions", json={}).json()["id"]
    assert ask(other, own, "Revenue by region")[1]["status"] == "ANSWERED"
    admin.patch(f"/datasets/{ready}", json={"visibility": "PRIVATE"})
    assert attempt("GET", f"/sessions/{own}") == 404


def test_deleting_an_analysis_removes_its_results(admin, session, ready, data_dir):
    llm.queue(sql(GOOD))
    ask(admin, session, "Revenue by region")
    folder = data_dir / "datasets" / str(ready) / "results"
    assert len(list(folder.iterdir())) == 1
    assert admin.delete(f"/sessions/{session}").status_code == 204
    assert not list(folder.iterdir()) and admin.get(f"/datasets/{ready}/history").json()["total"] == 0


def test_a_reimported_dataset_refuses_questions_until_ready(admin, session, ready):
    with write_session() as db:
        from app.models import Dataset
        db.get(Dataset, ready).status = "LOADING"
    assert code(admin.post(f"/sessions/{session}/questions", json={"text": "x"})) == "DATASET_NOT_READY"


# --- charts and summaries ----------------------------------------------------------------------------


def test_answers_carry_a_chart_and_a_verified_summary(admin, session):
    llm.queue(sql(GOOD, chart={"type": "bar", "x": "region", "y": ["total"], "series": None, "title": "South sold 900% more"}))
    llm.summary = [{"sentences": ["total"]}]
    events, q = ask(admin, session, "Revenue by region")
    assert q["chart"]["type"] == "bar" and q["chart_source"] == "LLM" and q["chart"]["title"] == "Total by region"  # never the model's
    assert q["answer_text"].startswith("Total adds up to ") and q["answer_source"] == "LLM_VERIFIED" and len(llm.summaries) == 1
    names = [e for e, _ in events]
    assert names.index("result.ready") < names.index("answer.completed") and "narrative_ms" in q["timings"]


def test_invalid_chart_and_invalid_choice_fall_back(admin, session):
    llm.queue(sql(GOOD, chart={"type": "line", "x": "nope", "y": ["total"]}))
    llm.summary = [{"summary": "It was 1."}]
    _, q = ask(admin, session, "Revenue by region")
    assert q["chart"]["type"] == "bar" and q["chart_source"] == "RULES"
    assert q["answer_source"] == "TEMPLATE" and "is highest at" in q["answer_text"]


def test_the_result_stands_when_the_model_stops_before_the_summary(admin, session):
    llm.queue(sql(GOOD))
    llm.summary = [AppError("LLM_UNAVAILABLE", "gone")]
    _, q = ask(admin, session, "Revenue by region")
    assert q["status"] == "ANSWERED" and q["answer_source"] == "TEMPLATE" and q["row_count"] == 3


def test_chart_type_can_be_switched_within_the_allowed_types(admin, session):
    llm.queue(sql(GOOD))
    _, q = ask(admin, session, "Revenue by region")
    url = f"/questions/{q['question_id']}/chart"
    assert q["chart"]["allowed"] == ["bar", "hbar", "none"]
    assert admin.put(url, json={"type": "hbar"}).json()["chart_source"] == "USER"
    assert admin.get(f"/questions/{q['question_id']}").json()["chart"]["type"] == "hbar"
    assert code(admin.put(url, json={"type": "line"})) == "INVALID_CHART_SPEC"
    assert code(admin.put(url, json={"type": "pie"})) == "VALIDATION_ERROR"
    edited = admin.post(f"/questions/{q['question_id']}/sql", json={"sql": "SELECT COUNT(*) AS n FROM sales"}).json()
    assert edited["chart"]["type"] == "kpi" and edited["answer_text"] == "The result is 60."


# --- found by QA in Phase 3


def until(condition, seconds=10):
    deadline = time.time() + seconds
    while not condition() and time.time() < deadline:
        time.sleep(0.02)
    assert condition()


def in_background(work):
    thread = threading.Thread(target=work)
    thread.start()
    return thread


@pytest.fixture
def bobs_session(other):
    dataset = other.upload("bob.csv", b"region,revenue\nNorth,1\nSouth,2\n").json()["id"]
    other.drain()
    return other.post(f"/datasets/{dataset}/sessions", json={}).json()["id"]


def test_a_late_edited_result_never_reaches_another_users_question(admin, session, other, bobs_session, monkeypatch):
    llm.queue(sql(GOOD))
    mine = ask(admin, session, "Revenue by region")[1]["question_id"]
    real, reached, go_on = question_runner.engine.run, threading.Event(), threading.Event()

    def slow_run(*args, **kwargs):
        result = real(*args, **kwargs)
        reached.set()
        go_on.wait(20)
        return result

    monkeypatch.setattr(question_runner.engine, "run", slow_run)
    replies = []
    thread = in_background(lambda: replies.append(admin.post(f"/questions/{mine}/sql", json={"sql": GOOD})))
    assert reached.wait(20)
    monkeypatch.setattr(question_runner.engine, "run", real)
    assert admin.delete(f"/sessions/{session}").status_code == 204
    llm.queue(sql("SELECT SUM(revenue) AS total FROM bob"))
    before = ask(other, bobs_session, "Total revenue")[1]
    go_on.set()
    thread.join(20)
    assert replies[0].status_code >= 400 and "Total revenue" not in replies[0].text
    assert before["question_id"] != mine
    assert other.get(f"/questions/{before['question_id']}").json() == before


def test_deleting_a_dataset_stops_its_questions_and_never_closes_another_one(admin, session, ready, other, bobs_session):
    llm.queue("WAIT")
    thread = in_background(lambda: admin.post(f"/sessions/{session}/questions", json={"text": "slow one"}))
    until(lambda: llm.calls)
    mine = next(iter(question_runner.running))
    admin.delete(f"/datasets/{ready}")
    admin.drain()
    thread.join(10)
    assert not thread.is_alive() and not question_runner.running
    llm.queue(sql("SELECT SUM(revenue) AS total FROM bob"))
    q = ask(other, bobs_session, "Total revenue")[1]
    assert q["status"] == "ANSWERED" and q["question_id"] != mine


def test_cancelling_during_the_summary_keeps_the_result(admin, session):
    llm.queue(sql(GOOD))
    llm.summary = ["WAIT"]
    done = {}
    thread = in_background(lambda: done.update(q=ask(admin, session, "Revenue by region")[1]))
    until(lambda: llm.summaries)
    admin.post(f"/questions/{next(iter(question_runner.running))}/cancel")
    thread.join(10)
    q = done["q"]
    assert q["status"] == "ANSWERED" and q["answer_source"] == "TEMPLATE" and q["row_count"] == 3


def test_time_spans_are_readable(admin, session):
    llm.queue(sql("SELECT MAX(order_date) - MIN(order_date) AS days, INTERVAL '14 months' AS a, "
                  "INTERVAL '1 day' + INTERVAL '02:03:04.5' AS b, INTERVAL '-5 minutes' AS c, INTERVAL '0 days' AS d FROM sales"))
    q = ask(admin, session, "How long is the period?")[1]
    assert q["rows"] == [[243, "1 year 2 months", "1 day 02:03:04.5", "-00:05:00", "00:00:00"]], q


def test_crafted_queries_are_refused_quickly(admin, session):
    llm.queue(sql(GOOD))
    mine = ask(admin, session, "Revenue by region")[1]["question_id"]
    started = time.time()
    links = "".join(f", a{i}+a{i} AS a{i + 1}" for i in range(25))
    reply = admin.post(f"/questions/{mine}/sql", json={"sql": f"SELECT 1 AS a0{links}"})
    assert code(reply) == "SQL_GUARD_REJECTED" and time.time() - started < 5
