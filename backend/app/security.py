"""Password hashing, signed sessions, login throttling and access dependencies."""

import hashlib
import secrets
import threading
import time
from collections import defaultdict
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Depends, Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from app.config import get_config
from app.db import get_db
from app.errors import AppError, not_found
from app.models import AnalysisSession, Anomaly, Dataset, Pin, Question, RevokedSession, User

COOKIE = "ds_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "datasense"
_hasher = PasswordHasher()  # Argon2id
_DUMMY_HASH = _hasher.hash("timing-equaliser")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Always spends one hash, so response time does not reveal whether a username exists."""
    try:
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except (Argon2Error, InvalidHashError):
        return False


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_config().secret(), salt="datasense-session")


def _fingerprint(user: User) -> str:
    """Ties a session to the current password: changing it signs out every device."""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def set_session(response: Response, user: User, key: str | None = None) -> None:
    cfg = get_config()
    response.set_cookie(
        COOKIE, _serializer().dumps({"uid": user.id, "fp": _fingerprint(user), "key": key or secrets.token_urlsafe(12)}),
        max_age=int(cfg.session_idle_hours * 3600), httponly=True, samesite="lax",
        secure=cfg.cookie_secure, path="/",
    )


def clear_session(request: Request, response: Response, db: Session) -> None:
    """Forget the cookie here and refuse any copy of it from now on."""
    db.merge(RevokedSession(session_key=request.state.session_key))
    response.delete_cookie(COOKIE, path="/")


Db = Annotated[Session, Depends(get_db)]


def current_user(request: Request, response: Response, db: Db) -> User:
    token = request.cookies.get(COOKIE)
    denied = AppError("NOT_AUTHENTICATED", "Sign in to continue.")
    if not token:
        raise denied
    try:
        data, issued = _serializer().loads(
            token, max_age=int(get_config().session_idle_hours * 3600), return_timestamp=True
        )
    except BadSignature as exc:  # includes SignatureExpired
        raise denied from exc
    user = db.get(User, data.get("uid"))
    if user is None or not user.is_active or data.get("fp") != _fingerprint(user):
        raise denied
    key = str(data.get("key"))
    if db.get(RevokedSession, key):
        raise denied
    request.state.session_key = key
    if time.time() - issued.timestamp() > 300:  # sliding idle expiry
        set_session(response, user, key)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def admin_user(user: CurrentUser) -> User:
    if user.role != "admin":
        raise AppError("FORBIDDEN", "This action needs an administrator.")
    return user


AdminUser = Annotated[User, Depends(admin_user)]


class LoginThrottle:
    """At most `limit` failures per key in `window` seconds. In memory: a restart clears it."""

    def __init__(self, limit: int = 5, window: float = 300):
        self.limit, self.window = limit, window
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def attempt(self, key: str) -> None:
        """Count the attempt before the slow password check, so parallel guesses cannot slip through.
        A successful sign-in calls `reset`."""
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if time.monotonic() - t < self.window]
            if recent:
                self._failures[key] = recent
            else:
                self._failures.pop(key, None)
            if len(recent) >= self.limit:
                raise AppError("RATE_LIMITED", "Too many failed sign-ins. Wait five minutes and try again.")
            self._failures[key].append(time.monotonic())

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._failures.clear()
            else:
                self._failures.pop(key, None)


login_throttle = LoginThrottle()


# --- dataset access ---------------------------------------------------------------------------------


def visible_dataset(dataset_id: int, user: CurrentUser, db: Db) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.status == "DELETING":
        raise not_found("Dataset")
    if dataset.owner_id != user.id and dataset.visibility != "ALL":
        raise not_found("Dataset")
    return dataset


VisibleDataset = Annotated[Dataset, Depends(visible_dataset)]


def owned_dataset(user: CurrentUser, dataset: VisibleDataset) -> Dataset:
    if dataset.owner_id != user.id:
        raise AppError("FORBIDDEN", "Only the dataset's owner can do this.")
    return dataset


OwnedDataset = Annotated[Dataset, Depends(owned_dataset)]


def require_ready(dataset: Dataset) -> Dataset:
    if dataset.status != "READY":
        raise AppError("DATASET_NOT_READY", "This dataset is not ready yet. Finish its import first.")
    return dataset


def own_session(session_id: int, user: CurrentUser, db: Db) -> AnalysisSession:
    item = db.get(AnalysisSession, session_id)
    if item is None or item.user_id != user.id:
        raise not_found("Analysis")
    visible_dataset(item.dataset_id, user, db)
    return item


def own_question(question_id: int, user: CurrentUser, db: Db) -> Question:
    item = db.get(Question, question_id)
    if item is None or item.user_id != user.id:
        raise not_found("Question")
    visible_dataset(item.dataset_id, user, db)
    return item


def visible_anomaly(anomaly_id: int, user: CurrentUser, db: Db) -> Anomaly:
    item = db.get(Anomaly, anomaly_id)
    if item is None:
        raise not_found("Anomaly")
    visible_dataset(item.dataset_id, user, db)
    return item


def own_pin(pin_id: int, user: CurrentUser, db: Db) -> Pin:
    item = db.get(Pin, pin_id)
    if item is None or item.user_id != user.id:
        raise not_found("Pin")
    visible_dataset(item.dataset_id, user, db)
    return item


OwnPin = Annotated[Pin, Depends(own_pin)]
VisibleAnomaly = Annotated[Anomaly, Depends(visible_anomaly)]
OwnSession = Annotated[AnalysisSession, Depends(own_session)]
OwnQuestion = Annotated[Question, Depends(own_question)]
