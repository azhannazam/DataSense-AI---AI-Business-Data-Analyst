"""Read-only DuckDB access with external access off, configuration locked and resources capped.

Model and user SQL runs in separate processes (`pool.py`). Only the application's own SQL runs in this one.
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from app.config import get_config
from app.engine.base import QueryError, QueryTimeout, Result, SafeSQL
from app.engine.connection import OUT_OF_MEMORY, open_readonly, sanitise
from app.engine.pool import OVERHEAD, Pool, in_bytes

_slots = threading.BoundedSemaphore(2)  # at most two of the application's own queries at once


def self_check() -> bool:
    try:
        with duckdb.connect(":memory:") as con:
            return con.execute("SELECT 42").fetchone() == (42,)
    except duckdb.Error:
        return False


@contextmanager
def _session(path: Path, timeout: float) -> Iterator[duckdb.DuckDBPyConnection]:
    cfg = get_config()
    if not _slots.acquire(timeout=timeout + 30):
        raise QueryTimeout()
    try:
        try:
            con = open_readonly(str(path), cfg.query_memory_limit, cfg.query_threads)
        except duckdb.Error as exc:
            raise QueryError("The dataset is not available.") from exc

        timer = threading.Timer(timeout, con.interrupt)
        timer.start()
        try:
            yield con
        except duckdb.InterruptException as exc:
            raise QueryTimeout() from exc
        except duckdb.OutOfMemoryException as exc:
            raise QueryError(OUT_OF_MEMORY) from exc
        except duckdb.Error as exc:
            raise QueryError(sanitise(exc)) from exc
        finally:
            timer.cancel()
            con.close()
    finally:
        _slots.release()


class DuckDBEngine:
    def __init__(self) -> None:
        self._pool = Pool(2)

    def run(self, path: Path, sql: SafeSQL, max_rows: int, timeout: float,
            on_start: Callable[[Callable[[], None]], None] | None = None) -> Result:
        if not isinstance(sql, SafeSQL):
            raise TypeError("Only SQL that passed the guard can be executed")
        started = time.perf_counter()
        cfg = get_config()
        table, truncated = self._pool.run(
            {"path": str(path), "sql": sql.text, "max_rows": max_rows, "memory": cfg.query_memory_limit,
             "threads": cfg.query_threads}, timeout, in_bytes(cfg.query_memory_limit) + OVERHEAD, on_start)
        return Result(table, truncated, round((time.perf_counter() - started) * 1000))

    def internal(self, path: Path, sql: str, params: list[Any] | None = None, timeout: float = 60) -> pa.Table:
        """Application-written SQL with bound parameters. Never pass model or user SQL here."""
        with _session(path, timeout) as con:
            return con.execute(sql, params or []).fetch_arrow_table()

    def close(self) -> None:
        """End the idle query processes."""
        self._pool.close()


engine = DuckDBEngine()


def quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'
