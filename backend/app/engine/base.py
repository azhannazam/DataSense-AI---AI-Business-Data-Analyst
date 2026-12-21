"""Engine boundary. `SafeSQL` is the only thing the question path can execute, and only the guard makes it."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import pyarrow as pa

_GUARD_KEY = object()


class SafeSQL:
    """SQL that passed the guard. Constructing one anywhere else raises."""

    __slots__ = ("text",)

    def __init__(self, text: str, key: object):
        if key is not _GUARD_KEY:
            raise TypeError("SafeSQL can only be created by the SQL guard")
        self.text = text


class QueryError(Exception):
    """A sanitised engine error: short, and without file paths."""

    def __init__(self, short: str):
        super().__init__(short)
        self.short = short


class QueryTimeout(QueryError):
    def __init__(self) -> None:
        super().__init__("The query was stopped because it took too long.")


class QueryCancelled(QueryError):
    def __init__(self) -> None:
        super().__init__("The query was cancelled.")


@dataclass
class Result:
    table: pa.Table
    truncated: bool
    exec_ms: int


class QueryEngine(Protocol):
    def run(self, path: Path, sql: SafeSQL, max_rows: int, timeout: float) -> Result: ...

    def internal(self, path: Path, sql: str, params: list[Any] | None = None, timeout: float = 60) -> pa.Table: ...
