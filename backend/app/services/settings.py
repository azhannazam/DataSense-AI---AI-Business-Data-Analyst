"""Runtime settings: section 6.5 defaults, overridden by administrators."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.models import Setting, dumps, loads


class RuntimeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    model_name: str = Field(default_factory=lambda: get_config().ollama_model, pattern=r"^[\w./:-]{1,100}$")
    narrative_enabled: bool = True
    max_result_rows: int = Field(default_factory=lambda: get_config().max_result_rows, ge=10, le=100_000)
    display_rows: int = Field(500, ge=10, le=2_000)
    query_timeout_seconds: float = Field(
        default_factory=lambda: get_config().query_timeout_seconds, ge=0.1, le=120)
    max_sql_length: int = Field(4_000, ge=200, le=20_000)
    max_repair_attempts: int = Field(2, ge=0, le=5)
    schema_max_columns: int = Field(60, ge=5, le=200)
    schema_distinct_values_max: int = Field(20, ge=0, le=20)
    outlier_mad_threshold: float = Field(3.5, ge=2, le=20)
    iqr_multiplier: float = Field(3.0, ge=1, le=20)
    timeseries_threshold: float = Field(3.5, ge=2, le=20)
    min_points_for_detection: int = Field(20, ge=5, le=10_000)
    rare_category_max_share: float = Field(0.005, gt=0, le=0.2)
    multivariate_enabled: bool = False
    auto_scan_on_import: bool = True
    auto_confirm_clean_imports: bool = True


def load(db: Session) -> RuntimeSettings:
    stored = {s.key: loads(s.value_json) for s in db.scalars(select(Setting))}
    return RuntimeSettings(**{k: v for k, v in stored.items() if k in RuntimeSettings.model_fields})


def update(db: Session, changes: dict[str, Any], user_id: int) -> RuntimeSettings:
    merged = RuntimeSettings(**{**load(db).model_dump(), **changes})
    for key in changes:
        row = db.get(Setting, key)
        value = dumps(getattr(merged, key))
        if row:
            row.value_json, row.updated_by = value, user_id
        else:
            db.add(Setting(key=key, value_json=value, updated_by=user_id))
    return merged
