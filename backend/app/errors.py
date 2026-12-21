"""One application error type, rendered as the specification's error object."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.logs import request_id

HTTP_STATUS = {
    "VALIDATION_ERROR": 400, "UNSUPPORTED_FILE_TYPE": 400, "FILE_TOO_LARGE": 400, "CORRUPT_FILE": 400,
    "FILE_ENCRYPTED": 400, "TOO_MANY_ROWS": 400, "TOO_MANY_COLUMNS": 400, "TOO_MANY_SHEETS": 400,
    "EMPTY_FILE": 400, "EMPTY_QUESTION": 400, "NOT_AUTHENTICATED": 401, "INVALID_CREDENTIALS": 401,
    "FORBIDDEN": 403, "CSRF_HEADER_MISSING": 403, "NOT_FOUND": 404, "DUPLICATE_UPLOAD": 409,
    "DATASET_NOT_READY": 409, "INVALID_STATE_TRANSITION": 409, "QUESTION_IN_PROGRESS": 409, "CONFLICT": 409,
    "SQL_GUARD_REJECTED": 422, "SQL_EXECUTION_ERROR": 422, "QUERY_TIMEOUT": 422, "INVALID_CHART_SPEC": 422,
    "INVALID_ANOMALY_PARAMS": 422, "RATE_LIMITED": 429, "LLM_UNAVAILABLE": 503, "SERVER_BUSY": 503, "MODEL_NOT_FOUND": 503,
}


class AppError(Exception):
    def __init__(self, code: str, message: str, details: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or []

    def body(self) -> dict[str, Any]:
        return {
            "error": {"code": self.code, "message": self.message, "details": self.details,
                      "request_id": request_id.get()}
        }


def not_found(what: str = "Item") -> AppError:
    return AppError("NOT_FOUND", f"{what} was not found.")


def response(error: AppError, status: int | None = None) -> JSONResponse:
    return JSONResponse(error.body(), status_code=status or HTTP_STATUS.get(error.code, 500))


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app(_: Request, exc: AppError) -> JSONResponse:
        return response(exc)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"code": e["type"], "detail": f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}"}
            for e in exc.errors()
        ]
        message = details[0]["detail"] if details else "The request is invalid."
        return response(AppError("VALIDATION_ERROR", message, details))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "VALIDATION_ERROR"
        return response(AppError(code, str(exc.detail)), exc.status_code)
