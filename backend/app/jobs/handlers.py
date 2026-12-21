"""Job handlers. Every handler is idempotent: running it twice gives the same end state."""

from typing import Any

from app.db import write_session
from app.errors import AppError
from app.jobs.worker import Handler, OnFailure
from app.models import Dataset
from app.services import anomalies, datasets, evaluation, imports, question_runner


def _fail_dataset(payload: dict[str, Any], error: AppError) -> None:
    with write_session() as db:
        dataset = db.get(Dataset, payload["dataset_id"])
        if dataset and dataset.status != "DELETING":
            dataset.status, dataset.error_code, dataset.error_message = "FAILED", error.code, error.message


def delete_dataset(payload: dict[str, Any]) -> None:
    question_runner.cancel_all(payload["dataset_id"])
    datasets.remove_files(payload["dataset_id"])
    with write_session() as db:
        dataset = db.get(Dataset, payload["dataset_id"])
        if dataset:
            db.delete(dataset)


def _ignore(_: dict[str, Any], __: AppError) -> None:
    return None


HANDLERS: dict[str, tuple[Handler, OnFailure]] = {
    "PARSE_DATASET": (imports.parse_job, _fail_dataset),
    "LOAD_DATASET": (imports.load_job, _fail_dataset),
    "ANOMALY_SCAN": (anomalies.scan_job, anomalies.scan_failed),
    "RUN_EVALUATION": (evaluation.run_job, evaluation.failed),
    "DELETE_DATASET": (delete_dataset, _ignore),
}
