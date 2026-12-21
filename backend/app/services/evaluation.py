"""Starts evaluation runs, follows them and stores their results. The suites themselves are in `app.evaluation`."""

import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import prompts
from app.config import ROOT, get_config
from app.db import now, read_session, write_session
from app.errors import AppError
from app.evaluation import metrics, report
from app.jobs.worker import TransientError, enqueue
from app.models import EvalItem, EvalRun, dumps, loads
from app.services import settings as settings_service

log = logging.getLogger("datasense")
BACKEND = Path(__file__).resolve().parents[2]
MODEL_TIMEOUT = "900"  # a busy computer is not the model's mistake
_processes: dict[int, "subprocess.Popen[bytes]"] = {}
_lock = threading.Lock()
_stopping = threading.Event()


# --- starting and following -------------------------------------------------------------------------


def start(db: Session, suite: str, limit: int | None = None) -> EvalRun:
    source = get_config().evaluation_path
    if not (source / "datasets" / "ground_truth.json").exists():
        raise AppError("NOT_FOUND", "The evaluation files are not installed on this server.")
    if db.scalar(select(EvalRun.id).where(EvalRun.status == "RUNNING")):
        raise AppError("CONFLICT", "An evaluation is already running.")
    settings = settings_service.load(db)
    run = EvalRun(
        suite=suite, dataset_version=_dataset_version(), model_name=settings.model_name, status="RUNNING", git_commit=_commit(),
        prompt_version=_prompt_version(suite),
        settings_json=dumps({"settings": settings.model_dump(), "limit": limit, "hardware": hardware(),
                             "llm_mode": get_config().llm_mode, "prompt_text": _prompt_text()}))
    db.add(run)
    db.flush()
    return run


def queue(db: Session, suite: str) -> EvalRun:
    run = start(db, suite)
    enqueue(db, "RUN_EVALUATION", {"eval_run_id": run.id}, max_attempts=20)
    return run


def folder(run_id: int) -> Path:
    return get_config().data_path / "evaluation" / f"run-{run_id}"


def run_job(payload: dict[str, Any]) -> None:
    """Runs the suite in a separate process and stores each item as soon as it is finished.

    Called again after a restart, it continues after the last finished item.
    """
    run_id = payload["eval_run_id"]
    with read_session() as db:
        run = db.get(EvalRun, run_id)
        if run is None or run.status != "RUNNING":
            return
        suite, stored = run.suite, loads(run.settings_json)
        started_with = (run.dataset_version, run.prompt_version, stored["llm_mode"])
    _stopping.clear()
    cfg, place = get_config(), folder(run_id)
    if started_with != (_dataset_version(), _prompt_version(suite), cfg.llm_mode) or stored.get("prompt_text") not in (None, _prompt_text()):
        raise AppError("CONFLICT", "The questions, the prompts or the kind of model changed since this run was started. Start a new run.")
    place.mkdir(parents=True, exist_ok=True)
    (place / "error.txt").unlink(missing_ok=True)
    (place / "options.json").write_text(json.dumps(
        {"settings": stored["settings"], "limit": stored["limit"], "evaluation_dir": str(cfg.evaluation_path)}), encoding="utf-8")
    env = os.environ | {
        "DATA_DIR": str(place / "data"), "LLM_TIMEOUT_SECONDS": MODEL_TIMEOUT, "LOG_LEVEL": "ERROR", "PYTHONUTF8": "1",
        "PYTHONPATH": os.pathsep.join([str(BACKEND), *([str(ROOT)] if cfg.llm_mode == "scripted" else [])])}
    with (place / "log.txt").open("ab") as output:
        process = subprocess.Popen([sys.executable, "-m", "app.evaluation.worker", suite, str(place)], cwd=BACKEND, env=env,
                                   stdout=output, stderr=output, stdin=subprocess.PIPE)  # it stops when this pipe closes
        with _lock:
            _processes[run_id] = process
        try:
            while True:
                try:
                    process.wait(1)
                except subprocess.TimeoutExpired:
                    _ingest(run_id, place)
                    if not _wanted(run_id):  # cancelled on the page, perhaps in another process than this one
                        break
                    continue
                break
        finally:
            with _lock:
                _processes.pop(run_id, None)
            if process.poll() is None:
                process.kill()
    if not _wanted(run_id):
        process.wait()
        shutil.rmtree(place / "data", ignore_errors=True)
        return  # cancelled
    _ingest(run_id, place)
    if _stopping.is_set():
        raise TransientError("the application is shutting down")
    if process.returncode != 0:
        message = (place / "error.txt").read_text("utf-8") if (place / "error.txt").exists() else (
            "The evaluation stopped unexpectedly. Its log is in the data folder.")
        raise AppError("INTERNAL_ERROR", message)
    _finish(run_id, "SUCCEEDED")
    shutil.rmtree(place / "data", ignore_errors=True)  # imported copies; the results are in the database


def _wanted(run_id: int) -> bool:
    with read_session() as db:
        run = db.get(EvalRun, run_id)
        return run is not None and run.status == "RUNNING"


def _ingest(run_id: int, place: Path) -> None:
    source = place / "items.jsonl"
    if not source.exists():
        return
    lines = [line for line in source.read_text("utf-8").split("\n")[:-1] if line]  # the last line may be half written
    with read_session() as db:
        known = db.scalar(select(func.count()).select_from(EvalItem).where(EvalItem.eval_run_id == run_id)) or 0
    if len(lines) <= known:
        return
    with write_session() as db:
        if db.get(EvalRun, run_id) is None:
            return
        for line in lines[known:]:
            item = json.loads(line)
            db.add(EvalItem(eval_run_id=run_id, item_key=item["key"], category=item["category"], input_json=dumps(item["input"]),
                            expected_json=dumps(item["expected"]), actual_json=dumps(item["actual"]), outcome=item["outcome"],
                            detail_json=dumps(item["detail"])))


def _finish(run_id: int, status: str, error: str | None = None) -> None:
    """Metrics come from the stored items. An unfinished run gets none, so nobody mistakes them for a result."""
    with write_session() as db:
        run = db.get_one(EvalRun, run_id)
        computed = metrics.compute(run.suite, _items(db, run_id)) if status == "SUCCEEDED" else {"error": error}
        run.status, run.finished_at, run.metrics_json = status, now(), dumps(computed)


def failed(payload: dict[str, Any], error: AppError) -> None:
    with read_session() as db:
        if db.get(EvalRun, payload["eval_run_id"]) is None:
            return
    _finish(payload["eval_run_id"], "FAILED", error.message)


def cancel(run_id: int) -> None:
    _finish(run_id, "FAILED", "Cancelled.")
    with _lock:
        if process := _processes.get(run_id):
            process.terminate()


def stop_all() -> None:
    """On shutdown. The run stays RUNNING and continues after the restart."""
    _stopping.set()
    with _lock:
        for process in _processes.values():
            process.kill()


# --- reading ----------------------------------------------------------------------------------------


def _items(db: Session, run_id: int) -> list[dict[str, Any]]:
    return [{"key": i.item_key, "category": i.category, "input": loads(i.input_json), "expected": loads(i.expected_json),
             "actual": loads(i.actual_json), "outcome": i.outcome, "detail": loads(i.detail_json, {})}
            for i in db.scalars(select(EvalItem).where(EvalItem.eval_run_id == run_id).order_by(EvalItem.id))]


def view(db: Session, run: EvalRun, items: bool = False) -> dict[str, Any]:
    done = db.scalar(select(func.count()).select_from(EvalItem).where(EvalItem.eval_run_id == run.id))
    total = folder(run.id) / "total.json"
    stored = loads(run.settings_json)
    out = {"id": run.id, "suite": run.suite, "status": run.status, "dataset_version": run.dataset_version, "model_name": run.model_name,
           "prompt_version": run.prompt_version, "git_commit": run.git_commit, "hardware": stored.get("hardware"),
           "llm_mode": stored.get("llm_mode"), "limit": stored.get("limit"), "started_at": run.started_at, "finished_at": run.finished_at,
           "metrics": loads(run.metrics_json), "done": done,
           "total": json.loads(total.read_text("utf-8"))["total"] if run.status == "RUNNING" and total.exists() else done}
    return out | {"items": _items(db, run.id)} if items else out


def publish(run_id: int, target: Path) -> Path:
    """Write the results as JSON and Markdown, for the repository."""
    with read_session() as db:
        result = view(db, db.get_one(EvalRun, run_id), items=True)
    target.mkdir(parents=True, exist_ok=True)
    name = f"{result['suite'].lower()}-{result['started_at'][:16].replace(':', '').replace('T', '-')}"
    (target / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    (target / f"{name}.md").write_text(report.markdown(result), encoding="utf-8", newline="\n")
    return target / f"{name}.md"


# --- environment ------------------------------------------------------------------------------------


def _dataset_version() -> str:
    from app.evaluation.worker import dataset_version

    return dataset_version(get_config().evaluation_path)


def _prompt_version(suite: str) -> str:
    return prompts.ANOMALY_PARAMS if suite == "ANOMALY" else f"{prompts.NL2SQL}, {prompts.NARRATIVE}"


def _prompt_text() -> str:
    """A fingerprint, in case somebody edits a prompt without giving it a new version."""
    text = "".join(prompts.load(p) for p in (prompts.NL2SQL, prompts.NARRATIVE, prompts.ANOMALY_PARAMS))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5, check=False)
    except OSError:
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def hardware() -> str:
    """Type of computer only: no host or user names."""
    memory = ""
    try:
        if sys.platform == "win32":
            import ctypes

            kilobytes = ctypes.c_ulonglong()
            ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes))
            memory = f", {round(kilobytes.value / 1024**2)} GB RAM"
        else:
            memory = f", {round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1024**3)} GB RAM"
    except (OSError, ValueError, AttributeError):
        pass
    return f"{platform.processor() or platform.machine()}, {os.cpu_count()} threads{memory}, {platform.system()}"
