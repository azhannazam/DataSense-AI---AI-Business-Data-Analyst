from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select

from app.db import now
from app.errors import AppError, not_found
from app.models import User
from app.schemas import AdminSetup, Login, PasswordChange, UserCreate, UserPatch
from app.security import (
    AdminUser,
    CurrentUser,
    Db,
    clear_session,
    hash_password,
    login_throttle,
    set_session,
    verify_password,
)
from app.services import audit

router = APIRouter()


def user_out(user: User) -> dict:
    return {"id": user.id, "username": user.username, "display_name": user.display_name, "role": user.role,
            "is_active": bool(user.is_active), "created_at": user.created_at, "last_login_at": user.last_login_at}


def _needs_setup(db: Db) -> bool:
    return db.scalar(select(func.count()).select_from(User)) == 0


@router.get("/setup/status")
def setup_status(db: Db) -> dict:
    return {"needs_setup": _needs_setup(db)}


@router.post("/setup/admin", status_code=201)
def setup_admin(body: AdminSetup, response: Response, db: Db) -> dict:
    if not _needs_setup(db):  # race-free: the write session already holds the lock
        raise AppError("FORBIDDEN", "Setup is already complete. Sign in instead.")
    user = User(username=body.username, display_name=body.display_name, role="admin",
                password_hash=hash_password(body.password), last_login_at=now())
    db.add(user)
    db.flush()
    audit.record(db, "SETUP_COMPLETED", "user", user.id, user.id)
    db.commit()
    set_session(response, user)
    return user_out(user)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: Db) -> dict:
    key = f"{body.username.lower()}|{request.client.host if request.client else ''}"
    login_throttle.attempt(key)
    user = db.scalar(select(User).where(User.username == body.username))
    db.rollback()  # hashing is slow on purpose; never hold the write lock meanwhile
    valid = verify_password(user.password_hash if user else None, body.password)
    if not user or not valid or not user.is_active:
        audit.record(db, "LOGIN_FAILED", "user", user.id if user else None)
        db.commit()
        raise AppError("INVALID_CREDENTIALS", "The username or password is incorrect.")
    login_throttle.reset(key)
    user = db.merge(user)
    user.last_login_at = now()
    audit.record(db, "LOGIN", "user", user.id, user.id)
    db.commit()
    set_session(response, user)
    return user_out(user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, user: CurrentUser, response: Response, db: Db) -> None:
    audit.record(db, "LOGOUT", "user", user.id, user.id)
    clear_session(request, response, db)
    db.commit()


@router.get("/auth/me")
def me(user: CurrentUser) -> dict:
    return user_out(user)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordChange, user: CurrentUser, response: Response, db: Db) -> None:
    key = f"password|{user.id}"
    login_throttle.attempt(key)
    if not verify_password(user.password_hash, body.current_password):
        audit.record(db, "PASSWORD_CHANGE_FAILED", "user", user.id, user.id)
        db.commit()
        raise AppError("VALIDATION_ERROR", "The current password is incorrect.")
    login_throttle.reset(key)
    user.password_hash = hash_password(body.new_password)
    audit.record(db, "PASSWORD_CHANGED", "user", user.id, user.id)
    db.commit()
    set_session(response, user)


@router.get("/users")
def list_users(_: AdminUser, db: Db) -> dict:
    return {"items": [user_out(u) for u in db.scalars(select(User).order_by(User.username))]}


@router.post("/users", status_code=201)
def create_user(body: UserCreate, admin: AdminUser, db: Db) -> dict:
    if db.scalar(select(User.id).where(User.username == body.username)):
        raise AppError("CONFLICT", "That username is already taken.")
    user = User(username=body.username, display_name=body.display_name, role=body.role,
                password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit.record(db, "USER_CREATED", "user", user.id, admin.id, {"role": user.role})
    db.commit()
    return user_out(user)


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, admin: AdminUser, db: Db) -> dict:
    user = db.get(User, user_id)
    if not user:
        raise not_found("User")
    changes = body.model_dump(exclude_none=True)
    loses_admin = user.role == "admin" and user.is_active and (
        changes.get("role") == "analyst" or changes.get("is_active") is False)
    others = db.scalar(select(func.count()).select_from(User).where(
        User.role == "admin", User.is_active == 1, User.id != user.id))
    if loses_admin and not others:
        raise AppError("CONFLICT", "At least one active administrator is needed.")
    if "password" in changes:
        user.password_hash = hash_password(changes.pop("password"))
        audit.record(db, "PASSWORD_RESET", "user", user.id, admin.id)
    for key, value in changes.items():
        setattr(user, key, int(value) if key == "is_active" else value)
    if changes:
        audit.record(db, "USER_UPDATED", "user", user.id, admin.id, {"fields": sorted(changes)})
    db.commit()
    return user_out(user)
