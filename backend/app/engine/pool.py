"""Query processes, with a hard limit on time and memory that does not depend on DuckDB's cooperation."""

import atexit
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
import pyarrow as pa

from app.engine.base import QueryCancelled, QueryError, QueryTimeout
from app.engine.connection import OUT_OF_MEMORY

BACKEND = Path(__file__).resolve().parents[2]
GRACE = 1.5  # seconds between asking a query to stop and ending its process
OVERHEAD = 512 * 1024 * 1024  # Python, DuckDB and the result, on top of DuckDB's own limit
CHECK_EVERY = 0.05
UNITS = {"KB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12, "KIB": 2**10, "MIB": 2**20, "GIB": 2**30, "TIB": 2**40}


def in_bytes(size: str) -> int:
    match = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]i?B)\s*", size, re.IGNORECASE)
    if not match:
        raise ValueError(f"not a memory size: {size}")
    return int(float(match[1]) * UNITS[match[2].upper()])


class QueryProcess:
    def __init__(self) -> None:
        keep = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "LD_LIBRARY_PATH")}
        self._popen = subprocess.Popen(
            [sys.executable, "-m", "app.engine.query_process"], cwd=BACKEND, env=keep,  # none of the app's secrets
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._writing = threading.Lock()
        try:  # in a Windows virtual environment the started program is only a launcher, so ask for the real one
            self._process = psutil.Process(self._read()[0]["pid"])
        except (EOFError, OSError, psutil.Error) as exc:
            self._popen.kill()
            raise QueryError("The query process could not be started.") from exc

    def _send(self, message: dict[str, Any]) -> None:
        assert self._popen.stdin
        with self._writing:
            self._popen.stdin.write(json.dumps(message).encode() + b"\n")
            self._popen.stdin.flush()

    def _exactly(self, size: int) -> bytes:
        assert self._popen.stdout
        data = self._popen.stdout.read(size)
        if len(data) < size:
            raise EOFError
        return data

    def _read(self) -> tuple[dict[str, Any], bytes]:
        header = json.loads(self._exactly(struct.unpack(">I", self._exactly(4))[0]))
        return header, self._exactly(header["size"])

    def alive(self) -> bool:
        return self._popen.poll() is None

    def kill(self) -> None:
        for process in (getattr(self, "_process", None), self._popen):
            try:
                if process:
                    process.kill()
                    process.wait(5)
            except (psutil.Error, OSError, subprocess.TimeoutExpired):
                pass
        for pipe in (self._popen.stdin, self._popen.stdout):
            try:
                if pipe:
                    pipe.close()
            except OSError:
                pass

    def run(self, request: dict[str, Any], timeout: float, memory: int, cancelled: threading.Event) -> tuple[pa.Table, bool]:
        stopped: list[QueryError] = []
        finished = threading.Event()

        def watch() -> None:
            deadline = time.monotonic() + timeout
            while not finished.wait(CHECK_EVERY):
                try:
                    used = self._process.memory_info().rss
                except psutil.Error:
                    return  # it ended by itself; the reader notices
                if not stopped:
                    if cancelled.is_set():
                        stopped.append(QueryCancelled())
                    elif time.monotonic() > deadline:
                        stopped.append(QueryTimeout())
                    if stopped:
                        deadline = time.monotonic() + GRACE
                        try:
                            self._send({"do": "cancel"})
                        except OSError:
                            return
                elif time.monotonic() > deadline:
                    break
                if used > memory:
                    if not stopped:
                        stopped.append(QueryError(OUT_OF_MEMORY))
                    break
            else:
                return
            self._process.kill()

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            self._send({"do": "run"} | request)
            header, body = self._read()
        except (EOFError, OSError) as exc:
            finished.set()
            watcher.join()
            self.kill()
            raise (stopped[0] if stopped else QueryError("The query could not be completed.")) from exc
        finally:
            finished.set()
            watcher.join()
        if stopped:
            raise stopped[0]
        if "error" in header:
            raise QueryError(header.get("short", "The query was interrupted."))
        with pa.ipc.open_stream(body) as reader:
            return reader.read_all(), header["truncated"]


class Pool:
    """At most `size` queries at once. Processes are kept for the next query, and replaced after being ended."""

    def __init__(self, size: int) -> None:
        self._slots = threading.BoundedSemaphore(size)
        self._lock = threading.Lock()
        self._idle: list[QueryProcess] = []
        atexit.register(self.close)

    def _take(self) -> QueryProcess:
        while True:
            with self._lock:
                process = self._idle.pop() if self._idle else None
            if process is None:
                return QueryProcess()
            if process.alive():
                return process
            process.kill()

    def run(self, request: dict[str, Any], timeout: float, memory: int,
            on_start: Callable[[Callable[[], None]], None] | None = None) -> tuple[pa.Table, bool]:
        if not self._slots.acquire(timeout=timeout + 30):
            raise QueryTimeout()
        try:
            cancelled = threading.Event()
            if on_start:
                on_start(cancelled.set)
            process = self._take()
            try:
                return process.run(request, timeout, memory, cancelled)
            finally:
                if process.alive():
                    with self._lock:
                        self._idle.append(process)
                else:
                    process.kill()
        finally:
            self._slots.release()

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for process in idle:
            process.kill()
