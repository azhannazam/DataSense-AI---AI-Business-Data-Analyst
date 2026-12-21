"""SQLite engine and sessions.

Write sessions start with BEGIN IMMEDIATE. They therefore wait for the write lock up front (busy_timeout)
instead of failing with SQLITE_BUSY when a read transaction is upgraded, and reads made inside them
(such as the previous audit hash) cannot become stale.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_config


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def is_busy(exc: Exception) -> bool:
    return isinstance(exc, OperationalError) and "locked" in str(exc.orig)


def make_engine(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 15},
                           pool_size=20, max_overflow=100)  # connections are cheap; a full pool would stall every request

    @event.listens_for(engine, "connect")
    def _connect(dbapi, _record):  # type: ignore[no-untyped-def]
        dbapi.isolation_level = None  # SQLAlchemy's begin event below controls transactions
        for pragma in ("journal_mode=WAL", "foreign_keys=ON", "busy_timeout=15000", "synchronous=NORMAL"):
            dbapi.execute(f"PRAGMA {pragma}")

    @event.listens_for(engine, "begin")
    def _begin(conn):  # type: ignore[no-untyped-def]
        if not conn.get_execution_options().get("immediate"):
            conn.exec_driver_sql("BEGIN")
            return
        for pause in (0.1, 0.3, 0.9, None):  # section 11.2: a busy database is tried again before giving up
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                return
            except OperationalError as exc:
                if pause is None or not is_busy(exc):
                    raise
                time.sleep(pause)

    return engine


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_config().db_path)


def migrate() -> None:
    backend = Path(__file__).resolve().parents[1]
    cfg = AlembicConfig(str(backend / "alembic.ini"))
    cfg.attributes["engine"] = get_engine()
    command.upgrade(cfg, "head")


def new_session(write: bool) -> Session:
    engine = get_engine().execution_options(immediate=True) if write else get_engine()
    return Session(engine, expire_on_commit=False)


@contextmanager
def read_session() -> Iterator[Session]:
    with new_session(write=False) as session:
        yield session


@contextmanager
def write_session() -> Iterator[Session]:
    """A short write transaction, committed on success. Never hold one across slow work."""
    with new_session(write=True) as session:
        yield session
        session.commit()


def get_db(request: Request) -> Iterator[Session]:
    with new_session(write=request.method not in ("GET", "HEAD")) as session:
        yield session
