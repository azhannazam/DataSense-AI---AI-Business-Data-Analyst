"""Dataset lifecycle: creation, serialisation and deletion."""

import logging
import re
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_config
from app.errors import AppError
from app.jobs.worker import enqueue
from app.models import Anomaly, Dataset, Question, User, loads
from app.services import audit, uploads

log = logging.getLogger("datasense")


def create(db: Session, user: User, filename: str, upload: uploads.StoredUpload) -> Dataset:
    existing = db.scalar(select(Dataset).where(Dataset.owner_id == user.id, Dataset.sha256 == upload.sha256))
    if existing:
        raise AppError("DUPLICATE_UPLOAD", f"You already uploaded this file as “{existing.name}”.",
                       [{"code": "DATASET_ID", "detail": str(existing.id)}])
    base = Path(filename.replace("\\", "/")).name
    stem = re.sub(r"[_\-\s]+", " ", Path(base).stem).strip() or "Untitled"
    dataset = Dataset(
        owner_id=user.id, name=stem[:120], original_filename=base[:255], stored_path="",
        file_type=upload.file_type, file_size_bytes=upload.size, sha256=upload.sha256, status="QUEUED",
    )
    db.add(dataset)
    db.flush()
    path = uploads.move_into_place(upload, dataset.id)
    dataset.stored_path = path.relative_to(get_config().data_path).as_posix()
    enqueue(db, "PARSE_DATASET", {"dataset_id": dataset.id})
    audit.record(db, "DATASET_UPLOADED", "dataset", dataset.id, user.id,
                 {"file_type": upload.file_type, "bytes": upload.size})
    return dataset


def original_path(dataset: Dataset) -> Path:
    return get_config().data_path / dataset.stored_path


def engine_file(dataset: Dataset) -> Path:
    return get_config().data_path / (dataset.engine_path or f"datasets/{dataset.id}/data.duckdb")


def mark_for_deletion(db: Session, dataset: Dataset, user: User) -> None:
    dataset.status = "DELETING"
    # Frees UNIQUE(owner_id, sha256) at once, so the same file can be uploaded again.
    dataset.sha256 = f"{dataset.id:x}".rjust(64, "x")
    enqueue(db, "DELETE_DATASET", {"dataset_id": dataset.id}, max_attempts=10)
    audit.record(db, "DATASET_DELETED", "dataset", dataset.id, user.id)


def remove_files(dataset_id: int) -> None:
    folder = get_config().dataset_dir(dataset_id)
    if folder.exists():
        shutil.rmtree(folder)  # OSError (for example an open file on Windows) makes the job retry


def summary(db: Session, dataset: Dataset, user: User) -> dict[str, Any]:
    open_anomalies = db.scalar(select(func.count()).select_from(Anomaly).where(
        Anomaly.dataset_id == dataset.id, Anomaly.status == "NEW"))
    last = db.scalar(select(Question.text).where(
        Question.dataset_id == dataset.id, Question.user_id == user.id).order_by(Question.id.desc()).limit(1))
    return {
        "id": dataset.id, "name": dataset.name, "description": dataset.description,
        "original_filename": dataset.original_filename, "file_type": dataset.file_type,
        "file_size_bytes": dataset.file_size_bytes, "visibility": dataset.visibility, "status": dataset.status,
        "progress": dataset.progress, "table_count": dataset.table_count, "total_rows": dataset.total_rows,
        "column_count": sum(t.column_count for t in dataset.tables),
        "error_code": dataset.error_code, "error_message": dataset.error_message,
        "created_at": dataset.created_at, "ready_at": dataset.ready_at,
        "is_owner": dataset.owner_id == user.id, "owner": dataset.owner.display_name,
        "anomaly_count": open_anomalies, "last_question": last,
    }


def detail(db: Session, dataset: Dataset, user: User) -> dict[str, Any]:
    return summary(db, dataset, user) | {
        "warnings": loads(dataset.warnings_json, []),
        "tables": [
            {"id": t.id, "source_name": t.source_name, "table_name": t.table_name, "description": t.description,
             "row_count": t.row_count, "column_count": t.column_count, "header_row": t.header_row,
             "first_data_row": t.first_data_row, "last_data_row": t.last_data_row,
             "excluded_rows": loads(t.excluded_rows_json, [])}
            for t in dataset.tables
        ],
    }
