"""Questions in the metadata database: creating, storing and reading them back.

Running them is in `question_runner.py`.
"""

from pathlib import Path
from typing import Any

import pyarrow as pa
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.config import get_config
from app.db import now, read_session, write_session
from app.engine import results
from app.engine.base import Result
from app.errors import AppError
from app.models import AnalysisSession, Dataset, Feedback, Pin, Question, SqlAttempt, User, dumps, loads
from app.nl2sql.service import Attempt

NEW_TITLE = "New analysis"


# --- reading ----------------------------------------------------------------------------------------


def result_file(question: Question) -> Path:
    if not question.result_path:
        raise AppError("NOT_FOUND", "This question has no stored result.")
    return get_config().data_path / question.result_path


def stored_result(question: Question) -> pa.Table:
    try:
        return results.load(result_file(question))
    except (OSError, pa.ArrowInvalid) as exc:
        raise AppError("NOT_FOUND", "The stored result is missing. Ask the question again.") from exc


def _attempt_out(a: SqlAttempt) -> dict[str, Any]:
    return {"attempt_no": a.attempt_no, "origin": a.origin, "sql": a.sql_proposed, "guard_status": a.guard_status,
            "violations": loads(a.guard_violations_json, []), "exec_status": a.exec_status, "exec_error": a.exec_error,
            "row_count": a.row_count, "llm_ms": a.llm_ms, "exec_ms": a.exec_ms}


def view(db: Session, q: Question, with_rows: int | None = None) -> dict[str, Any]:
    """The stored answer. `with_rows` includes that many result rows."""
    attempts = list(db.scalars(select(SqlAttempt).where(SqlAttempt.question_id == q.id).order_by(SqlAttempt.attempt_no)))
    final = next((a for a in attempts if a.id == q.final_attempt_id), None)
    rated = db.scalar(select(Feedback).where(Feedback.question_id == q.id, Feedback.user_id == q.user_id))
    out: dict[str, Any] = {
        "question_id": q.id, "session_id": q.session_id, "dataset_id": q.dataset_id, "text": q.text, "intent": q.intent,
        "status": q.status, "answer_text": q.answer_text, "answer_source": q.answer_source,
        "assumptions": loads(q.assumptions_json, []), "clarification_question": q.clarification_question,
        "options": loads(q.clarification_options_json, []), "parent_question_id": q.parent_question_id,
        "refusal_reason": q.refusal_reason, "columns": loads(q.result_columns_json, []), "row_count": q.result_row_count,
        "truncated": bool(q.result_truncated), "chart": loads(q.chart_spec_json), "chart_source": q.chart_source,
        "anomaly_run_id": q.anomaly_run_id, "sql": final.sql_proposed if final else None,
        "sql_edited": bool(final and final.origin == "USER_EDIT"), "attempts": [_attempt_out(a) for a in attempts if a.origin != "PIN_REFRESH"],  # how this answer came about
        "timings": loads(q.timings_json, {}), "model_name": q.model_name, "prompt_version": q.prompt_version,
        "error": {"code": q.error_code, "message": q.error_message} if q.error_code else None,
        "created_at": q.created_at, "finished_at": q.finished_at,
        "rating": rated.rating if rated else 0, "rating_comment": rated.comment if rated else None,
        "pinned": db.scalar(select(Pin.id).where(Pin.question_id == q.id, Pin.user_id == q.user_id)) is not None,
    }
    if with_rows is not None:
        out["rows"], out["rows_missing"] = [], False
        if q.result_path:
            try:
                out["rows"] = results.rows(stored_result(q), 0, with_rows)
            except AppError:
                out["rows_missing"] = True
    return out


def view_by_id(question_id: int, with_rows: int) -> dict[str, Any]:
    with read_session() as db:
        question = db.get(Question, question_id)
        return view(db, question, with_rows) if question else {"question_id": question_id, "status": "FAILED"}


def page_of_rows(question: Question, page: int, page_size: int, sort: str | None, descending: bool) -> dict[str, Any]:
    table = stored_result(question)
    if sort:
        if sort not in table.schema.names:
            raise AppError("VALIDATION_ERROR", f"The result has no column “{sort[:60]}”.")
        table = table.sort_by([(sort, "descending" if descending else "ascending")])
    return {"columns": results.columns(table), "rows": results.rows(table, (page - 1) * page_size, page_size),
            "total": table.num_rows, "page": page, "page_size": page_size}


def history(db: Session, dataset: Dataset, user: User, text: str, status: str | None, page: int, size: int) -> dict[str, Any]:
    """The user's own questions. Other people's questions on a shared dataset stay private to them."""
    where = [Question.dataset_id == dataset.id, Question.user_id == user.id]
    if text:
        where.append(Question.text.icontains(text, autoescape=True))
    if status:
        where.append(Question.status == status)
    rows = db.execute(select(Question, Feedback.rating).outerjoin(
        Feedback, and_(Feedback.question_id == Question.id, Feedback.user_id == user.id)).where(*where).order_by(Question.id.desc()).offset((page - 1) * size).limit(size))
    return {"items": [{"question_id": q.id, "session_id": q.session_id, "text": q.text, "status": q.status,
                       "intent": q.intent, "row_count": q.result_row_count, "created_at": q.created_at,
                       "answer_text": q.answer_text, "error_message": q.error_message, "rating": rating or 0}
                      for q, rating in rows],
            "total": db.scalar(select(func.count()).select_from(Question).where(*where)), "page": page, "page_size": size}


def rate(db: Session, question: Question, rating: int, comment: str | None) -> None:
    row = db.scalar(select(Feedback).where(Feedback.question_id == question.id, Feedback.user_id == question.user_id))
    if rating == 0:
        if row:
            db.delete(row)
        return
    if question.status not in ("ANSWERED", "REFUSED", "NEEDS_CLARIFICATION", "FAILED"):
        raise AppError("INVALID_STATE_TRANSITION", "This question has no answer to rate yet.")
    if row is None:
        row = Feedback(question_id=question.id, user_id=question.user_id)
        db.add(row)
    row.rating, row.comment, row.created_at = rating, comment or None, now()


# --- storing ----------------------------------------------------------------------------------------


def create(db: Session, session: AnalysisSession, user: User, text: str, clarification_of: int | None) -> Question:
    """Runs in a write transaction, so two simultaneous requests cannot both pass the running check."""
    text = text.strip()
    if not text:
        raise AppError("EMPTY_QUESTION", "Type a question first.")
    if db.scalar(select(Question.id).where(Question.user_id == user.id, Question.status == "RUNNING").limit(1)):
        raise AppError("QUESTION_IN_PROGRESS", "Your previous question is still being answered. Wait for it or cancel it.")
    if clarification_of is not None:
        original = db.get(Question, clarification_of)
        if original is None or original.session_id != session.id:
            raise AppError("NOT_FOUND", "The question to clarify was not found.")
        if original.status != "NEEDS_CLARIFICATION":
            raise AppError("INVALID_STATE_TRANSITION", "That question does not need a clarification.")
        text = f"{original.text} (I mean: {text})"
    if len(text) > 1000:
        raise AppError("VALIDATION_ERROR", "The question is longer than 1,000 characters.")
    question = Question(session_id=session.id, dataset_id=session.dataset_id, user_id=user.id, text=text,
                        parent_question_id=clarification_of)
    db.add(question)
    if session.title == NEW_TITLE:
        session.title = text[:80]
    session.updated_at = now()
    db.flush()
    return question


def save_attempt(db: Session, question_id: int, attempt: Attempt) -> int:
    """Insert, or update the row of the same attempt number. Number 0 means "the next one"."""
    if not attempt.number:
        highest = db.scalar(select(func.max(SqlAttempt.attempt_no)).where(SqlAttempt.question_id == question_id))
        attempt.number = (highest or 0) + 1
    row = db.scalar(select(SqlAttempt).where(SqlAttempt.question_id == question_id, SqlAttempt.attempt_no == attempt.number))
    if row is None:
        row = SqlAttempt(question_id=question_id, attempt_no=attempt.number, origin=attempt.origin)
        db.add(row)
    row.raw_llm_response, row.sql_proposed, row.sql_executed = attempt.raw, attempt.sql, attempt.executed
    row.guard_status, row.guard_violations_json = attempt.guard_status, dumps(attempt.violations) if attempt.violations else None
    row.exec_status, row.exec_error, row.row_count = attempt.exec_status, attempt.error, attempt.row_count
    row.llm_ms, row.exec_ms = attempt.llm_ms, attempt.exec_ms
    db.flush()
    return row.id


def record_attempt(question_id: int, attempt: Attempt) -> None:
    with write_session() as db:
        still_there(db, question_id)
        save_attempt(db, question_id, attempt)


def store_result(question: Question, result: Result) -> pa.Table:
    """Write the result file and the columns that describe it. Returns the table as stored."""
    table = results.storable(result.table)
    path = get_config().dataset_dir(question.dataset_id) / "results" / f"{question.id}.parquet"
    results.save(table, path)
    question.result_path = path.relative_to(get_config().data_path).as_posix()
    question.result_columns_json = dumps(results.columns(table))
    question.result_row_count, question.result_truncated = table.num_rows, int(result.truncated)
    return table


def still_there(db: Session, question_id: int) -> Question:
    question = db.get(Question, question_id)
    if question is None:
        raise AppError("DATASET_NOT_READY", "The dataset or analysis was deleted while the question was running.")
    return question
