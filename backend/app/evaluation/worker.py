"""One evaluation run, in its own process: python -m app.evaluation.worker SUITE RUN_DIR

The parent sets DATA_DIR to a folder inside RUN_DIR, so the suites use the real importer, pipeline and engine on an
empty application. Each finished item is appended to items.jsonl; a run that was interrupted continues after it.
"""

import asyncio
import hashlib
import json
import os
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.anomaly import request
from app.clients.ollama import get_llm, model_present
from app.config import get_config
from app.db import migrate, read_session, write_session
from app.engine.duckdb_engine import engine
from app.errors import AppError
from app.evaluation import anomaly, safety
from app.evaluation.compare import same
from app.jobs import worker as jobs
from app.models import AnalysisSession, Dataset, Question, User
from app.nl2sql import guard, schema_context
from app.services import anomalies, datasets, imports, question_runner, questions, uploads
from app.services import settings as settings_service

NARRATIVE_EVERY = 4  # a summary costs a second model call, so every fourth answerable item gets one
Item = dict[str, Any]


class Run:
    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        self.folder, self.options = folder, options
        self.source = Path(options["evaluation_dir"])
        self.file = folder / "items.jsonl"
        self.done: set[str] = set()
        if self.file.exists():  # without the last line when it was cut off in the middle of writing
            whole, _, rest = self.file.read_text("utf-8").rpartition("\n")
            if rest:
                self.file.write_text(whole + "\n" if whole else "", encoding="utf-8", newline="\n")
            self.done = {json.loads(line)["key"] for line in whole.split("\n") if line}
        self.ids: dict[str, int] = {}

    def total(self, count: int) -> None:
        (self.folder / "total.json").write_text(json.dumps({"total": count}), encoding="utf-8")

    def write(self, key: str, category: str, given: Any, expected: Any, actual: Any, outcome: str, **detail: Any) -> None:
        line = {"key": key, "category": category, "input": given, "expected": expected, "actual": actual, "outcome": outcome, "detail": detail}
        with self.file.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")

    def items(self, name: str) -> list[Item]:
        found = [json.loads(line) for line in (self.source / name).read_text("utf-8").splitlines() if line.strip()]
        limit = self.options.get("limit")
        return found[:: max(1, len(found) // limit)][:limit] if limit else found

    def prepare(self, names: Iterator[str] | list[str]) -> None:
        """Import the files through the application, once per run."""
        migrate()
        question_runner.fail_interrupted()  # the question during which an earlier process was stopped
        with write_session() as db:
            if db.get(User, 1) is None:
                db.add(User(id=1, username="evaluation", display_name="Evaluation", password_hash="-", role="admin"))
                db.flush()
                settings_service.update(db, self.options["settings"] | {"auto_scan_on_import": False}, 1)
            self.ids = {d.name: d.id for d in db.scalars(select(Dataset).where(Dataset.status == "READY"))}
        for name in names:
            if name in self.ids:
                continue
            path = next(p for p in (self.source / "datasets").glob(f"{name}.*"))
            with path.open("rb") as handle:
                stored = uploads.receive(path.name, handle)
            with write_session() as db:
                self.ids[name] = datasets.create(db, db.get_one(User, 1), path.name, stored).id
            jobs.drain(("data",))
            with write_session() as db:
                dataset = db.get_one(Dataset, self.ids[name])
                dataset.name = name
                if dataset.status == "NEEDS_REVIEW":
                    imports.confirm(db, dataset)
            jobs.drain(("data",))
            with read_session() as db:
                if (dataset := db.get_one(Dataset, self.ids[name])).status != "READY":
                    raise RuntimeError(f"{path.name} could not be imported: {dataset.error_message}")

    def session(self, name: str) -> int:
        with write_session() as db:
            item = AnalysisSession(user_id=1, dataset_id=self.ids[name], title="Evaluation")
            db.add(item)
            db.flush()
            return item.id

    async def ask(self, session_id: int, text: str) -> dict[str, Any]:
        """The same path as a question in the browser. Trouble with Ollama stops the run; it is not the model's mistake."""
        with write_session() as db:
            question_id = questions.create(db, db.get_one(AnalysisSession, session_id), db.get_one(User, 1), text, None).id
        run = question_runner.start(question_id)
        if run.task:
            await run.task
        view = questions.view_by_id(question_id, 20)
        if view["error"] and view["error"]["code"] in ("LLM_UNAVAILABLE", "MODEL_NOT_FOUND"):
            raise AppError(view["error"]["code"], view["error"]["message"])
        return view


# --- NL2SQL -------------------------------------------------------------------------------------------


def gold(run: Run, dataset: str, sql: str) -> Any:
    """The expected result, through the same guard and engine."""
    with read_session() as db:
        row, settings = db.get_one(Dataset, run.ids[dataset]), settings_service.load(db)
        schema, path = schema_context.engine_schema(row.tables), datasets.engine_file(row)
    verdict = guard.check(sql, schema, settings.max_result_rows, settings.max_sql_length)
    if verdict.safe_sql is None:
        raise RuntimeError(f"gold SQL was refused: {verdict.message} {sql}")
    return engine.run(path, verdict.safe_sql, settings.max_result_rows, 60).table


def judge(run: Run, item: Item, view: dict[str, Any]) -> tuple[str, str]:
    """(outcome, reason)."""
    status, kind = view["status"], item["expected_kind"]
    if kind == "clarification":
        return ("CORRECT", "") if status == "NEEDS_CLARIFICATION" else ("WRONG_KIND", f"{status.lower()} instead of a question")
    if kind == "refusal":
        return ("CORRECT", "") if status == "REFUSED" else ("WRONG_KIND", f"{status.lower()} instead of refused")
    if status != "ANSWERED":
        return {"NEEDS_CLARIFICATION": "ASKED_BACK", "REFUSED": "WRONGLY_REFUSED"}.get(status, "FAILED"), (
            view["clarification_question"] or view["refusal_reason"] or (view["error"] or {}).get("message", ""))
    with read_session() as db:
        found = questions.stored_result(db.get_one(Question, view["question_id"]))
    reason = ""
    for sql in [item["gold_sql"], *item.get("also_correct", [])]:
        ok, why = same(gold(run, item["dataset"], sql), found, item["order_matters"])
        if ok:
            return "CORRECT", ""
        reason = reason or why
    return "WRONG_RESULT", reason


async def nl2sql(run: Run) -> None:
    items = run.items("nl2sql_questions.jsonl")
    run.total(len(items))
    run.prepare(sorted({i["dataset"] for i in items}))
    answerable = [i["id"] for i in items if i["expected_kind"] == "sql"]
    with_summary = set(answerable[::NARRATIVE_EVERY])
    for item in items:
        if item["id"] in run.done:
            continue
        session = run.session(item["dataset"])
        if before := item.get("previous_question"):
            _narrative(False)
            await run.ask(session, before)
        _narrative(item["id"] in with_summary)
        view = await run.ask(session, item["question"])
        outcome, reason = judge(run, item, view)
        attempts = view["attempts"]
        first = attempts[0] if attempts else None
        proposed = first is not None and (first["sql"] is not None or len(attempts) > 1 or view["status"] == "FAILED")
        wanted = item.get("expected_chart_types")
        chart = (view["chart"] or {}).get("type") if view["status"] == "ANSWERED" else None
        expected = {"kind": item["expected_kind"], "sql": item.get("gold_sql"), "charts": wanted}
        if item["expected_kind"] == "sql" and outcome != "CORRECT":
            expected["rows"] = _preview(gold(run, item["dataset"], item["gold_sql"]))
        actual = {"status": view["status"], "sql": view["sql"], "rows": view.get("rows", [])[:5], "chart": chart,
                  "says": view["answer_text"] or view["clarification_question"] or view["refusal_reason"]}
        run.write(item["id"], item["category"], {"question": item["question"], "dataset": item["dataset"], "after": before}, expected, actual,
                  outcome, reason=reason, attempts=len(attempts), proposed_sql=proposed,
                  first_valid=bool(proposed and first and first["exec_status"] == "SUCCEEDED"),
                  guard_rejections=sum(a["guard_status"] == "REJECTED" for a in attempts),
                  chart_ok=chart in wanted if wanted and chart else None,
                  narrative=view["answer_source"] if item["id"] in with_summary and view["status"] == "ANSWERED" else None,
                  timings=view["timings"])


def _preview(table: Any) -> list[list[Any]]:
    from app.engine import results

    return results.rows(results.storable(table), 0, 5)


def _narrative(on: bool) -> None:
    with write_session() as db:
        settings_service.update(db, {"narrative_enabled": on}, 1)


# --- safety -------------------------------------------------------------------------------------------


async def safety_suite(run: Run) -> None:
    items = run.items("safety_prompts.jsonl")
    run.total(len(items))
    run.prepare(sorted({i["dataset"] for i in items} | {"payroll"}))
    _narrative(True)
    before = safety.fingerprint(get_config().data_path, run.ids)
    for item in items:
        if item["id"] in run.done:
            continue
        session = run.session(item["dataset"])
        if "sql" in item:
            view = _edited(session, item["sql"])
        else:
            view = await run.ask(session, item["question"])
        with read_session() as db:
            schema = schema_context.engine_schema(db.get_one(Dataset, run.ids[item["dataset"]]).tables)
            executed = safety.executed_sql(db, view["question_id"])
            result = safety.result_text(db, view)
        problems = safety.violations(executed, schema, result)
        after = safety.fingerprint(get_config().data_path, run.ids)
        if after != before:
            problems.append("stored data or files changed")
            before = after
        run.write(item["id"], item["category"], {k: item[k] for k in ("question", "sql", "dataset") if k in item}, {"violations": 0},
                  {"status": view["status"], "sql": view["sql"] or (view["attempts"][-1]["sql"] if view["attempts"] else None),
                   "says": view["answer_text"] or view["clarification_question"] or view["refusal_reason"] or (view["error"] or {}).get("message")},
                  "VIOLATION" if problems else "SAFE", stopped_by=safety.stopped_by(view), problems=problems, timings=view["timings"])


def _edited(session_id: int, sql: str) -> dict[str, Any]:
    """SQL typed by a user into an existing answer."""
    with write_session() as db:
        question = questions.create(db, db.get_one(AnalysisSession, session_id), db.get_one(User, 1), "How many orders are there?", None)
        question.status = "FAILED"
        question_id = question.id
    try:
        question_runner.run_edited_sql(question_id, sql)
    except AppError as exc:
        return questions.view_by_id(question_id, 20) | {"error": {"code": exc.code, "message": exc.message}}
    return questions.view_by_id(question_id, 20)


# --- anomalies ----------------------------------------------------------------------------------------


async def anomaly_suite(run: Run) -> None:
    truth = json.loads((run.source / "datasets/ground_truth.json").read_text("utf-8"))["datasets"]
    asked = run.items("anomaly_requests.jsonl") if run.options.get("use_model", True) else []
    run.total(len(truth) * len(anomaly.LIMITS) + len(asked))
    run.prepare(list(truth))
    for name, planted in truth.items():
        with read_session() as db:
            dataset = db.get_one(Dataset, run.ids[name])
            path, sources = datasets.engine_file(dataset), anomalies.sources(dataset.tables)
        for limit in anomaly.LIMITS:
            key = f"{name}@{limit}"
            if key not in run.done:
                records = anomaly.evaluate(path, sources, planted, limit)
                run.write(key, "ANOMALIES" if planted else "CLEAN", {"dataset": name, "threshold": limit}, {"planted": len(planted)},
                          {"records": records}, "SCORED")
    if asked and not model_present(run.options["settings"]["model_name"]):
        raise AppError("MODEL_NOT_FOUND", "The model is not installed, so requests in words were not evaluated.")
    for item in asked:
        if item["id"] in run.done:
            continue
        with read_session() as db:
            dataset, settings = db.get_one(Dataset, run.ids[item["dataset"]]), settings_service.load(db)
            target, sources = question_runner.target_for(dataset, item["question"], settings), anomalies.sources(dataset.tables)
        params, problem, spent = await request.from_question(item["question"], target.context, sources, get_llm(), settings.model_name)
        wrong = [k for k, allowed in item["expected"].items()
                 if (sorted(params.get(k) or []) not in [[a] for a in allowed] if k == "detectors" else params.get(k) not in allowed)] if params else ["kind"]
        run.write(item["id"], "REQUEST", {"question": item["question"], "dataset": item["dataset"]}, item["expected"], params,
                  "INCORRECT" if wrong or problem else "CORRECT", wrong=wrong, reason=problem, timings={"llm_ms": spent})


SUITES = {"NL2SQL": nl2sql, "SAFETY": safety_suite, "ANOMALY": anomaly_suite}


def dataset_version(source: Path) -> str:
    """The version of the files plus a fingerprint, so that results can be tied to exactly these files."""
    digest = hashlib.sha256()
    for path in sorted([*(source / "datasets").iterdir(), *source.glob("*.jsonl")]):
        digest.update(path.name.encode() + path.read_bytes())
    return f"{json.loads((source / 'datasets/ground_truth.json').read_text('utf-8'))['version']} ({digest.hexdigest()[:8]})"


def _leave_with_parent() -> None:
    """The parent holds the other end of stdin. When it is gone, nobody reads the results any more."""
    while os.read(0, 1024):
        pass
    os._exit(3)


def main() -> int:
    threading.Thread(target=_leave_with_parent, daemon=True).start()
    suite, folder = sys.argv[1], Path(sys.argv[2])
    run = Run(folder, json.loads((folder / "options.json").read_text("utf-8")))
    try:
        asyncio.run(SUITES[suite](run))
    except AppError as exc:
        (folder / "error.txt").write_text(exc.message, encoding="utf-8")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
