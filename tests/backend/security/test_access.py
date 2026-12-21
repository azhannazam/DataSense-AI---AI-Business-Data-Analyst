"""Every route, tried by the wrong person. New routes are covered without changing this file."""

import pytest

from app.main import create_app
from tests.backend.integration.test_questions import CSV, GOOD, ask, llm, sql

OPEN = {("GET", "/api/v1/health"), ("GET", "/api/v1/setup/status"), ("GET", "/api/v1/setup"), ("POST", "/api/v1/setup/admin"),
        ("POST", "/api/v1/auth/login")}
BODIES = {"feedback": {"rating": 1}, "sql": {"sql": "SELECT 1"}, "chart": {"type": "bar"}, "questions": {"text": "Revenue"},
          "pins": {"question_id": 1}, "import-options": {}, "sessions": {}}


def routes():
    out = []

    def walk(items, prefix=""):
        for route in items:
            if inner := getattr(route, "original_router", None):  # FastAPI keeps included routers as a tree
                walk(inner.routes, prefix)
                continue
            path = route.path if route.path.startswith("/api/v1") else "/api/v1" + route.path
            out.extend((m, path) for m in sorted(getattr(route, "methods", None) or ()) if m != "HEAD")

    walk(create_app(run_worker=False).routes)
    return list(dict.fromkeys(out))


ROUTES = routes()


def test_the_routes_were_found():
    assert len(ROUTES) >= 45 and ("GET", "/api/v1/datasets/{dataset_id}") in ROUTES


@pytest.mark.parametrize(("method", "path"), [r for r in ROUTES if r not in OPEN])
def test_nothing_works_without_signing_in(anonymous, method, path):
    url = path.removeprefix("/api/v1")
    for name in ("dataset_id", "session_id", "question_id", "anomaly_id", "pin_id", "run_id", "user_id", "table_id", "column_id"):
        url = url.replace(f"{{{name}}}", "1")
    assert "{" not in url, url
    assert anonymous.request(method, url, json={} if method in ("POST", "PUT", "PATCH") else None).status_code == 401


def test_private_data_is_invisible_to_another_user(admin, other):
    llm.reset()
    dataset = admin.upload("sales.csv", CSV).json()["id"]
    admin.drain()
    session = admin.post(f"/datasets/{dataset}/sessions", json={}).json()["id"]
    llm.queue(sql(GOOD))
    question = ask(admin, session, "Revenue by region")[1]["question_id"]
    pin = admin.post(f"/datasets/{dataset}/pins", json={"question_id": question}).json()["id"]
    schema = admin.get(f"/datasets/{dataset}/schema").json()["tables"][0]
    ids = {"dataset_id": dataset, "session_id": session, "question_id": question, "pin_id": pin, "run_id": 1, "anomaly_id": 1,
           "table_id": schema["id"], "column_id": schema["columns"][0]["id"]}
    tried = 0
    for method, path in ROUTES:
        if "{" not in path or "{user_id}" in path or path.startswith("/api/v1/evaluation"):
            continue
        url = path.removeprefix("/api/v1")
        for name, value in ids.items():
            url = url.replace(f"{{{name}}}", str(value))
        body = BODIES.get(url.rsplit("/", 1)[-1], {"title": "x"} if method == "PATCH" else {}) if method in ("POST", "PUT", "PATCH") else None
        reply = other.request(method, url, json=body)
        if reply.status_code == 400:  # the body is checked before the owner; then nothing was revealed either
            assert "sales" not in reply.text
            continue
        assert reply.status_code == 404, (method, path, reply.status_code, reply.text[:200])
        tried += 1
    assert tried >= 25
    assert admin.get(f"/questions/{question}").json()["rating"] == 0
