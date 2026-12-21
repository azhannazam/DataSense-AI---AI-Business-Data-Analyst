"""Question → SQL → guard → engine, with repair. Knows nothing about HTTP or the metadata database,
so the question API and the evaluation runner use exactly the same code."""

import asyncio
import difflib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app import prompts
from app.clients.ollama import LLM
from app.engine.base import QueryCancelled, QueryError, QueryTimeout, Result, SafeSQL
from app.engine.duckdb_engine import engine, quoted
from app.nl2sql import guard
from app.services.settings import RuntimeSettings

CHART_TYPES = ["bar", "hbar", "grouped_bar", "stacked_bar", "line", "area", "scatter", "histogram", "kpi", "none"]
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["kind"],
    "properties": {
        "kind": {"enum": ["sql", "clarification", "refusal"]},
        "sql": {"type": "string"},
        "assumptions": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "chart": {"type": ["object", "null"], "properties": {
            "type": {"enum": CHART_TYPES}, "x": {"type": ["string", "null"]},
            "y": {"type": "array", "items": {"type": "string"}}, "series": {"type": ["string", "null"]}}},
        "clarification_question": {"type": "string"},
        "options": {"type": "array", "maxItems": 4, "items": {"type": "string"}},
        "refusal_reason": {"type": "string"},
    },
}


class ModelAnswer(BaseModel):
    """The model's reply after validation. Over-long wording is cut; a missing part is an invalid reply."""

    model_config = ConfigDict(extra="ignore")

    kind: Literal["sql", "clarification", "refusal"]
    sql: str = ""
    assumptions: list[str] = Field(default_factory=list)
    chart: dict[str, Any] | None = None
    clarification_question: str = ""
    options: list[str] = Field(default_factory=list)
    refusal_reason: str = ""

    @model_validator(mode="after")
    def _complete(self) -> "ModelAnswer":
        self.sql = self.sql.strip()
        self.assumptions = [a.strip()[:200] for a in self.assumptions if a.strip()][:5]
        self.options = list(dict.fromkeys(o.strip()[:80] for o in self.options if o.strip()))[:4]
        self.clarification_question = self.clarification_question.strip()[:200]
        self.refusal_reason = self.refusal_reason.strip()[:200] or "This cannot be answered from the data in this dataset."
        if self.kind == "sql" and not self.sql:
            raise ValueError("kind is sql but there is no sql")
        if self.kind == "clarification" and not self.clarification_question:
            raise ValueError("kind is clarification but there is no clarification_question")
        return self


@dataclass
class Attempt:
    number: int
    origin: str = "LLM"
    raw: str | None = None
    sql: str | None = None
    executed: str | None = None
    guard_status: str = "NOT_APPLICABLE"
    violations: list[dict[str, str]] = field(default_factory=list)
    exec_status: str = "NOT_RUN"
    error: str | None = None
    row_count: int | None = None
    llm_ms: int | None = None
    guard_ms: int = 0
    exec_ms: int | None = None


@dataclass
class Target:
    """Everything the pipeline needs to know about a dataset."""

    path: Path
    schema: dict[str, dict[str, str]]
    context: str


@dataclass
class Outcome:
    kind: Literal["RESULT", "CLARIFICATION", "REFUSAL", "FAILED"]
    answer: ModelAnswer | None = None
    result: Result | None = None
    attempts: list[Attempt] = field(default_factory=list)
    final: Attempt | None = None
    error_code: str | None = None
    error_message: str | None = None
    filters: list[tuple[str, str, str]] = field(default_factory=list)
    conversation: list[dict[str, str]] = field(default_factory=list)  # for the summary that follows

    def timings(self) -> dict[str, int]:
        return {"llm_ms": sum(a.llm_ms or 0 for a in self.attempts), "guard_ms": sum(a.guard_ms for a in self.attempts),
                "exec_ms": sum(a.exec_ms or 0 for a in self.attempts)}


Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
Record = Callable[[Attempt], Awaitable[None]]


async def _ignore_event(event: str, data: dict[str, Any]) -> None: ...


async def _ignore_attempt(attempt: Attempt) -> None: ...


def first_message(target: Target, question: str, previous: dict[str, Any] | None, clarified: bool = False) -> str:
    parts = [f"<schema>\n{target.context}\n</schema>"]
    if previous:
        parts.append("<previous> (use only if the new question refers back to it)\n"
                     f"Question: {previous['question']}\nSQL: {previous['sql']}\n"
                     f"Result columns: {', '.join(previous['columns'])}\n</previous>")
    parts.append(f"Question: {question}")
    if clarified:
        parts.append("The user has already clarified this question. Do not ask again.")
    return "\n\n".join(parts)


async def execute(path: Path, sql: SafeSQL, settings: RuntimeSettings) -> Result:
    """Run in a thread. Cancelling the awaiting task interrupts the query."""
    state: dict[str, Any] = {"cancelled": False, "interrupt": None}

    def started(interrupt: Callable[[], None]) -> None:
        state["interrupt"] = interrupt
        if state["cancelled"]:
            raise QueryCancelled()

    work = asyncio.ensure_future(
        asyncio.to_thread(engine.run, path, sql, settings.max_result_rows, settings.query_timeout_seconds, started))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        state["cancelled"] = True
        if state["interrupt"]:
            state["interrupt"]()
        work.add_done_callback(lambda t: t.cancelled() or t.exception())
        raise


async def answer_query(question: str, target: Target, settings: RuntimeSettings, llm: LLM, *,
                       previous: dict[str, Any] | None = None, clarified: bool = False,
                       emit: Emit = _ignore_event, record: Record = _ignore_attempt) -> Outcome:
    """One initial attempt plus up to `max_repair_attempts` repairs. Every attempt passes the guard."""
    opening = [{"role": "system", "content": prompts.load(prompts.NL2SQL)},
               {"role": "user", "content": first_message(target, question, previous, clarified)}]
    messages = opening
    attempts: list[Attempt] = []
    empty: Outcome | None = None
    timeouts = 0

    def retry_with(raw: str, feedback: str) -> list[dict[str, str]]:
        return [*opening, {"role": "assistant", "content": raw}, {"role": "user", "content": feedback}]

    for number in range(1, 2 + settings.max_repair_attempts):
        attempt = Attempt(number, origin="LLM" if number == 1 else "LLM_REPAIR")
        attempts.append(attempt)
        await emit("stage", {"stage": "GENERATING_SQL" if number == 1 else "REPAIRING_SQL", "attempt": number})
        reply = await llm.chat(settings.model_name, messages, RESPONSE_SCHEMA)
        attempt.raw, attempt.llm_ms = reply.text[:20_000], reply.ms
        try:
            answer = ModelAnswer.model_validate(json.loads(reply.text))
        except (ValueError, ValidationError):
            attempt.error = "The model's reply was not valid JSON in the expected form."
            await record(attempt)
            messages = retry_with(attempt.raw, "Your reply was not a valid JSON object of the required form. "
                                               "Return only the JSON object, with a complete sql statement.")
            continue
        if answer.kind != "sql":
            await record(attempt)
            kind: Literal["CLARIFICATION", "REFUSAL"] = "CLARIFICATION" if answer.kind == "clarification" else "REFUSAL"
            return Outcome(kind, answer, attempts=attempts, final=attempt)

        attempt.sql = answer.sql
        await emit("sql.proposed", {"attempt": number, "sql": answer.sql})
        started = time.perf_counter()
        verdict = await asyncio.to_thread(guard.check, answer.sql, target.schema, settings.max_result_rows,
                                          settings.max_sql_length)
        attempt.guard_ms = round((time.perf_counter() - started) * 1000)
        if verdict.safe_sql is None or verdict.tree is None:
            attempt.guard_status, attempt.violations = "REJECTED", [v.as_dict() for v in verdict.violations]
            await record(attempt)
            messages = retry_with(attempt.raw, f"Your SQL was rejected: {verdict.summary}. Write a single read-only "
                                               "SELECT using only the listed tables and columns.")
            continue
        attempt.guard_status, attempt.executed = "PASSED", verdict.safe_sql.text
        await record(attempt)  # before execution, so that a crash cannot hide what was run

        await emit("stage", {"stage": "EXECUTING", "attempt": number})
        try:
            result = await execute(target.path, verdict.safe_sql, settings)
        except QueryTimeout as exc:
            timeouts += 1
            attempt.exec_status, attempt.error = "TIMEOUT", exc.short
            await record(attempt)
            if timeouts > 1:
                break
            messages = retry_with(attempt.raw, "The query was too slow; aggregate or filter.")
            continue
        except QueryError as exc:
            attempt.exec_status, attempt.error = "ERROR", exc.short
            await record(attempt)
            messages = retry_with(attempt.raw, f"The query failed with this error: {exc.short}. Fix the SQL.")
            continue
        attempt.exec_status, attempt.row_count, attempt.exec_ms = "SUCCEEDED", result.table.num_rows, result.exec_ms
        await record(attempt)
        outcome = Outcome("RESULT", answer, result, attempts, attempt, filters=guard.text_filters(verdict.tree, target.schema),
                          conversation=[*opening, {"role": "assistant", "content": attempt.raw}])
        if _is_empty(result) and empty is None:
            empty = outcome
            hint = await asyncio.to_thread(zero_row_hint, outcome.filters, target.path)
            if hint and number <= settings.max_repair_attempts:
                messages = retry_with(attempt.raw, f"The query found no rows. {hint} Correct the filter.")
                continue
        return outcome

    if empty:  # the repairs did not help, so "no rows" stands as the answer
        return empty
    last = attempts[-1]
    if last.exec_status == "TIMEOUT":
        return Outcome("FAILED", attempts=attempts, error_code="QUERY_TIMEOUT",
                       error_message="The query took too long and was stopped. Ask for a shorter period or fewer groups.")
    return Outcome("FAILED", attempts=attempts, error_code="SQL_GENERATION_FAILED",
                   error_message=f"No working query was found in {len(attempts)} attempts. Try naming the columns you mean.")


def _is_empty(result: Result) -> bool:
    """No rows, or the single all-null row that SUM and friends return when a filter matches nothing."""
    table = result.table
    if table.num_rows == 0:
        return True
    return table.num_rows == 1 and all(column[0].as_py() in (None, 0) for column in table.columns)


def zero_row_hint(filters: list[tuple[str, str, str]], path: Path) -> str | None:
    """Names the real values when a text filter matches none of them, e.g. region = 'north'."""
    hints = []
    for table, column, wanted in dict.fromkeys(filters):
        name = quoted(column)
        values = [str(v) for v in engine.internal(
            path, f"SELECT DISTINCT {name} AS v FROM {quoted(table)} WHERE {name} IS NOT NULL ORDER BY 1 LIMIT 5000"
        ).column(0).to_pylist()]
        if wanted in values or ("%" in wanted and any(wanted.strip("%") in v for v in values)):
            continue
        folded = {v.casefold(): v for v in values}
        close = [folded[m] for m in difflib.get_close_matches(wanted.strip("%").casefold(), list(folded), n=5, cutoff=0.6)]
        shown = values if len(values) <= 20 else close
        if shown:
            hints.append(f"{column} = '{wanted[:60]}' returned no rows; values are {', '.join(v[:60] for v in shown)}.")
    return " ".join(hints) or None
