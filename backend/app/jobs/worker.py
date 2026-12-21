"""SQLite-backed job queue with an in-process asyncio worker.

Two lanes: data jobs run one at a time in order, so an import and a deletion never overlap; evaluation
runs take long and get their own lane so they do not block imports.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import is_busy, now, write_session
from app.errors import AppError
from app.models import Dataset, Job, dumps, loads

log = logging.getLogger("datasense")
Handler = Callable[[dict[str, Any]], None]
OnFailure = Callable[[dict[str, Any], AppError], None]
LANES = {
    "data": ("PARSE_DATASET", "LOAD_DATASET", "ANOMALY_SCAN", "DELETE_DATASET"),
    "evaluation": ("RUN_EVALUATION",),
}


class TransientError(Exception):
    """Raise for failures worth retrying, such as a locked file."""


def enqueue(db: Session, job_type: str, payload: dict[str, Any], max_attempts: int = 2) -> Job:
    job = Job(job_type=job_type, payload_json=dumps(payload), max_attempts=max_attempts)
    db.add(job)
    db.flush()
    return job


def requeue_stale() -> None:
    """At startup nothing can really be running: give interrupted jobs another turn."""
    with write_session() as db:
        db.execute(update(Job).where(Job.status == "RUNNING").values(status="QUEUED", locked_at=None))
        waiting = {loads(j.payload_json)["dataset_id"] for j in
                   db.scalars(select(Job).where(Job.status == "QUEUED", Job.job_type == "DELETE_DATASET"))}
        for dataset_id in db.scalars(select(Dataset.id).where(Dataset.status == "DELETING")).all():
            if dataset_id not in waiting:  # its file was still open when the last attempt ran out
                enqueue(db, "DELETE_DATASET", {"dataset_id": dataset_id}, max_attempts=10)


def claim(types: tuple[str, ...]) -> Job | None:
    with write_session() as db:
        job = db.scalar(
            select(Job).where(Job.status == "QUEUED", Job.job_type.in_(types), Job.run_after <= now())
            .order_by(Job.id).limit(1)
        )
        if job:
            job.status, job.locked_at, job.attempts = "RUNNING", now(), job.attempts + 1
        return job


def run_job(job: Job, handlers: dict[str, tuple[Handler, OnFailure]]) -> None:
    started = time.perf_counter()
    payload = loads(job.payload_json)
    handler, on_failure = handlers[job.job_type]
    status = "SUCCEEDED"
    error: AppError | None = None
    try:
        handler(payload)
    except AppError as exc:
        status, error = "FAILED", exc
    except Exception as exc:  # noqa: BLE001 - the queue must survive any handler failure
        log.error("job failed", exc_info=exc, extra={"job_id": job.id, "stage": job.job_type})
        retry = (isinstance(exc, TransientError | OSError) or is_busy(exc)) and job.attempts < job.max_attempts
        status = "QUEUED" if retry else "FAILED"
        error = AppError("INTERNAL_ERROR", "Processing failed unexpectedly. The error was logged.")
    if status == "FAILED" and error:
        on_failure(payload, error)
    with write_session() as db:
        row = db.get(Job, job.id)
        if row:
            row.status = status
            row.last_error = error.code if error else None
            row.finished_at = None if status == "QUEUED" else now()
            if status == "QUEUED":
                later = datetime.now(UTC) + timedelta(seconds=min(60, 2 * job.attempts**2))
                row.run_after = later.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    log.info("job finished", extra={"job_id": job.id, "stage": job.job_type, "status": status,
                                    "duration_ms": round((time.perf_counter() - started) * 1000)})


def drain(lanes: tuple[str, ...] = ("data", "evaluation")) -> int:
    """Run every due job synchronously. Used by tests and scripts."""
    from app.jobs.handlers import HANDLERS

    count = 0
    for lane in lanes:
        while job := claim(LANES[lane]):
            run_job(job, HANDLERS)
            count += 1
    return count


class Worker:
    def __init__(self) -> None:
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        requeue_stale()
        self._tasks = [asyncio.create_task(self._loop(types), name=f"lane-{lane}") for lane, types in LANES.items()]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _loop(self, types: tuple[str, ...]) -> None:
        from app.jobs.handlers import HANDLERS

        while True:
            try:
                job = await asyncio.to_thread(claim, types)
                if job:
                    await asyncio.to_thread(run_job, job, HANDLERS)
                else:
                    await asyncio.sleep(0.4)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.error("worker loop error", exc_info=exc)
                await asyncio.sleep(2)
