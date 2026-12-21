"""Application factory."""

import logging
import shutil
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from sqlalchemy.exc import OperationalError

from app import errors, logs
from app.api.v1 import analysis, anomalies, auth, datasets, evaluation, imports, pins, system
from app.config import get_config
from app.db import is_busy, migrate
from app.engine.duckdb_engine import engine
from app.jobs.worker import Worker
from app.security import CSRF_HEADER, CSRF_VALUE
from app.services import evaluation as evaluation_service
from app.services import question_runner

log = logging.getLogger("datasense")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


def create_app(run_worker: bool = True) -> FastAPI:
    cfg = get_config()
    logs.setup(cfg.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        migrate()
        shutil.rmtree(cfg.data_path / "incoming", ignore_errors=True)  # uploads cut off by a crash
        cfg.secret()
        question_runner.fail_interrupted()
        worker = Worker()
        if run_worker:
            worker.start()
        yield
        evaluation_service.stop_all()
        await question_runner.stop_all()
        await worker.stop()
        engine.close()

    app = FastAPI(title="DataSense AI", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    errors.install(app)

    @app.middleware("http")
    async def guard_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        rid = uuid.uuid4().hex[:8]
        logs.request_id.set(rid)
        started = time.perf_counter()
        response: Response
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            response = errors.response(errors.AppError("CSRF_HEADER_MISSING", "The request is missing its CSRF header."))
        elif _too_large(request, cfg.max_upload_mb):
            response = errors.response(
                errors.AppError("FILE_TOO_LARGE", f"The upload is larger than the {cfg.max_upload_mb} MB limit."
                                if _is_upload(request) else "The request is too large."))
        else:
            try:
                response = await call_next(request)
            except OverflowError:  # an id or page number beyond SQLite's integers
                response = errors.response(errors.AppError("VALIDATION_ERROR", "A number in the request is too large."))
            except OperationalError as exc:
                log.error("database error", exc_info=exc)
                busy = errors.AppError("SERVER_BUSY", "The server is busy right now. Please try again in a moment.")
                response = errors.response(busy if is_busy(exc) else errors.AppError(
                    "INTERNAL_ERROR", "Something went wrong. The error was logged."))
            except Exception as exc:  # noqa: BLE001 - keeps raw tracebacks, which can quote data, out of the logs
                log.error("unhandled error", exc_info=exc)
                response = errors.response(errors.AppError("INTERNAL_ERROR", "Something went wrong. The error was logged."))
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        response.headers["X-Request-ID"] = rid
        log.info("request", extra={"method": request.method, "path": request.url.path, "status": response.status_code,
                                   "duration_ms": round((time.perf_counter() - started) * 1000)})
        return response

    api = APIRouter(prefix="/api/v1")
    for module in (system, auth, datasets, imports, analysis, anomalies, pins, evaluation):
        api.include_router(module.router)
    app.include_router(api)
    return app


def _is_upload(request: Request) -> bool:
    return request.headers.get("content-type", "").startswith("multipart/form-data")


def _too_large(request: Request, limit_mb: int) -> bool:
    """Refuse oversized bodies before they are spooled to disk. Only uploads may be large."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    length = request.headers.get("content-length")
    if length is None:
        return "chunked" in request.headers.get("transfer-encoding", "").lower()
    return int(length or 0) > ((limit_mb * 1024 * 1024 + 65_536) if _is_upload(request) else 1_048_576)


app = create_app()
