"""Every test gets its own data directory, database and client. No test needs Ollama or the network."""

import io
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="datasense-import-")
os.environ["LLM_MODE"] = "scripted"
os.environ["LOG_LEVEL"] = "ERROR"

import pytest
from fastapi.testclient import TestClient
from hypothesis import settings as hypothesis_settings

from app import config, db, security
from app.jobs import worker
from app.main import create_app

hypothesis_settings.register_profile("no-deadline", deadline=None)  # a busy machine is not a failure
hypothesis_settings.load_profile("no-deadline")

PASSWORD = "correct-horse-1"


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    config.get_config.cache_clear()
    db.get_engine.cache_clear()
    security.login_throttle.reset()
    yield tmp_path
    db.get_engine().dispose()
    config.get_config.cache_clear()
    db.get_engine.cache_clear()


@pytest.fixture
def app(data_dir):
    return create_app(run_worker=False)


class Api(TestClient):
    """Test client with the CSRF header set and a few shortcuts."""

    def __init__(self, app):
        super().__init__(app, base_url="http://testserver/api/v1", headers={"X-Requested-With": "datasense"})

    def upload(self, name="sales.csv", content=b"region,revenue\nNorth,10\nSouth,20\n"):
        return self.post("/datasets", files={"file": (name, io.BytesIO(content))})

    def drain(self):
        return worker.drain()


@pytest.fixture
def anonymous(app):
    with Api(app) as client:
        yield client


@pytest.fixture
def admin(anonymous):
    reply = anonymous.post("/setup/admin", json={"username": "admin", "display_name": "Ada", "password": PASSWORD})
    assert reply.status_code == 201
    return anonymous


@pytest.fixture
def other(app, admin):
    """A second, non-admin user with their own cookie jar."""
    admin.post("/users", json={"username": "bob", "display_name": "Bob", "password": PASSWORD})
    client = Api(app)
    assert client.post("/auth/login", json={"username": "bob", "password": PASSWORD}).status_code == 200
    return client


def code(reply):
    return reply.json()["error"]["code"]
