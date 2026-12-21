"""python evaluation/run_nl2sql.py [--limit N] [--resume RUN_ID]

Runs a suite, stores it in the application's database (DATA_DIR) and writes it to evaluation/results.
"""

import argparse
import sys

from app.config import ROOT
from app.db import migrate, read_session, write_session
from app.errors import AppError
from app.models import EvalRun
from app.services import audit, evaluation


def main(suite: str) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="only this many items, spread over the suite")
    parser.add_argument("--resume", type=int, metavar="RUN_ID", help="continue an interrupted run")
    args = parser.parse_args()
    migrate()
    try:
        with write_session() as db:
            if args.resume:
                run = db.get(EvalRun, args.resume)
                if run is None or run.suite != suite or run.status == "SUCCEEDED":
                    sys.exit("There is no such unfinished run.")
                run.status, run.metrics_json, run.finished_at = "RUNNING", None, None
            else:
                run = evaluation.start(db, suite, args.limit)
            run_id = run.id
            audit.record(db, "EVALUATION_STARTED", "evaluation", run_id, detail={"suite": suite, "command_line": True})
        print(f"run {run_id} started; continue it after an interruption with --resume {run_id}", flush=True)
        evaluation.run_job({"eval_run_id": run_id})
    except AppError as exc:
        if "run_id" in locals():
            evaluation.failed({"eval_run_id": run_id}, exc)
        sys.exit(exc.message)
    with read_session() as db:
        status = db.get_one(EvalRun, run_id).status
    if status != "SUCCEEDED":
        sys.exit("The run was cancelled.")
    print(status, evaluation.publish(run_id, ROOT / "evaluation" / "results"))
