"""Runs questions: in the background with live events for the model's SQL, directly for a user's edited SQL."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.anomaly import request
from app.anomaly.charts import draw as charts_for_findings
from app.anomaly.runner import Scan
from app.anomaly.runner import run as scan_tables
from app.charts import spec as charts
from app.clients.ollama import get_llm
from app.db import now, read_session, write_session
from app.engine import results
from app.engine.base import QueryError, QueryTimeout, Result
from app.engine.duckdb_engine import engine
from app.errors import AppError
from app.models import AnomalyRun, Dataset, DatasetTable, Pin, Question, SqlAttempt, dumps, loads
from app.narrative import facts, templates
from app.narrative.selection import picked
from app.narrative.service import narrate
from app.nl2sql import guard, schema_context
from app.nl2sql.router import route
from app.nl2sql.service import Attempt, Outcome, Target, answer_query
from app.prompts import ANOMALY_PARAMS, NL2SQL
from app.services import anomalies, datasets, questions
from app.services import settings as settings_service
from app.services.settings import RuntimeSettings

log = logging.getLogger("datasense")
WRITE_REFUSAL = "DataSense only reads data. It cannot change or delete anything in a dataset."


@dataclass
class Run:
    """A question being answered. It continues if the browser disconnects; any number of readers can follow."""

    question_id: int
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    waiting: set[asyncio.Event] = field(default_factory=set)
    done: bool = False
    task: asyncio.Task[None] | None = None

    async def emit(self, event: str, data: dict[str, Any]) -> None:
        self.events.append((event, data))
        self.wake()

    def wake(self) -> None:
        for reader in self.waiting:
            reader.set()

    async def follow(self) -> AsyncIterator[tuple[str, dict[str, Any]] | None]:
        """All events from the start. None means nothing happened for a while (send a keep-alive)."""
        seen, news = 0, asyncio.Event()
        self.waiting.add(news)
        try:
            while True:
                news.clear()
                while seen < len(self.events):
                    seen += 1
                    yield self.events[seen - 1]
                if self.done:
                    return
                try:
                    await asyncio.wait_for(news.wait(), 10)
                except TimeoutError:
                    yield None
        finally:
            self.waiting.discard(news)


running: dict[int, Run] = {}


def start(question_id: int) -> Run:
    run = running[question_id] = Run(question_id)
    run.task = asyncio.create_task(_answer(run))
    return run


async def stop_all() -> None:
    tasks = [r.task for r in running.values() if r.task]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def fail_interrupted() -> None:
    """After a restart nothing is running any more."""
    with write_session() as db:
        db.execute(update(Question).where(Question.status == "RUNNING").values(
            status="FAILED", error_code="INTERRUPTED", finished_at=now(),
            error_message="The app restarted while this question was being answered. Ask it again."))
        db.execute(update(AnomalyRun).where(AnomalyRun.trigger == "QUESTION", AnomalyRun.status == "RUNNING").values(
            status="FAILED", finished_at=now()))


def cancel(question_id: int) -> None:
    run = running.get(question_id)
    if run and run.task:
        run.task.get_loop().call_soon_threadsafe(run.task.cancel)
        return
    with write_session() as db:
        db.execute(update(Question).where(Question.id == question_id, Question.status == "RUNNING").values(
            status="CANCELLED", finished_at=now()))


def cancel_all(dataset_id: int) -> None:
    """The dataset is being deleted: stop the questions that still work on it."""
    with read_session() as db:
        live = list(db.scalars(select(Question.id).where(Question.dataset_id == dataset_id, Question.status == "RUNNING")))
    for question_id in live:
        cancel(question_id)


@dataclass
class Job:
    text: str
    clarified: bool
    settings: RuntimeSettings
    tables: list[DatasetTable]
    target: Target
    previous: dict[str, Any] | None


def _load(question_id: int) -> Job:
    with read_session() as db:
        question = db.get(Question, question_id)
        dataset = db.get(Dataset, question.dataset_id) if question else None
        if question is None or dataset is None or dataset.status != "READY":
            raise AppError("DATASET_NOT_READY", "The dataset was deleted or is being imported again.")
        settings = settings_service.load(db)
        tables = list(dataset.tables)
        target = target_for(dataset, question.text, settings)
        return Job(question.text, question.parent_question_id is not None, settings, tables, target, _previous(db, question))


def target_for(dataset: Dataset, text: str, settings: RuntimeSettings) -> Target:
    tables = list(dataset.tables)
    return Target(datasets.engine_file(dataset), schema_context.engine_schema(tables),
                  schema_context.build(tables, text, settings, datetime.now(UTC).date()))


def _previous(db: Session, question: Question) -> dict[str, Any] | None:
    """The last answered question of the same analysis, for follow-ups such as "and by product?"."""
    row = db.execute(
        select(Question, SqlAttempt.sql_proposed).join(SqlAttempt, SqlAttempt.id == Question.final_attempt_id)
        .where(Question.session_id == question.session_id, Question.id < question.id, Question.status == "ANSWERED")
        .order_by(Question.id.desc()).limit(1)).first()
    if row is None or not row[1]:
        return None
    return {"question": row[0].text, "sql": row[1], "columns": [c["name"] for c in loads(row[0].result_columns_json, [])]}


async def _answer(run: Run) -> None:
    question_id, started = run.question_id, time.perf_counter()
    try:
        await run.emit("question.created", {"question_id": question_id})
        job = await asyncio.to_thread(_load, question_id)
        kind = route(job.text)
        if kind == "WRITE":
            await asyncio.to_thread(_finish, question_id, started, status="REFUSED", intent="OUT_OF_SCOPE",
                                    refusal_reason=WRITE_REFUSAL)
        elif kind == "DESCRIBE":
            await asyncio.to_thread(_describe, question_id, started, job.tables)
        elif kind != "ANOMALY" or not await _anomalies(run, job, started):
            await _query(run, job, started)
        await run.emit("answer.completed", await asyncio.to_thread(questions.view_by_id, question_id, job.settings.display_rows))
    except asyncio.CancelledError:
        await asyncio.to_thread(_finish, question_id, started, status="CANCELLED")
        await run.emit("answer.completed", await asyncio.to_thread(questions.view_by_id, question_id, 0))
    except AppError as exc:
        await _failed(run, started, exc)
    except Exception as exc:  # noqa: BLE001 - the question must always reach a final state
        log.error("question failed", exc_info=exc, extra={"question_id": question_id})
        await _failed(run, started, AppError("INTERNAL_ERROR", "Something went wrong while answering. The error was logged."))
    finally:
        run.done = True
        run.wake()
        running.pop(question_id, None)


async def _failed(run: Run, started: float, exc: AppError) -> None:
    await asyncio.to_thread(_finish, run.question_id, started, status="FAILED", error_code=exc.code, error_message=exc.message)
    await run.emit("error", exc.body()["error"] | {"question_id": run.question_id})


async def _query(run: Run, job: Job, started: float) -> None:
    question_id = run.question_id

    async def record(attempt: Attempt) -> None:
        await asyncio.to_thread(questions.record_attempt, question_id, attempt)

    def note_model() -> None:
        with write_session() as db:
            question = questions.still_there(db, question_id)
            question.model_name, question.prompt_version = job.settings.model_name, NL2SQL

    await asyncio.to_thread(note_model)
    outcome = await answer_query(job.text, job.target, job.settings, get_llm(), previous=job.previous,
                                 clarified=job.clarified, emit=run.emit, record=record)
    timings, answer = outcome.timings(), outcome.answer
    if outcome.kind == "FAILED" or answer is None:
        code, message = outcome.error_code or "SQL_GENERATION_FAILED", outcome.error_message or "No answer was found."
        await asyncio.to_thread(_finish, question_id, started, timings, status="FAILED", intent="QUERY",
                                error_code=code, error_message=message)
        raise AppError(code, message)
    if outcome.kind == "CLARIFICATION":
        await asyncio.to_thread(_finish, question_id, started, timings, status="NEEDS_CLARIFICATION", intent="CLARIFICATION",
                                clarification_question=answer.clarification_question,
                                clarification_options_json=dumps(answer.options))
    elif outcome.kind == "REFUSAL":
        await asyncio.to_thread(_finish, question_id, started, timings, status="REFUSED", intent="OUT_OF_SCOPE",
                                refusal_reason=answer.refusal_reason)
    else:
        ready, computed = await asyncio.to_thread(_store_outcome, question_id, outcome, job.settings)
        await run.emit("result.ready", ready)  # the computed result is shown before the wording is ready
        await run.emit("stage", {"stage": "SUMMARISING"})
        try:
            text, source, spent = await narrate(get_llm(), job.settings.model_name, outcome.conversation, computed,
                                                outcome.filters, job.settings.narrative_enabled)
        except (AppError, asyncio.CancelledError):  # the model failed or the user stopped waiting, but the result stands
            text, source, spent = templates.answer(computed, outcome.filters), "TEMPLATE", 0
        await asyncio.to_thread(_finish, question_id, started, timings | {"narrative_ms": spent}, status="ANSWERED",
                                intent="QUERY", answer_text=text, answer_source=source)


async def _anomalies(run: Run, job: Job, started: float) -> bool:
    """The model only fills in the parameters of a scan. False: it was an ordinary question after all."""
    question_id, found_in, settings = run.question_id, anomalies.sources(job.tables), job.settings
    await run.emit("stage", {"stage": "PLANNING_SCAN"})

    def note_model() -> None:
        with write_session() as db:
            question = questions.still_there(db, question_id)
            question.model_name, question.prompt_version = settings.model_name, ANOMALY_PARAMS

    await asyncio.to_thread(note_model)
    params, problem, spent = await request.from_question(job.text, job.target.context, found_in, get_llm(), settings.model_name)
    if params is None:
        return False
    timings = {"llm_ms": spent}
    scan = request.check(params, found_in, settings.multivariate_enabled) if not problem else None
    asked = set(params.get("detectors") or ()) & request.NEED_MEASURE
    if scan is None or (asked and not scan.measure and scan.aggregation != "COUNT" and not job.clarified):
        options = [c.name for s in found_in if scan is None or scan.table in (None, s.name) for c in s.measures]
        if scan is None or len(options) > 1:
            text = "Which number column should be checked for anomalies?" if options else problem
            await asyncio.to_thread(_finish, question_id, started, timings, status="NEEDS_CLARIFICATION", intent="ANOMALY",
                                    clarification_question=text, clarification_options_json=dumps(list(dict.fromkeys(options))[:4]))
            return True
    await run.emit("stage", {"stage": "SCANNING"})
    ignored = str(params.get("not_applied") or "").strip()[:150]
    values = await asyncio.to_thread(_scan, question_id, job, scan, ignored)
    await asyncio.to_thread(_finish, question_id, started, timings, status="ANSWERED", intent="ANOMALY", **values)
    return True


def _scan(question_id: int, job: Job, scan: Scan, ignored: str) -> dict[str, Any]:
    """Run the detectors, keep the findings, and write the answer from them."""
    with write_session() as db:
        question = questions.still_there(db, question_id)
        item = AnomalyRun(dataset_id=question.dataset_id, trigger="QUESTION", params_json=dumps(asdict(scan)), status="RUNNING",
                          started_by=question.user_id)
        db.add(item)
        db.flush()
        run_id, dataset_id = item.id, item.dataset_id
    try:
        return _scan_and_store(question_id, job, scan, ignored, run_id, dataset_id)
    except Exception as exc:
        problem = exc if isinstance(exc, AppError) else AppError("INTERNAL_ERROR", "The scan failed.")
        anomalies.scan_failed({"anomaly_run_id": run_id}, problem)
        raise


def _scan_and_store(question_id: int, job: Job, scan: Scan, ignored: str, run_id: int, dataset_id: int) -> dict[str, Any]:
    limits, found_in = anomalies.thresholds(job.settings), anomalies.sources(job.tables)
    outcome = scan_tables(job.target.path, found_in, scan, limits)
    dismissed = anomalies.dismissed_keys(dataset_id)
    everything, outcome = outcome, replace(outcome, found=[x for x in outcome.found if x.key not in dismissed])
    hidden = len(everything.found) - len(outcome.found)
    assumptions = [anomalies.describe(scan, outcome.found)]
    chart: dict[str, Any] = {"type": "none", "title": "", "allowed": ["none"]}
    if outcome.found:
        top = outcome.found[0]
        alike = [x.finding for x in outcome.found if (x.table, x.finding.detector, x.finding.column, x.finding.group)
                 == (top.table, top.finding.detector, top.finding.column, top.finding.group)]
        source = next(s for s in found_in if s.name == top.table)
        chart = charts_for_findings(job.target.path, source, alike, limits)
        if top.finding.detector == "TIME_SERIES":
            assumptions.append(f"Periods come from {top.finding.context['time_column']}")
    if ignored:
        assumptions.append(f"Not applied, because a scan covers the whole table: {ignored}")
    assumptions += [str(n["text"]) for n in outcome.notes[:3]]
    rows = anomalies.summary_rows(outcome.found)
    kinds = {"severity": pa.string(), "finding": pa.string(), "table_name": pa.string(), "column_name": pa.string(),
             "group": pa.string(), "where": pa.string(), "observed": pa.float64(), "expected_low": pa.float64(),
             "expected_high": pa.float64(), "explanation": pa.string()}
    table = pa.table({k: pa.array([r[k] for r in rows], kind) for k, kind in kinds.items()})
    count = len(outcome.found)
    if count:
        text = f"{count:,} {'anomaly was' if count == 1 else 'anomalies were'} found. {'' if count == 1 else 'The strongest: '}{outcome.found[0].finding.explanation}"
    elif not outcome.checks:
        text = f"This could not be checked: {outcome.skipped[0] if outcome.skipped else 'the data has nothing suitable to compare'}."
    elif outcome.skipped or hidden:
        text = "No anomalies were found in the parts that could be checked." if outcome.skipped else "No new anomalies were found."
    else:
        text = "No anomalies were found. Nothing that was checked is outside the range that the rest of the data suggests."
    if hidden:
        text += f" {hidden:,} dismissed {'finding is' if hidden == 1 else 'findings are'} not listed."
    if outcome.omitted:
        text += f" {outcome.omitted:,} weaker findings are not listed."
    with write_session() as db:
        question = questions.still_there(db, question_id)
        if question.status != "RUNNING":  # cancelled: its findings must not appear in the dataset
            raise AppError("INVALID_STATE_TRANSITION", "The question was cancelled during the scan.")
        questions.store_result(question, Result(table, False, 0))
        anomalies.store(db, db.get_one(AnomalyRun, run_id), everything, full=False)
        question.anomaly_run_id = run_id
        question.chart_spec_json, question.chart_source = dumps(chart), "RULES" if chart["type"] != "none" else "NONE"
        question.assumptions_json = dumps(assumptions)
    return {"answer_text": text, "answer_source": "TEMPLATE"}


def _store_outcome(question_id: int, outcome: Outcome, settings: RuntimeSettings) -> tuple[dict[str, Any], dict[str, Any]]:
    """Returns the `result.ready` event and the facts for the summary."""
    if outcome.result is None or outcome.final is None or outcome.answer is None:
        raise RuntimeError("a result outcome without its result")
    table = results.storable(outcome.result.table)
    shown = _present(table, outcome.result.truncated, outcome.answer.chart, outcome.final.sql)  # takes time, so not while others wait to write
    with write_session() as db:
        question = questions.still_there(db, question_id)
        questions.store_result(question, outcome.result)
        question.final_attempt_id = questions.save_attempt(db, question_id, outcome.final)
        question.assumptions_json = dumps(outcome.answer.assumptions)
        shown.put(question)
        return {"columns": results.columns(table), "row_count": table.num_rows, "truncated": outcome.result.truncated,
                "rows": results.rows(table, 0, settings.display_rows), "chart": shown.chart,
                "assumptions": outcome.answer.assumptions, "sql": outcome.final.sql}, shown.facts


def pin_title(db: Session, question: Question) -> str:
    """Title of a pin unless the user gives another. After an edit the question may no longer describe the result."""
    attempt = db.get(SqlAttempt, question.final_attempt_id) if question.final_attempt_id else None
    words = "Edited query" if attempt and attempt.origin == "USER_EDIT" else question.text
    return str((loads(question.chart_spec_json, {}) or {}).get("title") or words)[:120]


@dataclass
class Shown:
    chart: dict[str, Any]
    chart_source: str
    facts: dict[str, Any]

    def put(self, question: Question) -> None:
        question.chart_spec_json, question.chart_source, question.computed_facts_json = dumps(self.chart), self.chart_source, dumps(self.facts)


def _present(table: pa.Table, truncated: bool, proposal: dict[str, Any] | None, sql: str | None) -> Shown:
    """Choose the chart and compute the facts for a result."""
    chart, source = charts.choose(table, proposal, truncated)
    return Shown(chart, source, facts.compute(table, truncated, picked(sql)))


def change_chart(db: Session, question: Question, kind: str, x: str | None, y: list[str], series: str | None) -> None:
    """The user's choice, accepted only if it fits the stored result."""
    if not question.result_path:
        raise AppError("INVALID_STATE_TRANSITION", "This question has no result to draw.")
    try:
        shape = charts.classify(questions.stored_result(question))
        chart = charts.mark_truncated(charts.build(shape, kind, x=x, y=y, series=series), shape.rows, bool(question.result_truncated))
    except charts.InvalidChart as exc:
        raise AppError("INVALID_CHART_SPEC", str(exc)) from exc
    question.chart_spec_json, question.chart_source = dumps(chart), "USER"
    db.flush()


def _finish(question_id: int, started: float, timings: dict[str, int] | None = None, **values: Any) -> None:
    """Move a running question to its final state. Does nothing if it already has one."""
    with write_session() as db:
        question = db.get(Question, question_id)
        if question is None or question.status != "RUNNING":
            return
        for key, value in values.items():
            setattr(question, key, value)
        question.timings_json = dumps({**(timings or {}), "total_ms": round((time.perf_counter() - started) * 1000)})
        question.finished_at = now()


def _describe(question_id: int, started: float, tables: list[DatasetTable]) -> None:
    """Answered from the stored profile: no SQL and no model."""
    columns = [(t, c) for t in tables for c in t.active_columns]
    table = pa.table({
        "table_name": pa.array([t.table_name for t, _ in columns], pa.string()),
        "column_name": pa.array([c.column_name for _, c in columns], pa.string()),
        "type": pa.array([c.data_type.lower() for _, c in columns], pa.string()),
        "role": pa.array([c.semantic_role.lower() for _, c in columns], pa.string()),
        "distinct_values": pa.array([c.distinct_count for _, c in columns], pa.int64()),
        "empty_values": pa.array([c.null_count for _, c in columns], pa.int64()),
        "lowest": pa.array([c.min_value for _, c in columns], pa.string()),
        "highest": pa.array([c.max_value for _, c in columns], pa.string()),
    })
    parts = [f"{t.table_name} has {t.row_count:,} rows and {len(t.active_columns)} columns" for t in tables]
    text = f"This dataset has {len(tables)} {'table' if len(tables) == 1 else 'tables'}: {'; '.join(parts)}."
    with write_session() as db:
        questions.store_result(questions.still_there(db, question_id), Result(table, False, 0))
    _finish(question_id, started, status="ANSWERED", intent="DESCRIBE", answer_text=text, answer_source="TEMPLATE")


def run_edited_sql(question_id: int, sql: str) -> None:
    """The user's SQL takes the same path as the model's: guard, record, read-only engine."""
    with read_session() as db:
        question = db.get(Question, question_id)
        dataset = db.get(Dataset, question.dataset_id) if question else None
        if question is None or dataset is None or dataset.status != "READY":
            raise AppError("DATASET_NOT_READY", "This dataset is not ready.")
        if question.status == "RUNNING":
            raise AppError("QUESTION_IN_PROGRESS", "This question is still being answered.")
        settings = settings_service.load(db)
        schema, path = schema_context.engine_schema(dataset.tables), datasets.engine_file(dataset)
    started = time.perf_counter()
    attempt = Attempt(0, "USER_EDIT", sql=sql)
    result = guarded_run(question_id, attempt, schema, path, settings)
    shown = _present(results.storable(result.table), result.truncated, None, sql)
    computed = shown.facts
    with write_session() as db:
        question = questions.still_there(db, question_id)
        old_title = pin_title(db, question)
        questions.store_result(question, result)
        shown.put(question)
        question.final_attempt_id = questions.save_attempt(db, question_id, attempt)
        # A pin follows its answer. A title that came from the old result would now be wrong; the user's own stays.
        db.execute(update(Pin).where(Pin.question_id == question_id, Pin.title == old_title).values(title=pin_title(db, question)))
        question.answer_text, question.answer_source = templates.answer(computed, []), "TEMPLATE"
        if result.truncated:
            question.answer_text += f" Only the first {computed['row_count']:,} rows were read."
        question.status, question.intent, question.finished_at = "ANSWERED", "QUERY", now()
        question.assumptions_json = None
        question.refusal_reason = question.clarification_question = question.clarification_options_json = None
        question.error_code = question.error_message = None
        question.timings_json = dumps({"guard_ms": attempt.guard_ms, "exec_ms": result.exec_ms,
                                       "total_ms": round((time.perf_counter() - started) * 1000)})


def guarded_run(question_id: int, attempt: Attempt, schema: dict[str, dict[str, str]], path: Any,
                settings: RuntimeSettings) -> Result:
    """Guard, then execute, recording each step. For SQL that does not come straight from the model."""
    started = time.perf_counter()
    verdict = guard.check(attempt.sql or "", schema, settings.max_result_rows, settings.max_sql_length)
    attempt.guard_ms = round((time.perf_counter() - started) * 1000)
    if verdict.safe_sql is None:
        attempt.guard_status, attempt.violations = "REJECTED", [v.as_dict() for v in verdict.violations]
        questions.record_attempt(question_id, attempt)
        raise AppError("SQL_GUARD_REJECTED", verdict.message, attempt.violations)
    attempt.guard_status, attempt.executed = "PASSED", verdict.safe_sql.text
    questions.record_attempt(question_id, attempt)
    try:
        result = engine.run(path, verdict.safe_sql, settings.max_result_rows, settings.query_timeout_seconds)
    except QueryError as exc:
        timeout = isinstance(exc, QueryTimeout)
        attempt.exec_status, attempt.error = "TIMEOUT" if timeout else "ERROR", exc.short
        questions.record_attempt(question_id, attempt)
        if timeout:
            raise AppError("QUERY_TIMEOUT", "The query took too long and was stopped. Aggregate or filter the data.") from exc
        raise AppError("SQL_EXECUTION_ERROR", exc.short) from exc
    attempt.exec_status, attempt.row_count, attempt.exec_ms = "SUCCEEDED", result.table.num_rows, result.exec_ms
    questions.record_attempt(question_id, attempt)
    return result
