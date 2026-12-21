"""Evaluation runs. Administrators only."""

from fastapi import APIRouter
from sqlalchemy import select

from app.errors import AppError, not_found
from app.models import EvalRun
from app.schemas import EvaluationStart
from app.security import AdminUser, Db
from app.services import audit, evaluation

router = APIRouter()


@router.post("/evaluation/runs", status_code=202)
def start_run(body: EvaluationStart, admin: AdminUser, db: Db) -> dict:
    run = evaluation.queue(db, body.suite)
    audit.record(db, "EVALUATION_STARTED", "evaluation", run.id, admin.id, {"suite": body.suite})
    db.commit()
    return evaluation.view(db, run)


@router.get("/evaluation/runs")
def list_runs(_: AdminUser, db: Db) -> dict:
    return {"items": [evaluation.view(db, r) for r in db.scalars(select(EvalRun).order_by(EvalRun.id.desc()).limit(50))]}


@router.get("/evaluation/runs/{run_id}")
def get_run(run_id: int, _: AdminUser, db: Db) -> dict:
    run = db.get(EvalRun, run_id)
    if run is None:
        raise not_found("Evaluation run")
    return evaluation.view(db, run, items=True)


@router.post("/evaluation/runs/{run_id}/cancel", status_code=202)
def cancel_run(run_id: int, admin: AdminUser, db: Db) -> dict:
    run = db.get(EvalRun, run_id)
    if run is None:
        raise not_found("Evaluation run")
    if run.status != "RUNNING":
        raise AppError("INVALID_STATE_TRANSITION", "This run has already ended.")
    audit.record(db, "EVALUATION_CANCELLED", "evaluation", run_id, admin.id, {"suite": run.suite})
    db.commit()
    evaluation.cancel(run_id)
    return {"id": run_id, "status": "FAILED"}
