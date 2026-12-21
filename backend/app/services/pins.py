"""Pinned answers. A pin keeps the question, not its result: opening it runs the stored SQL again."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.charts import spec as charts
from app.db import now, read_session
from app.engine import results
from app.errors import AppError
from app.models import Dataset, Pin, Question, SqlAttempt, User, loads
from app.nl2sql import schema_context
from app.nl2sql.service import Attempt
from app.services import datasets
from app.services import settings as settings_service
from app.services.question_runner import guarded_run, pin_title

MAX_PINS = 30


def view(pin: Pin, question: Question, sql: str) -> dict[str, Any]:
    return {"id": pin.id, "dataset_id": pin.dataset_id, "question_id": question.id, "session_id": question.session_id,
            "title": pin.title, "position": pin.position, "question": question.text, "sql": sql, "created_at": pin.created_at}


def _rows(user: User, dataset: Dataset) -> Any:
    return (select(Pin, Question, SqlAttempt.sql_proposed).join(Question, Question.id == Pin.question_id)
            .join(SqlAttempt, SqlAttempt.id == Question.final_attempt_id)
            .where(Pin.user_id == user.id, Pin.dataset_id == dataset.id).order_by(Pin.position, Pin.id))


def listing(db: Session, user: User, dataset: Dataset) -> list[dict[str, Any]]:
    # The place in the list, not the stored number: removed pins leave gaps in those.
    return [view(pin, question, sql) | {"position": i} for i, (pin, question, sql) in enumerate(db.execute(_rows(user, dataset)))]


def create(db: Session, user: User, dataset: Dataset, question: Question, title: str | None) -> dict[str, Any]:
    if question.dataset_id != dataset.id:
        raise AppError("NOT_FOUND", "The question was not found in this dataset.")
    attempt = db.get(SqlAttempt, question.final_attempt_id) if question.final_attempt_id else None
    if question.status != "ANSWERED" or attempt is None or not attempt.sql_proposed:
        raise AppError("INVALID_STATE_TRANSITION", "Only answers that come from a query can be pinned.")
    mine = [Pin.user_id == user.id, Pin.dataset_id == dataset.id]
    if db.scalar(select(Pin.id).where(Pin.user_id == user.id, Pin.question_id == question.id)):
        raise AppError("CONFLICT", "This answer is already on the dashboard.")
    if (db.scalar(select(func.count()).select_from(Pin).where(*mine)) or 0) >= MAX_PINS:
        raise AppError("CONFLICT", f"A dashboard holds at most {MAX_PINS} pins. Remove one first.")
    last = db.scalar(select(func.max(Pin.position)).where(*mine))
    pin = Pin(user_id=user.id, dataset_id=dataset.id, question_id=question.id, position=0 if last is None else last + 1,
              title=(title or pin_title(db, question))[:120])
    db.add(pin)
    db.flush()
    return view(pin, question, attempt.sql_proposed)


def update(db: Session, pin: Pin, title: str | None, position: int | None) -> None:
    if title:
        pin.title = title
    if position is not None:
        others = list(db.scalars(select(Pin).where(Pin.user_id == pin.user_id, Pin.dataset_id == pin.dataset_id, Pin.id != pin.id)
                                 .order_by(Pin.position, Pin.id)))
        others.insert(min(position, len(others)), pin)
        for place, item in enumerate(others):
            item.position = place
    db.flush()


def refresh(pin_id: int) -> dict[str, Any]:
    """Run the pinned SQL against the current data, through the guard. The stored answer stays as it was."""
    with read_session() as db:
        pin = db.get_one(Pin, pin_id)
        question, dataset = db.get_one(Question, pin.question_id), db.get_one(Dataset, pin.dataset_id)
        if dataset.status != "READY":
            raise AppError("DATASET_NOT_READY", "The dataset is being imported. The pin refreshes when it is ready.")
        final = db.get(SqlAttempt, question.final_attempt_id) if question.final_attempt_id else None
        if final is None or not final.sql_proposed:
            raise AppError("INVALID_STATE_TRANSITION", "The pinned answer no longer has a query.")
        settings, sql, stored = settings_service.load(db), final.sql_proposed, loads(question.chart_spec_json, {}) or {}
        schema, path = schema_context.engine_schema(dataset.tables), datasets.engine_file(dataset)
        question_id = question.id
    try:
        result = guarded_run(question_id, Attempt(0, "PIN_REFRESH", sql=sql), schema, path, settings)
    except AppError as exc:
        if exc.code == "SQL_EXECUTION_ERROR" and exc.message.startswith("Binder Error"):  # the query ran before
            raise AppError(exc.code, "A column of this query has another type since the data was imported again. Ask the question again.") from exc
        raise
    table = results.storable(result.table)
    return {"id": pin_id, "columns": results.columns(table), "rows": results.rows(table, 0, settings.display_rows),
            "row_count": table.num_rows, "truncated": result.truncated, "chart": _chart(table, stored, result.truncated), "refreshed_at": now()}


def _chart(table: Any, stored: dict[str, Any], truncated: bool) -> dict[str, Any]:
    """The chart the user chose for the answer, drawn with today's rows. Falls back to the rules if it no longer fits."""
    try:
        spec = charts.build(charts.classify(table), stored.get("type") or "none", x=(stored.get("x") or {}).get("field"),
                            y=[m["field"] for m in stored.get("y") or []], series=(stored.get("series") or {}).get("field"))
    except charts.InvalidChart:
        return charts.choose(table, None, truncated)[0]
    return charts.mark_truncated(spec, table.num_rows, truncated)
