"""Pins, refresh and feedback."""

import pytest
from sqlalchemy import select

from app.db import read_session
from app.models import SqlAttempt
from tests.backend.conftest import code
from tests.backend.integration.test_questions import CSV, GOOD, ask, llm, ready, session, sql  # noqa: F401


@pytest.fixture
def answered(admin, session):  # noqa: F811
    llm.reset()
    llm.queue(sql(GOOD, chart={"type": "hbar", "x": "region", "y": ["total"], "series": None}))
    return ask(admin, session, "Revenue by region")[1]


def pin(client, question, **body):
    return client.post(f"/datasets/{question['dataset_id']}/pins", json={"question_id": question["question_id"], **body})


def test_pin_runs_the_stored_sql_again_through_the_guard(admin, answered):
    assert answered["pinned"] is False
    item = pin(admin, answered).json()
    assert item["title"] == "Total by region" and item["sql"] == GOOD
    fresh = admin.post(f"/pins/{item['id']}/refresh").json()
    assert fresh["rows"] == answered["rows"] and fresh["chart"]["type"] == "hbar" and fresh["row_count"] == 3
    after = admin.get(f"/questions/{answered['question_id']}").json()
    assert after["pinned"] and after["attempts"] == answered["attempts"]  # the answer itself is unchanged
    with read_session() as db:
        last = db.scalar(select(SqlAttempt).order_by(SqlAttempt.id.desc()).limit(1))
        assert (last.origin, last.guard_status, last.exec_status) == ("PIN_REFRESH", "PASSED", "SUCCEEDED")
    assert code(pin(admin, answered)) == "CONFLICT"


def test_refresh_shows_new_data_after_a_reimport_and_refuses_a_missing_column(admin, answered):
    item = pin(admin, answered, title="Mine").json()
    dataset = answered["dataset_id"]
    name = admin.get(f"/datasets/{dataset}/import-preview").json()["tables"][0]["source_name"]
    reply = admin.put(f"/datasets/{dataset}/import-options", json={"tables": {name: {"columns": {"2": {"excluded": True}}}}})
    assert reply.status_code in (200, 202), reply.text
    admin.drain()
    admin.post(f"/datasets/{dataset}/confirm-import")
    admin.drain()
    reply = admin.post(f"/pins/{item['id']}/refresh")
    assert reply.status_code == 422 and code(reply) == "SQL_GUARD_REJECTED" and "region" in reply.text
    assert admin.get(f"/datasets/{dataset}/pins").json()["items"][0]["title"] == "Mine"


def test_rename_reorder_remove(admin, session, answered):  # noqa: F811
    ids = [pin(admin, answered).json()["id"]]
    for text in ("Orders", "Quantity"):
        llm.queue(sql(f"SELECT COUNT(*) AS {text.lower()} FROM sales"))
        ids.append(pin(admin, ask(admin, session, text)[1]).json()["id"])
    dataset = answered["dataset_id"]

    def order():
        return [p["id"] for p in admin.get(f"/datasets/{dataset}/pins").json()["items"]]

    assert order() == ids
    admin.patch(f"/pins/{ids[2]}", json={"position": 0})
    assert order() == [ids[2], ids[0], ids[1]]
    admin.patch(f"/pins/{ids[2]}", json={"position": 999})
    assert order() == ids
    assert admin.patch(f"/pins/{ids[0]}", json={"title": "  New  "}).json()["title"] == "New"
    assert admin.patch(f"/pins/{ids[0]}", json={"title": " "}).status_code == 400
    assert admin.delete(f"/pins/{ids[0]}").status_code == 204 and order() == ids[1:]
    admin.delete(f"/sessions/{session}")
    assert order() == []


def test_only_answers_with_a_query_can_be_pinned(admin, session):  # noqa: F811
    llm.queue({"kind": "refusal", "refusal_reason": "No."})
    assert code(pin(admin, ask(admin, session, "Tell me a joke")[1])) == "INVALID_STATE_TRANSITION"


def test_pins_are_private(admin, other, answered):
    item = pin(admin, answered).json()
    assert pin(other, answered).status_code == 404
    admin.patch(f"/datasets/{answered['dataset_id']}", json={"visibility": "ALL"})
    assert other.get(f"/datasets/{answered['dataset_id']}/pins").json()["items"] == []
    assert pin(other, answered).status_code == 404  # the dataset is shared, the question is not
    for reply in (other.post(f"/pins/{item['id']}/refresh"), other.delete(f"/pins/{item['id']}"),
                  other.patch(f"/pins/{item['id']}", json={"title": "x"})):
        assert reply.status_code == 404


def test_feedback(admin, answered):
    url = f"/questions/{answered['question_id']}"
    assert answered["rating"] == 0
    assert admin.put(f"{url}/feedback", json={"rating": -1, "comment": "Wrong quarter"}).status_code == 200
    stored = admin.get(url).json()
    assert (stored["rating"], stored["rating_comment"]) == (-1, "Wrong quarter")
    admin.put(f"{url}/feedback", json={"rating": 1})
    assert admin.get(f"/datasets/{answered['dataset_id']}/history").json()["items"][0]["rating"] == 1
    admin.put(f"{url}/feedback", json={"rating": 0})
    assert admin.get(url).json()["rating"] == 0
    assert admin.put(f"{url}/feedback", json={"rating": 5}).status_code == 400


# --- found by QA in Phase 6


def test_positions_have_no_gaps_after_a_removal(admin, session, answered):  # noqa: F811
    ids = [pin(admin, answered).json()["id"]]
    for i in range(4):
        llm.queue(sql(f"SELECT COUNT(*) AS n{i} FROM sales"))
        ids.append(pin(admin, ask(admin, session, f"q{i}")[1]).json()["id"])
    admin.delete(f"/pins/{ids[0]}")
    admin.delete(f"/pins/{ids[1]}")
    items = admin.get(f"/datasets/{answered['dataset_id']}/pins").json()["items"]
    assert [p["position"] for p in items] == [0, 1, 2]
    admin.patch(f"/pins/{ids[3]}", json={"position": items[1]["position"] - 1})  # "earlier" on the second
    assert [p["id"] for p in admin.get(f"/datasets/{answered['dataset_id']}/pins").json()["items"]] == [ids[3], ids[2], ids[4]]


@pytest.mark.parametrize("own", [None, "My view"])
def test_a_pin_is_renamed_with_its_edited_query_unless_the_user_named_it(admin, answered, own):
    pin(admin, answered, **({"title": own} if own else {}))
    edited = admin.post(f"/questions/{answered['question_id']}/sql", json={"sql": "SELECT product, COUNT(*) AS n FROM sales GROUP BY 1"})
    assert edited.status_code == 200
    item = admin.get(f"/datasets/{answered['dataset_id']}/pins").json()["items"][0]
    assert "product" in item["sql"] and item["title"] == (own or edited.json()["chart"]["title"])
    assert item["title"] != "Total by region"


def test_a_pin_without_a_chart_does_not_keep_a_question_that_no_longer_fits(admin, session):  # noqa: F811
    llm.queue(sql("SELECT product, region FROM sales WHERE region = 'North'"))
    answer = ask(admin, session, "Orders in the North")[1]
    assert pin(admin, answer).json()["title"] == "Orders in the North"
    admin.post(f"/questions/{answer['question_id']}/sql", json={"sql": "SELECT product, region FROM sales WHERE region = 'South'"})
    assert admin.get(f"/datasets/{answer['dataset_id']}/pins").json()["items"][0]["title"] == "Edited query"
