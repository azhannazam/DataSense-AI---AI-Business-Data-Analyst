import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.db import read_session
from app.engine.duckdb_engine import engine, quoted
from app.engine.results import rows as result_rows
from app.errors import AppError, not_found
from app.models import Dataset, DatasetColumn, DatasetTable, loads
from app.schemas import ColumnPatch, ImportOptions, TablePatch
from app.security import CurrentUser, Db, OwnedDataset, VisibleDataset, require_ready
from app.services import audit, datasets, imports

router = APIRouter(prefix="/datasets/{dataset_id}")
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.get("/import-preview")
def import_preview(dataset: OwnedDataset) -> dict:
    return imports.read_preview(dataset)


@router.put("/import-options", status_code=202)
def import_options(body: ImportOptions, dataset: OwnedDataset, user: CurrentUser, db: Db) -> dict:
    imports.change_options(db, dataset, body)
    db.commit()
    return datasets.detail(db, dataset, user)


@router.post("/confirm-import", status_code=202)
def confirm_import(dataset: OwnedDataset, user: CurrentUser, db: Db) -> dict:
    imports.confirm(db, dataset)
    audit.record(db, "IMPORT_CONFIRMED", "dataset", dataset.id, user.id)
    db.commit()
    return datasets.detail(db, dataset, user)


@router.post("/discard-import")
def discard_import(dataset: OwnedDataset, user: CurrentUser, db: Db) -> dict:
    imports.discard(db, dataset)
    db.commit()
    return datasets.detail(db, dataset, user)


@router.get("/events")
async def events(dataset: VisibleDataset, db: Db) -> StreamingResponse:
    """Progress until the dataset settles. Reconnecting simply resumes from the current state."""
    dataset_id = dataset.id
    db.close()  # the stream outlives this session: give its connection back to the pool

    def snapshot() -> dict | None:
        with read_session() as db:
            row = db.get(Dataset, dataset_id)
            if row is None or row.status == "DELETING":
                return None
            return {"status": row.status, "progress": row.progress, "error_message": row.error_message}

    async def stream() -> AsyncIterator[str]:
        last = None
        for tick in range(3600):
            state = await asyncio.to_thread(snapshot)
            if state is None:
                yield sse("deleted", {})
                return
            if state != last:
                last = state
                yield sse("status", state)
            elif tick % 30 == 0:
                yield ": keep-alive\n\n"
            if state["status"] not in imports.BUSY:
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


def column_out(c: DatasetColumn) -> dict:
    return {
        "id": c.id, "ordinal": c.ordinal, "source_name": c.source_name, "column_name": c.column_name,
        "data_type": c.data_type, "inferred_type": c.inferred_type, "type_overridden": bool(c.type_overridden),
        "semantic_role": c.semantic_role, "unit": c.unit, "description": c.description,
        "null_count": c.null_count, "distinct_count": c.distinct_count, "parse_failure_count": c.parse_failure_count,
        "min_value": c.min_value, "max_value": c.max_value, "mean": c.mean, "median": c.median, "stddev": c.stddev,
        "top_values": loads(c.top_values_json, []), "sample_values": loads(c.sample_values_json, []),
        "histogram": loads(c.histogram_json, []),
    }


@router.get("/schema")
def schema(dataset: VisibleDataset) -> dict:
    require_ready(dataset)
    return {"tables": [
        {"id": t.id, "source_name": t.source_name, "table_name": t.table_name, "description": t.description,
         "row_count": t.row_count, "column_count": t.column_count,
         "excluded_columns": [c.source_name for c in t.columns if c.is_excluded],
         "columns": [column_out(c) for c in t.active_columns]}
        for t in dataset.tables
    ]}


def _table(db: Session, dataset: Dataset, table_id: int) -> DatasetTable:
    table = db.get(DatasetTable, table_id)
    if table is None or table.dataset_id != dataset.id:
        raise not_found("Table")
    return table


@router.patch("/tables/{table_id}")
def patch_table(table_id: int, body: TablePatch, dataset: OwnedDataset, db: Db) -> dict:
    table = _table(db, dataset, table_id)
    table.description = body.description or None
    db.commit()
    return {"id": table.id, "description": table.description}


@router.patch("/columns/{column_id}")
def patch_column(column_id: int, body: ColumnPatch, dataset: OwnedDataset, db: Db) -> dict:
    column = db.get(DatasetColumn, column_id)
    if column is None or column.table_id not in {t.id for t in dataset.tables}:
        raise not_found("Column")
    changes = body.model_dump(exclude_unset=True)
    role = changes.get("semantic_role")
    if role == "MEASURE" and column.data_type not in ("INTEGER", "DECIMAL"):
        raise AppError("VALIDATION_ERROR", "Only number columns can be measures.")
    if role == "TIME" and column.data_type not in ("DATE", "DATETIME"):
        raise AppError("VALIDATION_ERROR", "Only date columns can have the time role.")
    if "description" in changes:
        column.description = changes["description"] or None
    if role:
        column.semantic_role = role
    db.commit()
    return column_out(column)


@router.get("/tables/{table_id}/rows")
def table_rows(
    table_id: int, dataset: VisibleDataset, db: Db,
    page: Annotated[int, Query(ge=1, le=10_000_000)] = 1, page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    sort: str = "_row_id", direction: Literal["asc", "desc"] = "asc",
    filter_column: str | None = None, filter_value: Annotated[str | None, Query(max_length=200)] = None,
) -> dict:
    """Data browser. Identifiers come from the stored schema; values are bound parameters."""
    require_ready(dataset)
    table = _table(db, dataset, table_id)
    names = ["_row_id"] + [c.column_name for c in table.active_columns]
    for name in (sort, filter_column or None):
        if name is not None and name not in names:
            raise AppError("VALIDATION_ERROR", f"This table has no column “{name[:60]}”.")
    where, params = "", []
    if filter_column and filter_value:
        where = f"WHERE contains(lower(CAST({quoted(filter_column)} AS VARCHAR)), lower(?))"
        params.append(filter_value)
    path = datasets.engine_file(dataset)
    source = quoted(table.table_name)
    total = engine.internal(path, f"SELECT count(*) AS n FROM {source} {where}", params).column(0)[0].as_py()
    order = f"{quoted(sort)} {'DESC' if direction == 'desc' else 'ASC'} NULLS LAST, _row_id"
    data = engine.internal(path, f"SELECT {', '.join(map(quoted, names))} FROM {source} {where} ORDER BY {order} LIMIT ? OFFSET ?",
                           [*params, page_size, (page - 1) * page_size])
    return {
        "columns": [{"name": "_row_id", "title": "Source row", "type": "INTEGER"}]
        + [{"name": c.column_name, "title": c.source_name, "type": c.data_type} for c in table.active_columns],
        "rows": result_rows(data), "total": total, "page": page, "page_size": page_size,
    }
