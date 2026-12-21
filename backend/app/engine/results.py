"""Safe serialisation and persistence of query results."""

import csv
import io
import math
from collections.abc import Iterator
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq


def app_type(kind: pa.DataType) -> str:
    if pa.types.is_boolean(kind):
        return "BOOLEAN"
    if pa.types.is_integer(kind) or (pa.types.is_decimal(kind) and kind.scale == 0):
        return "INTEGER"
    if pa.types.is_floating(kind) or pa.types.is_decimal(kind):
        return "DECIMAL"
    if pa.types.is_date(kind):
        return "DATE"
    if pa.types.is_timestamp(kind):
        return "DATETIME"
    return "TEXT"


def columns(table: pa.Table) -> list[dict[str, str]]:
    return [{"name": f.name, "type": app_type(f.type)} for f in table.schema]


def cell(value: Any) -> Any:
    """Decimals become strings, dates ISO text, NaN and infinity null."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int):
        return value if abs(value) < 2**53 else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        text = format(value, "f")
        whole, _, fraction = text.partition(".")
        fraction = fraction.rstrip("0")
        return f"{whole}.{fraction.ljust(2, '0')}" if fraction else whole + (".00" if "." in text else "")
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, pa.MonthDayNano):
        return _interval(value)
    return str(value)


def _interval(value: Any) -> str:
    """`1 year 2 months 3 days 04:05:06`, with a minus sign on each negative part."""
    years, months = divmod(abs(value.months), 12)
    sign = -1 if value.months < 0 else 1
    parts = [f"{n:,} {unit}{'' if abs(n) == 1 else 's'}"
             for n, unit in ((sign * years, "year"), (sign * months, "month"), (value.days, "day")) if n]
    if value.nanoseconds or not parts:
        seconds, rest = divmod(abs(value.nanoseconds), 10**9)
        clock = f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
        fraction = f".{rest // 1000:06}".rstrip("0") if rest // 1000 else ""
        parts.append(("-" if value.nanoseconds < 0 else "") + clock + fraction)
    return " ".join(parts)


def rows(table: pa.Table, start: int = 0, count: int | None = None) -> list[list[Any]]:
    part = table.slice(start, count)
    cols = [[cell(v) for v in column.to_pylist()] for column in part.columns]
    return [list(r) for r in zip(*cols, strict=True)] if cols else []


def storable(table: pa.Table) -> pa.Table:
    """Parquet has no interval type and cannot hold duplicate names; make both safe."""
    fields: list[tuple[str, Any]] = []
    seen: dict[str, int] = {}
    for name, column in zip(table.schema.names, table.columns, strict=True):
        seen[name] = seen.get(name, 0) + 1
        unique = name if seen[name] == 1 else f"{name}_{seen[name]}"
        simple = (pa.types.is_boolean(column.type) or pa.types.is_integer(column.type) or pa.types.is_floating(column.type)
                  or pa.types.is_decimal(column.type) or pa.types.is_date(column.type)
                  or pa.types.is_timestamp(column.type) or pa.types.is_string(column.type))
        fields.append((unique, column if simple else pa.array(
            [None if v is None else cell(v) if isinstance(v, pa.MonthDayNano) else str(v) for v in column.to_pylist()], pa.string())))
    return pa.table(dict(fields))


def save(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    pq.write_table(table, temporary)
    temporary.replace(path)


def load(path: Path) -> pa.Table:
    return pq.read_table(path)


def _csv_cell(value: Any) -> Any:
    """Neutralise text a spreadsheet would run as a formula. Real numbers keep their minus sign."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def to_csv(table: pa.Table) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([_csv_cell(n) for n in table.schema.names])
    for start in range(0, max(table.num_rows, 1), 2_000):
        part = table.slice(start, 2_000)
        cols = []
        for column in part.columns:
            text = app_type(column.type) == "TEXT"
            cols.append([_csv_cell(cell(v)) if text else cell(v) for v in column.to_pylist()])
        writer.writerows(zip(*cols, strict=True))
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate()
