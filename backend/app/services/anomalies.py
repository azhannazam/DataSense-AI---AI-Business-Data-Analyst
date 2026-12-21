"""Scans and findings in the metadata database. The statistics live in `app.anomaly`."""

import logging
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import and_, case, delete, func, select
from sqlalchemy.orm import Session

from app.anomaly import charts, request
from app.anomaly.common import Finding, Thresholds
from app.anomaly.runner import Col, Located, Outcome, Scan, Source, run
from app.db import now, read_session, write_session
from app.engine.base import QueryError
from app.engine.duckdb_engine import engine, quoted
from app.engine.results import cell, columns, rows
from app.errors import AppError
from app.jobs.worker import enqueue
from app.models import Anomaly, AnomalyRun, Dataset, DatasetColumn, DatasetTable, User, dumps, loads
from app.services import datasets
from app.services import settings as settings_service
from app.services.settings import RuntimeSettings

log = logging.getLogger("datasense")
SHOWN_ROWS = 100


def thresholds(s: RuntimeSettings) -> Thresholds:
    return Thresholds(s.outlier_mad_threshold, s.iqr_multiplier, s.timeseries_threshold, s.min_points_for_detection,
                      s.rare_category_max_share)


def sources(tables: Sequence[DatasetTable]) -> list[Source]:
    return [Source(t.table_name, tuple(Col(c.column_name, c.data_type, c.semantic_role, c.unit) for c in t.active_columns))
            for t in tables]


# --- scanning ---------------------------------------------------------------------------------------


def start(db: Session, dataset: Dataset, trigger: str, user: User | None, params: dict[str, Any]) -> AnomalyRun:
    """Queue a scan. The parameters are checked now, so a mistake is reported at once."""
    settings = settings_service.load(db)
    request.check(params, sources(dataset.tables), settings.multivariate_enabled)
    running = db.scalar(select(AnomalyRun).where(
        AnomalyRun.dataset_id == dataset.id, AnomalyRun.status.in_(("QUEUED", "RUNNING")), AnomalyRun.trigger != "QUESTION"))
    if running:
        raise AppError("CONFLICT", "A scan of this dataset is already running.")
    item = AnomalyRun(dataset_id=dataset.id, trigger=trigger, params_json=dumps(params), started_by=user.id if user else None)
    db.add(item)
    db.flush()
    enqueue(db, "ANOMALY_SCAN", {"anomaly_run_id": item.id, "dataset_id": dataset.id})
    return item


def queue_auto_scan(db: Session, dataset: Dataset) -> None:
    """After an import. A scan that was still waiting for the previous data is simply left to run on the new data."""
    waiting = db.scalar(select(AnomalyRun.id).where(AnomalyRun.dataset_id == dataset.id, AnomalyRun.status.in_(("QUEUED", "RUNNING")), AnomalyRun.trigger != "QUESTION"))
    if waiting is None:
        start(db, dataset, "AUTO_SCAN", None, {})


def scan_job(payload: dict[str, Any]) -> None:
    run_id = payload["anomaly_run_id"]
    with write_session() as db:
        item = db.get(AnomalyRun, run_id)
        dataset = db.get(Dataset, item.dataset_id) if item else None
        if item is None or dataset is None or dataset.status == "DELETING":
            return
        if dataset.status != "READY":
            raise AppError("DATASET_NOT_READY", "The dataset was being imported again, so it was not scanned.")
        item.status = "RUNNING"
        settings = settings_service.load(db)
        found_in, path = sources(dataset.tables), datasets.engine_file(dataset)
        scan = request.check(loads(item.params_json, {}), found_in, settings.multivariate_enabled)
    outcome = run(path, found_in, scan, thresholds(settings))
    with write_session() as db:
        if db.get(AnomalyRun, run_id):
            store(db, db.get_one(AnomalyRun, run_id), outcome, full=scan == request.check({}, found_in, settings.multivariate_enabled))


def dismissed_keys(dataset_id: int) -> set[str]:
    with read_session() as db:
        return set(db.scalars(select(Anomaly.dedupe_key).where(Anomaly.dataset_id == dataset_id, Anomaly.status == "DISMISSED")))


def scan_failed(payload: dict[str, Any], error: AppError) -> None:
    with write_session() as db:
        item = db.get(AnomalyRun, payload["anomaly_run_id"])
        if item:
            item.status, item.finished_at, item.summary_json = "FAILED", now(), dumps({"error": error.message})


def store(db: Session, item: AnomalyRun, outcome: Outcome, full: bool) -> list[int]:
    """Save findings. One that was found before keeps its status, so a dismissed finding stays dismissed.

    After a complete scan, unreviewed findings that no longer occur are removed.
    """
    tables = {t.table_name: t.id for t in db.scalars(select(DatasetTable).where(DatasetTable.dataset_id == item.dataset_id))}
    known = {a.dedupe_key: a for a in db.scalars(select(Anomaly).where(Anomaly.dataset_id == item.dataset_id))}
    ids: list[int] = []
    fresh = dismissed = 0
    for found in outcome.found:
        key = found.key
        row = known.get(key)
        if row is None:
            row = known[key] = Anomaly(dataset_id=item.dataset_id, dedupe_key=key, status="NEW")
            db.add(row)
            fresh += 1
        dismissed += row.status == "DISMISSED"
        _fill(row, found, item.id, tables[found.table])
        db.flush()
        ids.append(row.id)
    if full:
        asked = set(db.scalars(select(AnomalyRun.id).where(AnomalyRun.dataset_id == item.dataset_id, AnomalyRun.trigger == "QUESTION")))
        gone = [a.id for a in known.values() if a.status == "NEW" and a.id not in set(ids)
                and a.anomaly_run_id not in asked]  # an answer links to these
        for start_at in range(0, len(gone), 500):
            db.execute(delete(Anomaly).where(Anomaly.id.in_(gone[start_at : start_at + 500])))
    item.status, item.finished_at = "SUCCEEDED", now()
    item.summary_json = dumps({
        "total": len(outcome.found), "new": fresh, "dismissed": dismissed, "omitted": outcome.omitted, "notes": outcome.notes,
        "by_severity": Counter(x.finding.severity for x in outcome.found),
        "by_detector": Counter(x.finding.detector for x in outcome.found), "anomaly_ids": ids,
    })
    return ids


def _fill(row: Anomaly, found: Located, run_id: int, table_id: int) -> None:
    f = found.finding
    row.anomaly_run_id, row.table_id, row.detector, row.method, row.column_name = run_id, table_id, f.detector, f.method, f.column
    row.group_json, row.row_ids_json, row.affected_rows = dumps(f.group) if f.group else None, dumps(f.row_ids), f.affected
    row.period_start, row.period_end = f.start, f.end
    row.observed_value, row.expected_low, row.expected_high = f.observed, f.low, f.high
    row.score, row.severity, row.explanation = f.score, f.severity, f.explanation
    row.explanation_source, row.context_json = "TEMPLATE", dumps(f.context) if f.context else None


# --- reading ----------------------------------------------------------------------------------------


def run_view(item: AnomalyRun) -> dict[str, Any]:
    return {"anomaly_run_id": item.id, "dataset_id": item.dataset_id, "trigger": item.trigger, "status": item.status,
            "params": loads(item.params_json, {}), "summary": loads(item.summary_json), "started_at": item.started_at,
            "finished_at": item.finished_at}


def view(a: Anomaly, table: str | None, unit: str | None = None) -> dict[str, Any]:
    return {"id": a.id, "dataset_id": a.dataset_id, "anomaly_run_id": a.anomaly_run_id, "table": table, "detector": a.detector,
            "method": a.method, "column": a.column_name, "unit": unit, "group": loads(a.group_json), "affected_rows": a.affected_rows,
            "row_ids": loads(a.row_ids_json, []), "period_start": a.period_start, "period_end": a.period_end,
            "observed": a.observed_value, "expected_low": a.expected_low, "expected_high": a.expected_high, "score": a.score,
            "severity": a.severity, "explanation": a.explanation, "status": a.status, "note": a.status_note,
            "status_at": a.status_at, "created_at": a.created_at}


def listing(db: Session, dataset: Dataset, *, detector: str | None, severity: str | None, status: str | None, column: str | None,
            run_id: int | None, page: int, page_size: int) -> dict[str, Any]:
    everything = [Anomaly.dataset_id == dataset.id]
    if run_id is not None:
        item = db.get(AnomalyRun, run_id)
        if item is None or item.dataset_id != dataset.id:
            raise AppError("NOT_FOUND", "Scan was not found.")
        everything.append(Anomaly.id.in_(loads(item.summary_json, {}).get("anomaly_ids", [])))
    where = list(everything)
    for field, value in ((Anomaly.detector, detector), (Anomaly.severity, severity),
                         (Anomaly.column_name, column)):
        if value:
            where.append(field == value)
    if status:
        where.append(Anomaly.status != "DISMISSED" if status == "OPEN" else Anomaly.status == status)
    rank = case({"HIGH": 0, "MEDIUM": 1, "LOW": 2}, value=Anomaly.severity)
    items = db.execute(select(Anomaly, DatasetTable.table_name, DatasetColumn.unit).join(DatasetTable, DatasetTable.id == Anomaly.table_id)
                       .outerjoin(DatasetColumn, and_(DatasetColumn.table_id == Anomaly.table_id, DatasetColumn.column_name == Anomaly.column_name))
                       .where(*where).order_by(rank, func.abs(Anomaly.score).desc(), Anomaly.id)
                       .offset((page - 1) * page_size).limit(page_size))
    open_ones = [*everything, Anomaly.status != "DISMISSED"]
    tally = {str(s): n for s, n in db.execute(select(Anomaly.severity, func.count()).where(*open_ones).group_by(Anomaly.severity))}
    return {
        "items": [view(a, table, unit) for a, table, unit in items],
        "total": db.scalar(select(func.count()).select_from(Anomaly).where(*where)), "page": page, "page_size": page_size,
        "by_severity": {s: tally.get(s, 0) for s in ("HIGH", "MEDIUM", "LOW")},
        "detectors": sorted(db.scalars(select(Anomaly.detector).where(*everything).distinct())),
        "columns": sorted(c for c in db.scalars(select(Anomaly.column_name).where(*everything).distinct()) if c),
    }


def _finding(a: Anomaly) -> Finding:
    return Finding(a.detector, a.method, a.column_name, a.score, a.severity, a.explanation, loads(a.group_json),  # type: ignore[arg-type]
                   loads(a.row_ids_json, []), a.affected_rows or 0, a.period_start, a.period_end, a.observed_value,
                   a.expected_low, a.expected_high, loads(a.context_json, {}))


def detail(anomaly_id: int) -> dict[str, Any]:
    """The finding with its chart and the rows it concerns. Reads the dataset, never the model."""
    with read_session() as db:
        a = db.get_one(Anomaly, anomaly_id)
        dataset, table = db.get_one(Dataset, a.dataset_id), db.get_one(DatasetTable, a.table_id)
        settings = settings_service.load(db)
        source, path, finding = sources([table])[0], datasets.engine_file(dataset), _finding(a)
        singles = {r for ids in db.scalars(select(Anomaly.row_ids_json).where(
            Anomaly.table_id == table.id, Anomaly.column_name == a.column_name,
            Anomaly.detector.in_(("NUMERIC_OUTLIER", "INVALID_VALUE")))) for r in loads(ids, [])}
        others = [_finding(o) for o in db.scalars(select(Anomaly).where(
            Anomaly.table_id == table.id, Anomaly.column_name == a.column_name, Anomaly.detector == a.detector,
            Anomaly.group_json.is_(a.group_json) if a.group_json is None else Anomaly.group_json == a.group_json,
            Anomaly.id != a.id, Anomaly.status != "DISMISSED"))]
        out = view(a, table.table_name, next((c.unit for c in table.columns if c.column_name == a.column_name), None))
    same = [o for o in others if o.context.get("granularity") == finding.context.get("granularity")
            and o.context.get("aggregation") == finding.context.get("aggregation")]
    gone = AppError("DATASET_NOT_READY", "The data of this finding is not available right now.")
    try:
        # The chart marks similar findings too, but a distribution is clearer with only the one in question.
        out["chart"] = charts.draw(path, source, [finding, *same] if finding.detector in ("TIME_SERIES", "MISSING_SPIKE") else [finding],
                                   thresholds(settings), singles if finding.context.get("without_single_rows") else None)
        out |= affected(path, source, finding)
    except (KeyError, ValueError, QueryError) as exc:  # the columns may have changed with a new import
        raise gone from exc
    return out


def affected(path: Path, source: Source, f: Finding) -> dict[str, Any]:
    """Up to 100 of the rows behind a finding, with their source row numbers."""
    names = ["_row_id"] + [c.name for c in source.columns]
    select_list = ", ".join(map(quoted, names))
    where, order = "", "_row_id"
    params: list[Any] = []
    if f.detector == "TIME_SERIES":
        time = quoted(str(f.context["time_column"]))
        where, params = f"CAST({time} AS DATE) BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)", [f.start, f.end]
        for name, value in (f.group or {}).items():
            where += f" AND CAST({quoted(name)} AS VARCHAR) = ?"
            params.append(value)
        if source.find(f.column):
            order = f"{quoted(str(f.column))} {'DESC' if f.score > 0 else 'ASC'} NULLS LAST, _row_id"
    elif f.row_ids:
        where, params = "_row_id IN (SELECT unnest(?))", [f.row_ids[:SHOWN_ROWS]]
    else:
        return {"columns": [], "rows": [], "row_total": 0}
    table = quoted(source.name)
    total = engine.internal(path, f"SELECT count(*) AS n FROM {table} WHERE {where}", params).column(0)[0].as_py()
    data = engine.internal(path, f"SELECT {select_list} FROM {table} WHERE {where} ORDER BY {order} LIMIT {SHOWN_ROWS}", params)
    return {"columns": columns(data), "rows": rows(data), "row_total": max(int(total), f.affected)}


def set_status(db: Session, anomaly: Anomaly, user: User, status: str, note: str | None) -> None:
    anomaly.status, anomaly.status_note = status, (note or "").strip() or None
    anomaly.status_by, anomaly.status_at = user.id, now()


def summary_rows(found: Sequence[Located]) -> list[dict[str, Any]]:
    """Findings as the result table of a question."""
    return [{
        "severity": x.finding.severity.lower(), "finding": x.finding.detector.replace("_", " ").lower(), "table_name": x.table,
        "column_name": x.finding.column, "group": ", ".join(f"{k} = {v}" for k, v in (x.finding.group or {}).items()) or None,
        "where": _where(x.finding), "observed": cell(x.finding.observed), "expected_low": cell(x.finding.low),
        "expected_high": cell(x.finding.high), "explanation": x.finding.explanation,
    } for x in found]


def _where(f: Finding) -> str:
    if f.start and f.detector in ("TIME_SERIES", "MISSING_SPIKE"):
        return f.start if f.start == f.end else f"{f.start} to {f.end}"
    listed = ", ".join(map(str, f.row_ids[:5]))
    return f"row {listed}" if f.affected == 1 else f"rows {listed}{' …' if f.affected > 5 else ''}"


def describe(scan: Scan, found: Sequence[Located]) -> str:
    """What was checked, in words, for the answer to a question."""
    names = {"NUMERIC_OUTLIER": "unusual values", "TIME_SERIES": "unusual periods", "GROUP_OUTLIER": "values unusual for their group",
             "DUPLICATE_ROW": "duplicate rows", "RARE_CATEGORY": "misspelled labels", "MISSING_SPIKE": "gaps in the data",
             "INVALID_VALUE": "impossible values", "MULTIVARIATE": "unusual combinations"}
    kinds = [names[d] for d in scan.detectors]
    text = "all checks" if len(kinds) >= 7 else ", ".join(kinds)
    place = f"{scan.measure} in {scan.table}" if scan.measure else f"the table {scan.table}" if scan.table else "all tables"
    return f"Looked for {text} in {place}." if len(kinds) < 7 else f"Ran {text} on {place}."
