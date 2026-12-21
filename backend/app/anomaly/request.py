"""Parameters of a scan: checked against the dataset, whether they come from a form or from the model."""

import json
from collections.abc import Sequence
from typing import Any

from app import prompts
from app.anomaly.runner import NUMBER, STANDARD, TIME, Scan, Source
from app.clients.ollama import LLM
from app.errors import AppError

DETECTORS = [*STANDARD, "MULTIVARIATE"]
AGGREGATIONS = ["SUM", "AVG", "COUNT", "MIN", "MAX"]
GRANULARITIES = ["DAY", "WEEK", "MONTH", "AUTO"]
NEED_MEASURE = {"NUMERIC_OUTLIER", "GROUP_OUTLIER", "TIME_SERIES"}


def invalid(message: str) -> AppError:
    return AppError("INVALID_ANOMALY_PARAMS", message)


def check(values: dict[str, Any], sources: Sequence[Source], multivariate: bool = False) -> Scan:
    """A scan whose table and columns exist and have the right type. Raises with a message for people."""
    chosen = tuple(dict.fromkeys(values.get("detectors") or ()))
    if unknown := [d for d in chosen if d not in DETECTORS]:
        raise invalid(f"There is no detector called “{str(unknown[0])[:40]}”.")
    names = {k: values.get(k) or None for k in ("measure", "time_column", "group_by")}
    table = values.get("table") or None
    if table is None and any(names.values()):
        fitting = [s for s in sources if all(s.find(n) for n in names.values() if n)]
        if not fitting:
            missing = next(n for n in names.values() if n and not any(s.find(n) for s in sources) or n)
            raise invalid(f"No table has a column “{str(missing)[:60]}”.")
        if len(fitting) > 1:
            raise invalid("Several tables have these columns. Choose the table as well.")
        table = fitting[0].name
    source = next((s for s in sources if s.name == table), None)
    if table is not None and source is None:
        raise invalid(f"This dataset has no table “{str(table)[:60]}”.")
    if source is not None:
        for name in names.values():
            if name and source.find(name) is None:
                raise invalid(f"The table {source.name} has no column “{str(name)[:60]}”.")
        measure, time = source.find(names["measure"]), source.find(names["time_column"])
        if measure and measure.type not in NUMBER:
            raise invalid(f"{measure.name} is not a number column, so it cannot be checked as a measure.")
        if time and time.type not in TIME:
            raise invalid(f"{time.name} is not a date column.")
        if "TIME_SERIES" in chosen and not (time or source.time):
            raise invalid(f"The table {source.name} has no date column, so periods cannot be compared.")
    aggregation, granularity = values.get("aggregation") or None, values.get("granularity") or None
    if aggregation not in (None, *AGGREGATIONS):
        raise invalid("The aggregation must be SUM, AVG, COUNT, MIN or MAX.")
    if granularity not in (None, *GRANULARITIES):
        raise invalid("The granularity must be DAY, WEEK, MONTH or AUTO.")
    everything = (*STANDARD, "MULTIVARIATE") if multivariate else STANDARD
    return Scan(chosen or everything, table, names["measure"], aggregation, names["time_column"],  # type: ignore[arg-type]
                None if granularity == "AUTO" else granularity, names["group_by"])


def response_schema(sources: Sequence[Source]) -> dict[str, Any]:
    """Only names that exist can be generated."""
    def names(test: Any) -> dict[str, Any]:
        found = sorted({c.name for s in sources for c in s.columns if test(c)})
        return {"enum": [*found, None]} if found else {"type": "null"}

    return {
        "type": "object", "additionalProperties": False,
        "required": ["kind", "detectors", "table", "measure", "aggregation", "time_column", "granularity", "group_by"],
        "properties": {
            "kind": {"enum": ["scan", "question"]},
            "detectors": {"type": "array", "maxItems": 8, "items": {"enum": DETECTORS}},
            "table": {"enum": [*(s.name for s in sources), None]},
            "measure": names(lambda c: c.type in NUMBER), "aggregation": {"enum": [*AGGREGATIONS, None]},
            "time_column": names(lambda c: c.type in TIME), "granularity": {"enum": [*GRANULARITIES, None]},
            "group_by": names(lambda c: c.role in ("DIMENSION", "IDENTIFIER")),
            "not_applied": {"type": "string"},
        },
    }


async def from_question(question: str, context: str, sources: Sequence[Source], llm: LLM, model: str,
                        ) -> tuple[dict[str, Any] | None, str | None, int]:
    """(parameters, reason they are unusable, milliseconds). Parameters None: a plain question after all."""
    messages = [{"role": "system", "content": prompts.load(prompts.ANOMALY_PARAMS)},
                {"role": "user", "content": f"<schema>\n{context}\n</schema>\n\nQuestion: {question}"}]
    spent, problem, raw = 0, "The request could not be understood.", ""
    for attempt in range(2):
        if attempt:
            messages = [*messages[:2], {"role": "assistant", "content": raw},
                        {"role": "user", "content": f"That does not fit the schema: {problem} Return corrected JSON."}]
        reply = await llm.chat(model, messages, response_schema(sources), max_tokens=250)
        raw, spent = reply.text[:4000], spent + reply.ms
        try:
            values = json.loads(reply.text)
            if not isinstance(values, dict) or values.get("kind") not in ("scan", "question"):
                raise ValueError("no kind")
        except ValueError:
            problem = "The reply was not a JSON object of the required form."
            continue
        if values["kind"] == "question":
            return None, None, spent
        try:
            check(values, sources)
            return values, None, spent
        except AppError as exc:
            problem = exc.message
    return {}, problem, spent
