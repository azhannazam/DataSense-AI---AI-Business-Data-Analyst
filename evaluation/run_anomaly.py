"""Usage: backend/.venv/bin/python evaluation/run_anomaly.py [--limit N] [--resume RUN_ID]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.evaluation.cli import main  # noqa: E402

if __name__ == "__main__":
    main("ANOMALY")
