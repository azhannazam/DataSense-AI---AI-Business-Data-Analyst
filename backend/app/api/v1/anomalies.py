from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.errors import AppError, not_found
from app.models import AnomalyRun, Dataset
from app.schemas import ScanRequest, StatusNote
from app.security import CurrentUser, Db, VisibleAnomaly, VisibleDataset, require_ready, visible_dataset
from app.services import anomalies

router = APIRouter()
Status = Literal["OPEN", "NEW", "ACKNOWLEDGED", "DISMISSED"]  # OPEN: everything that was not dismissed


@router.post("/datasets/{dataset_id}/anomaly-runs", status_code=202)
def start_scan(dataset: VisibleDataset, user: CurrentUser, db: Db, body: ScanRequest | None = None) -> dict:
    require_ready(dataset)
    item = anomalies.start(db, dataset, "MANUAL", user, (body or ScanRequest()).model_dump(exclude_none=True))
    db.commit()
    return {"anomaly_run_id": item.id, "status": item.status}


@router.get("/datasets/{dataset_id}/anomaly-runs")
def list_scans(dataset: VisibleDataset, db: Db) -> dict:
    """The latest scans. Scans that answered somebody's question belong to that question and are not listed."""
    items = db.scalars(select(AnomalyRun).where(AnomalyRun.dataset_id == dataset.id, AnomalyRun.trigger != "QUESTION")
                       .order_by(AnomalyRun.id.desc()).limit(20))
    return {"items": [anomalies.run_view(i) for i in items]}


def _own_or_shared(db: Db, run_id: int, user: CurrentUser) -> AnomalyRun:
    """A scan that answered a question is as private as the question, also in a shared dataset."""
    item = db.get(AnomalyRun, run_id)
    if item is None or (item.trigger == "QUESTION" and item.started_by != user.id):
        raise not_found("Scan")
    return item


@router.get("/anomaly-runs/{run_id}")
def get_scan(run_id: int, user: CurrentUser, db: Db) -> dict:
    item = _own_or_shared(db, run_id, user)
    visible_dataset(item.dataset_id, user, db)
    return anomalies.run_view(item)


@router.get("/datasets/{dataset_id}/anomalies")
def list_anomalies(
    dataset: VisibleDataset, user: CurrentUser, db: Db, detector: Annotated[str | None, Query(max_length=40)] = None,
    severity: Literal["LOW", "MEDIUM", "HIGH"] | None = None, status: Status | None = None,
    column: Annotated[str | None, Query(max_length=100)] = None, run: int | None = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    if run is not None:
        _own_or_shared(db, run, user)
    return anomalies.listing(db, dataset, detector=detector, severity=severity, status=status, column=column, run_id=run,
                             page=page, page_size=page_size)


@router.get("/anomalies/{anomaly_id}")
def get_anomaly(anomaly: VisibleAnomaly, user: CurrentUser, db: Db) -> dict:
    dataset = db.get_one(Dataset, anomaly.dataset_id)
    require_ready(dataset)
    owner, anomaly_id = dataset.owner_id == user.id, anomaly.id
    db.rollback()  # drawing the chart reads the dataset, which can take a moment
    return anomalies.detail(anomaly_id) | {"is_owner": owner}


def _decide(anomaly: VisibleAnomaly, user: CurrentUser, db: Db, status: str, note: str | None) -> dict:
    if db.get_one(Dataset, anomaly.dataset_id).owner_id != user.id:
        raise AppError("FORBIDDEN", "Only the dataset's owner can review its anomalies.")
    anomalies.set_status(db, anomaly, user, status, note)
    db.commit()
    return anomalies.view(anomaly, None)


@router.post("/anomalies/{anomaly_id}/acknowledge")
def acknowledge(body: StatusNote, anomaly: VisibleAnomaly, user: CurrentUser, db: Db) -> dict:
    return _decide(anomaly, user, db, "ACKNOWLEDGED", body.note)


@router.post("/anomalies/{anomaly_id}/dismiss")
def dismiss(body: StatusNote, anomaly: VisibleAnomaly, user: CurrentUser, db: Db) -> dict:
    return _decide(anomaly, user, db, "DISMISSED", body.note)


@router.post("/anomalies/{anomaly_id}/reopen")
def reopen(anomaly: VisibleAnomaly, user: CurrentUser, db: Db) -> dict:
    """Undo a decision made by mistake."""
    return _decide(anomaly, user, db, "NEW", None)
