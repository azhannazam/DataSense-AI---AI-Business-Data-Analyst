import httpx
from fastapi import APIRouter
from pydantic import ValidationError
from sqlalchemy import func, select, text

from app.clients import ollama
from app.config import get_config
from app.db import read_session
from app.engine import duckdb_engine
from app.errors import AppError
from app.models import AuditLog, User, loads
from app.schemas import SettingsPatch
from app.security import AdminUser, Db
from app.services import audit
from app.services import settings as settings_service

router = APIRouter()


@router.get("/health")
def health() -> dict:
    try:
        with read_session() as db:
            db.execute(text("SELECT 1"))
            model = settings_service.load(db).model_name
        db_state = "ok"
    except Exception:  # noqa: BLE001 - health must always answer
        db_state, model = "error", get_config().ollama_model
    engine_ok = duckdb_engine.self_check()
    llm, present = "ok", False
    try:
        present = ollama.model_present(model)
    except httpx.HTTPError:
        llm = "unavailable"
    model_state: dict[str, object] = {"name": model, "present": present}
    if llm == "ok" and not present:
        model_state |= {"error": "MODEL_NOT_FOUND", "fix": f"ollama pull {model}"}
    return {
        "status": "ok" if db_state == "ok" and engine_ok else "error",
        "db": db_state, "engine": {"name": "duckdb", "ok": engine_ok}, "ollama": llm,
        "model": model_state, "limits": {"max_upload_mb": get_config().max_upload_mb},
    }


@router.get("/settings")
def get_settings(_: AdminUser, db: Db) -> dict:
    return settings_service.load(db).model_dump()


@router.put("/settings")
def put_settings(body: SettingsPatch, admin: AdminUser, db: Db) -> dict:
    changes = body.changes()
    try:
        merged = settings_service.update(db, changes, admin.id)
    except ValidationError as exc:
        details = [{"code": e["type"], "detail": f"{'.'.join(map(str, e['loc']))}: {e['msg']}"} for e in exc.errors()]
        raise AppError("VALIDATION_ERROR", details[0]["detail"], details) from exc
    audit.record(db, "SETTINGS_CHANGED", "settings", None, admin.id, {"keys": sorted(changes)})
    db.commit()
    return merged.model_dump()


@router.get("/audit")
def get_audit(_: AdminUser, db: Db, page: int = 1, page_size: int = 50) -> dict:
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    rows = db.execute(
        select(AuditLog, User.username).outerjoin(User, User.id == AuditLog.actor_user_id)
        .order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return {
        "items": [
            {"id": a.id, "occurred_at": a.occurred_at, "actor": name or "system", "action": a.action,
             "entity_type": a.entity_type, "entity_id": a.entity_id, "detail": loads(a.detail_json)}
            for a, name in rows
        ],
        "total": db.scalar(select(func.count()).select_from(AuditLog)),
        "page": page, "page_size": page_size, "first_broken_entry": audit.verify_chain(db),
    }
