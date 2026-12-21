"""Import workflow around the pure importer: state changes, preview storage and metadata rows."""

import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_config
from app.db import now, read_session, write_session
from app.errors import AppError
from app.importer import loader, pipeline
from app.jobs.worker import enqueue
from app.models import Anomaly, Dataset, DatasetColumn, DatasetTable, dumps, loads
from app.schemas import ImportOptions
from app.services import anomalies, datasets
from app.services import settings as settings_service

log = logging.getLogger("datasense")
BUSY = ("UPLOADED", "QUEUED", "PARSING", "LOADING", "PROFILING")


def _folder(dataset_id: int) -> Path:
    return get_config().dataset_dir(dataset_id)


def _set(dataset_id: int, **values: Any) -> Dataset:
    with write_session() as db:
        dataset = db.get(Dataset, dataset_id)
        if dataset is None or dataset.status == "DELETING":
            raise AppError("NOT_FOUND", "The dataset was deleted.")
        for key, value in values.items():
            setattr(dataset, key, value)
        return dataset


class _Progress:
    """Writes progress in steps of at least 5%, so imports do not flood the database."""

    def __init__(self, dataset_id: int, low: float, high: float):
        self.dataset_id, self.low, self.high, self.last = dataset_id, low, high, 0.0

    def __call__(self, share: float) -> None:
        value = self.low + (self.high - self.low) * min(share, 1)
        if value - self.last >= 0.05:
            self.last = value
            _set(self.dataset_id, progress=round(value, 3))


def _source_name(dataset: Dataset) -> str:
    return Path(dataset.original_filename).stem


class _Kept:
    """The latest parsed file, so that confirming an import does not read it a second time.

    Only one is held, and only for some minutes: a parsed 50 MB file takes several hundred MB of memory.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key: tuple[int, str] | None = None
        self._parsed: pipeline.Parsed | None = None
        self._timer: threading.Timer | None = None

    def put(self, key: tuple[int, str], parsed: pipeline.Parsed) -> None:
        with self._lock:
            self._clear()
            self._key, self._parsed = key, parsed
            self._timer = threading.Timer(600, self.drop, args=(key,))
            self._timer.daemon = True
            self._timer.start()

    def take(self, key: tuple[int, str]) -> pipeline.Parsed | None:
        with self._lock:
            parsed = self._parsed if self._key == key else None
            self._clear()
            return parsed

    def drop(self, key: tuple[int, str]) -> None:
        with self._lock:
            if self._key == key:
                self._clear()

    def _clear(self) -> None:
        if self._timer:
            self._timer.cancel()
        self._key = self._parsed = self._timer = None


_kept = _Kept()


def _key(dataset: Dataset, options: ImportOptions) -> tuple[int, str]:
    return dataset.id, dataset.sha256 + dumps(options.model_dump())


def parse_job(payload: dict[str, Any]) -> None:
    dataset = _set(payload["dataset_id"], status="PARSING", progress=0.05, error_code=None, error_message=None)
    options = ImportOptions(**loads(dataset.import_options_json, {}))
    parsed = pipeline.parse(datasets.original_path(dataset), dataset.file_type, _source_name(dataset), options,
                            _Progress(dataset.id, 0.05, 0.95))
    preview = pipeline.preview(parsed)
    _kept.put(_key(dataset, options), parsed)
    (_folder(dataset.id) / "preview.json").write_text(dumps(preview), encoding="utf-8")
    with read_session() as db:
        auto = settings_service.load(db).auto_confirm_clean_imports
    with write_session() as db:
        row = db.get(Dataset, dataset.id)
        if row is None or row.status == "DELETING":
            return
        row.warnings_json, row.progress = dumps(preview["warnings"]), 1.0
        row.status = "NEEDS_REVIEW"
        if auto and not payload.get("interactive") and not pipeline.needs_review(preview):
            queue_load(db, row)


def queue_load(db: Session, dataset: Dataset) -> None:
    dataset.status, dataset.progress = "LOADING", 0.0
    enqueue(db, "LOAD_DATASET", {"dataset_id": dataset.id})


def load_job(payload: dict[str, Any]) -> None:
    dataset = _set(payload["dataset_id"], status="LOADING", progress=0.02)
    options = ImportOptions(**loads(dataset.import_options_json, {}))
    parsed = _kept.take(_key(dataset, options)) or pipeline.parse(
        datasets.original_path(dataset), dataset.file_type, _source_name(dataset), options, _Progress(dataset.id, 0.02, 0.5))
    _set(dataset.id, status="PROFILING", progress=0.5)
    target = _folder(dataset.id) / "data.duckdb"
    profiles = loader.build(target, parsed.tables, _Progress(dataset.id, 0.5, 0.98))
    with write_session() as db:
        row = db.get(Dataset, dataset.id)
        if row is None or row.status == "DELETING":
            return
        _store_schema(db, row, parsed, profiles)
        row.engine_path = target.relative_to(get_config().data_path).as_posix()
        row.warnings_json = dumps(parsed.warnings)
        row.table_count, row.total_rows = len(parsed.tables), sum(p["row_count"] for p in profiles)
        row.status, row.progress, row.ready_at = "READY", 1.0, now()
        row.error_code = row.error_message = None
        db.flush()
        if settings_service.load(db).auto_scan_on_import:
            anomalies.queue_auto_scan(db, row)
    folder = _folder(dataset.id)
    (folder / "applied_options.json").write_text(dumps(options.model_dump(exclude_none=True)), encoding="utf-8")
    if (folder / "preview.json").exists():
        shutil.copyfile(folder / "preview.json", folder / "applied_preview.json")


def _store_schema(db: Session, dataset: Dataset, parsed: pipeline.Parsed, profiles: list[dict[str, Any]]) -> None:
    """Replace the schema rows, keeping the descriptions and roles people entered.

    A table keeps its row, and with it the anomalies somebody has already reviewed.
    """
    known = {t.source_name: t for t in dataset.tables}
    kept = {(t.source_name, c.ordinal): c for t in dataset.tables for c in t.columns}
    names = {t.source_name for t in parsed.tables}
    for old_table in list(dataset.tables):
        old_table.columns.clear()
        if old_table.source_name not in names:
            dataset.tables.remove(old_table)
    db.execute(delete(Anomaly).where(Anomaly.dataset_id == dataset.id, Anomaly.status == "NEW"))
    db.flush()
    for table, stats in zip(parsed.tables, profiles, strict=True):
        active = [c for c in table.columns if not c.excluded]
        row = known.get(table.source_name) or DatasetTable(source_name=table.source_name)
        row.table_name, row.header_row = table.table_name, table.header_row
        row.first_data_row = table.data[0] + 1 if table.data else None
        row.last_data_row = table.data[-1] + 1 if table.data else None
        row.excluded_rows_json = dumps([{"row": e.row, "reason": e.reason} for e in table.excluded_rows])
        row.row_count, row.column_count = stats["row_count"], len(active)
        for column in table.columns:
            old = kept.get((table.source_name, column.ordinal))
            values = stats["columns"].get(column.column_name, {"semantic_role": "TEXT"})
            item = DatasetColumn(
                ordinal=column.ordinal, source_name=column.source_name, column_name=column.column_name,
                data_type=column.data_type, inferred_type=column.inferred_type, type_overridden=int(column.overridden),
                unit=column.unit, is_excluded=int(column.excluded), parse_failure_count=column.parse_failures, **values,
            )
            if old and old.column_name == item.column_name:
                item.description = old.description
                if old.data_type == item.data_type:
                    item.semantic_role = old.semantic_role
            row.columns.append(item)
        if row not in dataset.tables:
            dataset.tables.append(row)


def read_preview(dataset: Dataset) -> dict[str, Any]:
    path = _folder(dataset.id) / "preview.json"
    if dataset.status in BUSY or not path.exists():
        raise AppError("DATASET_NOT_READY", "The file is still being read.")
    return {
        "dataset_id": dataset.id, "status": dataset.status, "can_discard": dataset.engine_path is not None,
        "options": loads(dataset.import_options_json, {}), **json.loads(path.read_text(encoding="utf-8")),
    }


def change_options(db: Session, dataset: Dataset, options: ImportOptions) -> None:
    if dataset.status not in ("NEEDS_REVIEW", "READY", "FAILED"):
        raise AppError("INVALID_STATE_TRANSITION", "Wait until the current import step has finished.")
    dataset.import_options_json = dumps(options.model_dump(exclude_none=True))
    dataset.status, dataset.progress = "QUEUED", 0.0
    enqueue(db, "PARSE_DATASET", {"dataset_id": dataset.id, "interactive": True})


def confirm(db: Session, dataset: Dataset) -> None:
    if dataset.status != "NEEDS_REVIEW":
        raise AppError("INVALID_STATE_TRANSITION", "There is nothing to confirm for this dataset.")
    queue_load(db, dataset)


def discard(db: Session, dataset: Dataset) -> None:
    """Leave a re-import without changing the data that is already loaded."""
    if dataset.status not in ("NEEDS_REVIEW", "FAILED") or not dataset.engine_path:
        raise AppError("INVALID_STATE_TRANSITION", "This dataset has no earlier import to return to.")
    folder = _folder(dataset.id)
    applied, preview = folder / "applied_options.json", folder / "applied_preview.json"
    if preview.exists():
        shutil.copyfile(preview, folder / "preview.json")
        dataset.warnings_json = dumps(json.loads(preview.read_text(encoding="utf-8"))["warnings"])
    dataset.import_options_json = applied.read_text(encoding="utf-8") if applied.exists() else None
    dataset.status, dataset.progress, dataset.error_code, dataset.error_message = "READY", 1.0, None, None
