import io
import zipfile

import openpyxl
from backend.conftest import code


def workbook() -> bytes:
    book = openpyxl.Workbook()
    book.active.append(["region", "revenue"])
    book.active.append(["North", 10])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def zipped(**entries) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name.replace("__", "/"), data)
    return out.getvalue()


def test_upload_and_list(admin, data_dir):
    reply = admin.upload("Sales_2025.csv")
    assert reply.status_code == 201
    body = reply.json()
    assert (body["name"], body["status"], body["file_type"]) == ("Sales 2025", "QUEUED", "CSV")
    assert [d["id"] for d in admin.get("/datasets").json()["items"]] == [body["id"]]
    assert (data_dir / "datasets" / str(body["id"]) / "original.csv").exists()
    assert not list((data_dir / "incoming").iterdir())
    assert admin.upload("book.xlsx", workbook()).status_code == 201


def test_rejected_uploads(admin, data_dir, monkeypatch):
    cases = [
        ("a.xls", b"x", "UNSUPPORTED_FILE_TYPE"), ("a.xlsm", workbook(), "UNSUPPORTED_FILE_TYPE"),
        ("a.txt", b"x", "UNSUPPORTED_FILE_TYPE"), ("a", b"x", "UNSUPPORTED_FILE_TYPE"),
        ("a.csv", workbook(), "UNSUPPORTED_FILE_TYPE"), ("a.csv", b"%PDF-1.4", "UNSUPPORTED_FILE_TYPE"),
        ("a.csv", b"a,b\n1,\x00\n", "UNSUPPORTED_FILE_TYPE"), ("a.xlsx", b"a,b\n", "UNSUPPORTED_FILE_TYPE"),
        ("a.xlsx", b"PK\x03\x04garbage", "CORRUPT_FILE"), ("a.csv", b"", "EMPTY_FILE"),
        ("a.xlsx", zipped(readme="x"), "UNSUPPORTED_FILE_TYPE"),
        ("a.xlsx", zipped(xl__workbook_xml="x", xl__vbaProject_bin="x").replace(b"_xml", b".xml").replace(
            b"_bin", b".bin"), "UNSUPPORTED_FILE_TYPE"),
        ("a.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, "UNSUPPORTED_FILE_TYPE"),
    ]
    for name, content, expected in cases:
        reply = admin.upload(name, content)
        assert (reply.status_code, code(reply)) == (400, expected), name
    assert admin.get("/datasets").json()["items"] == []
    assert not list((data_dir / "incoming").iterdir())


def test_zip_bomb_refused(admin, monkeypatch):
    monkeypatch.setattr("app.services.uploads.MAX_UNCOMPRESSED", 1_000)
    assert code(admin.upload("a.xlsx", zipped(**{"xl/workbook.xml": "0" * 5_000}))) == "FILE_TOO_LARGE"


def test_size_limit(admin, monkeypatch):
    from app.config import get_config

    monkeypatch.setattr(get_config(), "max_upload_mb", 0)
    assert code(admin.upload("a.csv", b"a,b\n")) == "FILE_TOO_LARGE"


def test_duplicate_then_delete_then_reupload(admin, data_dir):
    first = admin.upload().json()["id"]
    again = admin.upload("renamed.csv")
    assert (again.status_code, code(again)) == (409, "DUPLICATE_UPLOAD")
    assert again.json()["error"]["details"][0]["detail"] == str(first)
    assert admin.delete(f"/datasets/{first}").status_code == 204
    assert admin.get(f"/datasets/{first}").status_code == 404
    assert admin.upload().status_code == 201
    admin.drain()
    assert not (data_dir / "datasets" / str(first)).exists()
    assert len(admin.get("/datasets").json()["items"]) == 1


def test_path_in_filename_is_ignored(admin, data_dir):
    body = admin.upload("../../evil.csv").json()
    assert body["original_filename"] == "evil.csv"
    assert (data_dir / "datasets" / str(body["id"]) / "original.csv").exists()


def test_private_by_default_then_shared(admin, other):
    mine = admin.upload().json()["id"]
    assert other.get("/datasets").json()["items"] == []
    for call in (other.get(f"/datasets/{mine}"), other.patch(f"/datasets/{mine}", json={"name": "x"}),
                 other.delete(f"/datasets/{mine}")):
        assert (call.status_code, code(call)) == (404, "NOT_FOUND")
    admin.patch(f"/datasets/{mine}", json={"visibility": "ALL"})
    assert other.get(f"/datasets/{mine}").json()["is_owner"] is False
    assert other.patch(f"/datasets/{mine}", json={"name": "x"}).status_code == 403
    assert other.delete(f"/datasets/{mine}").status_code == 403


def test_anonymous_gets_401(anonymous):
    assert anonymous.get("/datasets").status_code == 401
    assert anonymous.upload().status_code == 401


def test_deletion_retries_and_resumes_after_restart(admin, monkeypatch):
    from app.db import write_session
    from app.jobs import worker
    from app.models import Job

    mine = admin.upload().json()["id"]
    admin.drain()
    admin.delete(f"/datasets/{mine}")

    def locked(_):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr("app.services.datasets.remove_files", locked)
        admin.drain()
    with write_session() as db:
        job = db.query(Job).filter_by(job_type="DELETE_DATASET").one()
        assert job.status == "QUEUED"
        job.status = "FAILED"  # as if every attempt had run out
    worker.requeue_stale()
    admin.drain()
    assert admin.upload().json()["id"] > mine  # ids are never reused
