"""Analysis sessions, questions, their results and history."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from app.api.v1.imports import SSE_HEADERS, sse
from app.db import read_session, write_session
from app.engine.results import to_csv
from app.models import AnalysisSession, Question, User
from app.schemas import ChartChoice, EditedSql, QuestionCreate, Rating, SessionCreate, SessionPatch
from app.security import (
    CurrentUser,
    Db,
    OwnQuestion,
    OwnSession,
    VisibleDataset,
    own_session,
    require_ready,
    visible_dataset,
)
from app.services import audit, question_runner, questions, suggestions
from app.services import settings as settings_service

router = APIRouter()


def _session_out(s: AnalysisSession, count: int) -> dict:
    return {"id": s.id, "dataset_id": s.dataset_id, "title": s.title, "created_at": s.created_at,
            "updated_at": s.updated_at, "question_count": count}


@router.get("/datasets/{dataset_id}/suggested-questions")
def suggested_questions(dataset: VisibleDataset) -> dict:
    require_ready(dataset)
    return {"items": suggestions.starter_questions(dataset.tables)}


@router.get("/datasets/{dataset_id}/sessions")
def list_sessions(dataset: VisibleDataset, user: CurrentUser, db: Db) -> dict:
    count = select(func.count()).where(Question.session_id == AnalysisSession.id).scalar_subquery()
    rows = db.execute(select(AnalysisSession, count).where(
        AnalysisSession.dataset_id == dataset.id, AnalysisSession.user_id == user.id
    ).order_by(AnalysisSession.updated_at.desc(), AnalysisSession.id.desc()).limit(200))
    return {"items": [_session_out(s, n) for s, n in rows]}


@router.post("/datasets/{dataset_id}/sessions", status_code=201)
def create_session(body: SessionCreate, dataset: VisibleDataset, user: CurrentUser, db: Db) -> dict:
    require_ready(dataset)
    session = AnalysisSession(user_id=user.id, dataset_id=dataset.id, title=body.title or questions.NEW_TITLE)
    db.add(session)
    db.commit()
    return _session_out(session, 0)


@router.get("/sessions/{session_id}")
def get_session(session: OwnSession, db: Db) -> dict:
    """The session with its latest 50 questions. Older ones are in the history."""
    limit = settings_service.load(db).display_rows
    total = db.scalar(select(func.count()).select_from(Question).where(Question.session_id == session.id)) or 0
    items = list(db.scalars(select(Question).where(Question.session_id == session.id).order_by(Question.id.desc()).limit(50)))
    return _session_out(session, total) | {"questions": [questions.view(db, q, limit) for q in reversed(items)]}


@router.patch("/sessions/{session_id}")
def rename_session(body: SessionPatch, session: OwnSession, db: Db) -> dict:
    session.title = body.title
    db.commit()
    return {"id": session.id, "title": session.title}


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session: OwnSession, db: Db) -> None:
    items = list(db.scalars(select(Question).where(Question.session_id == session.id)))
    live = [q.id for q in items if q.status == "RUNNING"]
    files = [questions.result_file(q) for q in items if q.result_path]
    db.delete(session)
    db.commit()
    for question_id in live:
        question_runner.cancel(question_id)
    for file in files:
        file.unlink(missing_ok=True)


def _stream(run: question_runner.Run) -> StreamingResponse:
    async def body() -> AsyncIterator[str]:
        async for item in run.follow():
            yield sse(*item) if item else ": keep-alive\n\n"

    return StreamingResponse(body(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/sessions/{session_id}/questions")
async def ask(session_id: int, body: QuestionCreate, user: CurrentUser, db: Db) -> StreamingResponse:
    user_id = user.id
    await asyncio.to_thread(db.rollback)  # this request streams for a long time: do not keep its write lock

    def create() -> int:
        with write_session() as own:
            person = own.get_one(User, user_id)
            session = own_session(session_id, person, own)
            require_ready(visible_dataset(session.dataset_id, person, own))
            return questions.create(own, session, person, body.text, body.clarification_of).id

    return _stream(question_runner.start(await asyncio.to_thread(create)))


def _stored(question_id: int) -> dict:
    with read_session() as db:
        return questions.view(db, db.get_one(Question, question_id), settings_service.load(db).display_rows)


@router.get("/questions/{question_id}")
def get_question(question: OwnQuestion) -> dict:
    return _stored(question.id)


@router.get("/questions/{question_id}/events")
async def follow_question(question: OwnQuestion, db: Db) -> StreamingResponse:
    """Reconnect to a question that is still being answered, from its first event."""
    question_id = question.id
    db.close()  # the stream outlives this session: give its connection back to the pool
    if run := question_runner.running.get(question_id):
        return _stream(run)
    final = sse("answer.completed", await asyncio.to_thread(_stored, question_id))
    return StreamingResponse(iter([final]), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/questions/{question_id}/rows")
def question_rows(question: OwnQuestion, page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
                  page_size: Annotated[int, Query(ge=1, le=500)] = 50, sort: str | None = None,
                  direction: Literal["asc", "desc"] = "asc") -> dict:
    return questions.page_of_rows(question, page, page_size, sort, direction == "desc")


@router.get("/questions/{question_id}/export.csv")
def export_csv(question: OwnQuestion) -> StreamingResponse:
    table = questions.stored_result(question)
    with write_session() as db:
        audit.record(db, "RESULT_EXPORTED", "question", question.id, question.user_id, {"rows": table.num_rows})

    def body() -> Iterator[str]:
        yield "﻿"  # tells Excel the file is UTF-8
        yield from to_csv(table)

    return StreamingResponse(body(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="datasense-question-{question.id}.csv"'})


@router.post("/questions/{question_id}/sql")
def run_sql(body: EditedSql, question: OwnQuestion, db: Db) -> dict:
    question_id = question.id
    db.rollback()  # a query may take seconds: the service opens its own short transactions
    question_runner.run_edited_sql(question_id, body.sql)
    return _stored(question_id)


@router.put("/questions/{question_id}/chart")
def change_chart(body: ChartChoice, question: OwnQuestion, db: Db) -> dict:
    question_runner.change_chart(db, question, body.type, body.x, body.y, body.series)
    db.commit()
    return _stored(question.id)


@router.put("/questions/{question_id}/feedback")
def rate_answer(body: Rating, question: OwnQuestion, db: Db) -> dict:
    questions.rate(db, question, body.rating, body.comment)
    db.commit()
    return {"question_id": question.id, "rating": body.rating, "comment": body.comment if body.rating else None}


@router.post("/questions/{question_id}/cancel", status_code=202)
def cancel_question(question: OwnQuestion, db: Db) -> dict:
    question_id, running = question.id, question.status == "RUNNING"
    db.rollback()
    if running:
        question_runner.cancel(question_id)
    return {"question_id": question_id, "cancelling": running}


@router.get("/datasets/{dataset_id}/history")
def history(dataset: VisibleDataset, user: CurrentUser, db: Db, q: Annotated[str, Query(max_length=200)] = "",
            status: Literal["RUNNING", "ANSWERED", "NEEDS_CLARIFICATION", "REFUSED", "FAILED", "CANCELLED"] | None = None,
            page: Annotated[int, Query(ge=1, le=1_000_000)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 30) -> dict:
    return questions.history(db, dataset, user, q.strip(), status, page, page_size)
