"""The command line helpers in scripts/."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from tests.backend.conftest import PASSWORD, code

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(monkeypatch, name, *args, password=None):
    module = load(name)
    monkeypatch.setattr(sys, "argv", [name, *args])
    if password:
        monkeypatch.setattr(module.getpass, "getpass", lambda _: password)
    return module.main()


def test_create_admin_and_reset_a_password(admin, monkeypatch):
    run(monkeypatch, "create_admin", "grace", password="another-pass-1")
    assert admin.post("/auth/login", json={"username": "grace", "password": "another-pass-1"}).json()["role"] == "admin"
    with pytest.raises(SystemExit, match="exists already"):
        run(monkeypatch, "create_admin", "admin", password="another-pass-1")
    with pytest.raises(SystemExit, match="no user"):
        run(monkeypatch, "create_admin", "nobody", "--reset-password", password="another-pass-1")
    with pytest.raises(SystemExit, match="password"):
        run(monkeypatch, "create_admin", "short", password="short")
    run(monkeypatch, "create_admin", "admin", "--reset-password", password="another-pass-2")
    assert admin.get("/auth/me").status_code == 200  # grace is signed in
    assert code(admin.post("/auth/login", json={"username": "admin", "password": PASSWORD})) == "INVALID_CREDENTIALS"
    assert admin.post("/auth/login", json={"username": "admin", "password": "another-pass-2"}).status_code == 200
    assert admin.get("/audit").json()["first_broken_entry"] is None


@pytest.mark.parametrize(("guard", "expected"), [(96, 0), (94, 1)])
def test_coverage_targets(tmp_path, monkeypatch, capsys, guard, expected):
    names = ["nl2sql/guard.py", "importer/types.py", "charts/spec.py", "narrative/service.py", "anomaly/detectors/outliers.py"]
    files = {f"backend\\app\\{n}".replace("/", "\\"): {"summary": {"num_statements": 100, "covered_lines": guard if "guard" in n else 96}}
             for n in names}
    report = tmp_path / "coverage.json"
    report.write_text(json.dumps({"files": files}), encoding="utf-8")
    assert run(monkeypatch, "check_coverage", str(report)) == expected
    assert ("BELOW" in capsys.readouterr().out) == bool(expected)
