"""Parsed tables → DuckDB file. The file is built next to the old one and swapped in only when complete."""

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa

from app.engine.duckdb_engine import quoted
from app.importer.pipeline import Table
from app.importer.profile import profile

ARROW = {"INTEGER": pa.int64(), "DECIMAL": pa.float64(), "TEXT": pa.string(), "DATE": pa.date32(),
         "DATETIME": pa.timestamp("us"), "BOOLEAN": pa.bool_()}
SQL = {"INTEGER": "BIGINT", "TEXT": "VARCHAR", "DATE": "DATE", "DATETIME": "TIMESTAMP", "BOOLEAN": "BOOLEAN"}


def sql_type(values: pd.Series, data_type: str) -> str:
    if data_type != "DECIMAL":
        return SQL[data_type]
    present = values.dropna()
    # Float noise such as 0.30000000000000004 still counts as four decimal places.
    exact = ((present - present.round(4)).abs() <= 1e-9 * present.abs().clip(lower=1)).all()
    return "DECIMAL(18,4)" if exact and (present.abs() < 1e11).all() else "DOUBLE"


def build(target: Path, tables: list[Table], progress: Callable[[float], None] = lambda _: None) -> list[dict[str, Any]]:
    """Returns the profile of every table, with `columns` keyed by SQL name."""
    temporary = target.with_suffix(".building")
    for leftover in (temporary, temporary.with_suffix(".building.wal")):
        leftover.unlink(missing_ok=True)
    out = []
    con = duckdb.connect(str(temporary))
    try:
        done, total = 0, sum(len(t.columns) for t in tables)
        for table in tables:
            arrays: dict[str, pa.Array] = {"_row_id": pa.array([i + 1 for i in table.data], pa.int64())}
            casts = ["CAST(_row_id AS BIGINT) AS _row_id"]
            profiles: dict[str, dict[str, Any]] = {}
            for column, converted in table.converted():
                values = converted.values
                arrays[column.column_name] = pa.array(values, ARROW[column.data_type], from_pandas=True)
                name = quoted(column.column_name)
                casts.append(f"CAST({name} AS {sql_type(values, column.data_type)}) AS {name}")
                profiles[column.column_name] = profile(values, column.data_type, column.column_name)
                done += 1
                progress(done / total)
            staged = pa.table(arrays)
            con.register("staged", staged)
            con.execute(f"CREATE TABLE {quoted(table.table_name)} AS SELECT {', '.join(casts)} FROM staged")
            con.execute(f"ALTER TABLE {quoted(table.table_name)} ALTER COLUMN _row_id SET NOT NULL")
            con.unregister("staged")
            out.append({"row_count": staged.num_rows, "columns": profiles})
        con.execute("CHECKPOINT")
    except BaseException:
        con.close()
        temporary.unlink(missing_ok=True)
        raise
    con.close()
    _swap(temporary, target)
    return out


def _swap(source: Path, target: Path) -> None:
    for attempt in range(20):  # Windows refuses to replace a file that a running query has open
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)
