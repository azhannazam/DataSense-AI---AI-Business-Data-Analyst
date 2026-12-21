"""Import the files in sample-data/ for one user, through the running application's own pipeline.

Usage: python scripts/seed_demo.py [username]      (default: the first administrator)
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.db import migrate, read_session, write_session  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.models import Dataset, User  # noqa: E402
from app.services import datasets, imports, uploads  # noqa: E402


def main() -> None:
    migrate()
    with read_session() as db:
        query = select(User).where(User.role == "admin").order_by(User.id)
        if len(sys.argv) > 1:
            query = select(User).where(User.username == sys.argv[1])
        user = db.scalar(query)
    if not user:
        sys.exit("Create the administrator in the browser first.")
    ids = []
    for path in sorted((ROOT / "sample-data").iterdir()):
        if path.suffix not in (".xlsx", ".csv"):
            continue
        try:
            with path.open("rb") as handle:
                stored = uploads.receive(path.name, handle)
            with write_session() as db:
                ids.append(datasets.create(db, user, path.name, stored).id)
            print(f"uploaded {path.name}")
        except AppError as exc:
            print(f"skipped {path.name}: {exc.message}")

    # The running server's worker does the imports; here we only confirm the reviews.
    deadline = time.time() + 300
    while ids and time.time() < deadline:
        time.sleep(1)
        for dataset_id in list(ids):
            with write_session() as db:
                dataset = db.get(Dataset, dataset_id)
                if dataset is None or dataset.status in ("READY", "FAILED"):
                    print(f"{dataset.name if dataset else dataset_id}: {dataset.status if dataset else 'deleted'}")
                    ids.remove(dataset_id)
                elif dataset.status == "NEEDS_REVIEW":
                    imports.confirm(db, dataset)
    if ids:
        sys.exit("Timed out. Is the backend running? Its worker performs the imports.")


if __name__ == "__main__":
    main()
