"""The program that runs guarded queries: `python -m app.engine.query_process`.

It is a separate process because DuckDB cannot always be interrupted: it folds constants and expands aliases
while planning, outside its own memory limit and without looking at the interrupt flag. A process can be ended.

Protocol: one JSON object per line on stdin ("run" or "cancel"). Each run is answered on stdout with a
4-byte length, a JSON header and, after a success, the result as an Arrow stream of `size` bytes.
When stdin closes, the application is gone and so is this process.
"""

import json
import os
import queue
import signal
import struct
import sys
import threading
from typing import Any, BinaryIO

import duckdb
import pyarrow as pa
import pyarrow.compute as pc

from app.engine.connection import OUT_OF_MEMORY, open_readonly, sanitise

MAX_RESULT_BYTES = 20 * 1024 * 1024
MAX_CELL = 2_000  # characters; no table, chart or sentence shows more, and a few huge texts would fill memory and disk


def _reply(out: BinaryIO, header: dict[str, Any], body: pa.Buffer | None = None) -> None:
    text = json.dumps(header | {"size": body.size if body else 0}).encode()
    out.write(struct.pack(">I", len(text)) + text)
    if body:
        out.write(body)
    out.flush()


def _shorten(table: pa.Table) -> pa.Table:
    for i, field in enumerate(table.schema):
        if pa.types.is_string(field.type) or pa.types.is_large_string(field.type):
            column = table.column(i)
            long = pc.greater(pc.utf8_length(column), MAX_CELL)
            if pc.any(long).as_py():
                cut = pc.binary_join_element_wise(pc.utf8_slice_codeunits(column, 0, MAX_CELL), pa.scalar("…", field.type), pa.scalar("", field.type))
                table = table.set_column(i, field, pc.if_else(long, cut, column))
    return table


def _run(con: duckdb.DuckDBPyConnection, request: dict[str, Any]) -> tuple[dict[str, Any], pa.Buffer]:
    table = con.execute(request["sql"]).fetch_arrow_table()
    kept = _shorten(table.slice(0, request["max_rows"]))
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, kept.schema) as writer:
        writer.write_table(kept)
    return {"truncated": table.num_rows > request["max_rows"]}, sink.getvalue()


def main() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is for the application, which then closes stdin
    out = sys.stdout.buffer
    requests: queue.Queue[dict[str, Any]] = queue.Queue()
    current: dict[str, duckdb.DuckDBPyConnection | None] = {"con": None}

    def listen() -> None:
        for line in sys.stdin.buffer:
            message = json.loads(line)
            if message["do"] == "run":
                requests.put(message)
            elif con := current["con"]:
                con.interrupt()
        os._exit(0)

    threading.Thread(target=listen, daemon=True).start()
    _reply(out, {"pid": os.getpid()})
    while True:
        request = requests.get()
        try:
            con = open_readonly(request["path"], request["memory"], request["threads"])
        except duckdb.Error:
            _reply(out, {"error": "FAILED", "short": "The dataset is not available."})
            continue
        current["con"] = con
        body = None
        try:
            header, body = _run(con, request)
            if body.size > MAX_RESULT_BYTES:
                header, body = {"error": "FAILED", "short": "The result is too large. Select fewer columns or rows."}, None
        except duckdb.InterruptException:
            header = {"error": "INTERRUPTED"}
        except (duckdb.OutOfMemoryException, MemoryError, pa.ArrowMemoryError):
            header = {"error": "FAILED", "short": OUT_OF_MEMORY}
        except Exception as exc:  # noqa: BLE001 - every request must get an answer
            header = {"error": "FAILED", "short": sanitise(exc)}
        finally:
            current["con"] = None
            con.close()
        _reply(out, header, body)


if __name__ == "__main__":
    main()
