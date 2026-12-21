import sqlite3

import pytest
from backend.conftest import PASSWORD, Api, code


def test_setup_runs_once(anonymous):
    assert anonymous.get("/setup/status").json() == {"needs_setup": True}
    body = {"username": "admin", "display_name": "Ada", "password": PASSWORD}
    assert anonymous.post("/setup/admin", json=body).status_code == 201
    assert anonymous.get("/setup/status").json() == {"needs_setup": False}
    again = anonymous.post("/setup/admin", json=body | {"username": "evil"})
    assert (again.status_code, code(again)) == (403, "FORBIDDEN")


def test_short_password_refused(anonymous):
    reply = anonymous.post("/setup/admin", json={"username": "admin", "display_name": "A", "password": "short"})
    assert (reply.status_code, code(reply)) == (400, "VALIDATION_ERROR")


def test_session_cookie_flags_and_tampering(admin, app):
    fresh = Api(app)
    reply = fresh.post("/auth/login", json={"username": "ADMIN", "password": PASSWORD})
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert fresh.get("/auth/me").json()["role"] == "admin"
    fresh.cookies.set("ds_session", fresh.cookies["ds_session"][:-2] + "xx")
    forged = Api(app)
    forged.cookies.set("ds_session", "eyJ1aWQiOjF9.bad.signature")
    assert forged.get("/auth/me").status_code == 401


def test_csrf_header_required(admin):
    reply = admin.post("/auth/logout", headers={"X-Requested-With": "other"})
    assert (reply.status_code, code(reply)) == (403, "CSRF_HEADER_MISSING")


def test_login_is_throttled_and_generic(admin, app):
    client = Api(app)
    messages = set()
    for name in ("admin", "nobody"):
        reply = client.post("/auth/login", json={"username": name, "password": "wrong-password"})
        assert reply.status_code == 401
        messages.add(reply.json()["error"]["message"])
    assert len(messages) == 1
    for _ in range(4):
        client.post("/auth/login", json={"username": "admin", "password": "wrong-password"})
    blocked = client.post("/auth/login", json={"username": "admin", "password": PASSWORD})
    assert (blocked.status_code, code(blocked)) == (429, "RATE_LIMITED")


def test_password_change_signs_out_other_devices(admin, app):
    phone = Api(app)
    phone.post("/auth/login", json={"username": "admin", "password": PASSWORD})
    changed = admin.post("/auth/password", json={"current_password": PASSWORD, "new_password": "another-pass-22"})
    assert changed.status_code == 204
    assert admin.get("/auth/me").status_code == 200
    assert phone.get("/auth/me").status_code == 401


def test_roles_and_last_admin(admin, other):
    for method, path in (("get", "/users"), ("get", "/settings"), ("get", "/audit")):
        assert getattr(other, method)(path).status_code == 403
    me = admin.get("/auth/me").json()["id"]
    assert code(admin.patch(f"/users/{me}", json={"role": "analyst"})) == "CONFLICT"
    bob = other.get("/auth/me").json()["id"]
    assert admin.patch(f"/users/{bob}", json={"is_active": False}).status_code == 200
    assert other.get("/auth/me").status_code == 401


def test_settings_bounds(admin):
    assert admin.put("/settings", json={"display_rows": 200}).json()["display_rows"] == 200
    assert code(admin.put("/settings", json={"display_rows": 1})) == "VALIDATION_ERROR"
    assert code(admin.put("/settings", json={"nonsense": 1})) == "VALIDATION_ERROR"
    assert admin.get("/settings").json()["display_rows"] == 200


def test_audit_log_is_append_only_and_tamper_evident(admin, data_dir):
    admin.put("/settings", json={"display_rows": 200})
    log = admin.get("/audit").json()
    assert [i["action"] for i in log["items"]] == ["SETTINGS_CHANGED", "SETUP_COMPLETED"]
    assert log["first_broken_entry"] is None
    raw = sqlite3.connect(data_dir / "app.db")
    for statement in ("UPDATE audit_log SET action='X'", "DELETE FROM audit_log"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            raw.execute(statement)
    raw.execute("DROP TRIGGER audit_log_no_update")
    raw.execute("UPDATE audit_log SET action='FORGED' WHERE id=1")
    raw.commit()
    raw.close()
    assert admin.get("/audit").json()["first_broken_entry"] == 1


def test_signing_out_ends_copied_sessions(admin, app):
    copy = Api(app)
    copy.cookies.set("ds_session", admin.cookies["ds_session"])
    assert copy.get("/auth/me").status_code == 200
    admin.post("/auth/logout")
    assert copy.get("/auth/me").status_code == 401


def test_parallel_guesses_are_throttled_and_never_lock_the_database(admin, app):
    from concurrent.futures import ThreadPoolExecutor

    def guess(_):
        return Api(app).post("/auth/login", json={"username": "admin", "password": "wrong-password"}).status_code

    with ThreadPoolExecutor(24) as pool:
        statuses = list(pool.map(guess, range(48)))
    assert statuses.count(401) == 5 and statuses.count(429) == 43


def test_huge_numbers_are_a_client_error(admin):
    assert admin.get("/datasets/99999999999999999999").status_code == 400
