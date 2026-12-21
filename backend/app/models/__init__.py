"""ORM mappings. The authoritative DDL, with all CHECK constraints and triggers, is the Alembic baseline."""

import json
from typing import Any

from sqlalchemy import ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db import now


class Base(DeclarativeBase):
    pass


def loads(text: str | None, default: Any = None) -> Any:
    return default if text is None else json.loads(text)


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str]
    display_name: Mapped[str]
    password_hash: Mapped[str]
    role: Mapped[str]
    is_active: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[str] = mapped_column(default=now)
    last_login_at: Mapped[str | None]


class Dataset(Base):
    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str]
    description: Mapped[str | None]
    original_filename: Mapped[str]
    stored_path: Mapped[str]
    file_type: Mapped[str]
    file_size_bytes: Mapped[int]
    sha256: Mapped[str]
    visibility: Mapped[str] = mapped_column(default="PRIVATE")
    status: Mapped[str] = mapped_column(default="UPLOADED")
    progress: Mapped[float] = mapped_column(default=0)
    engine_path: Mapped[str | None]
    import_options_json: Mapped[str | None]
    warnings_json: Mapped[str | None]
    table_count: Mapped[int] = mapped_column(default=0)
    total_rows: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now, onupdate=now)
    ready_at: Mapped[str | None]
    tables: Mapped[list["DatasetTable"]] = relationship(
        order_by="DatasetTable.id", cascade="all, delete-orphan", passive_deletes=True
    )
    owner: Mapped[User] = relationship()


class DatasetTable(Base):
    __tablename__ = "dataset_tables"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    source_name: Mapped[str]
    table_name: Mapped[str]
    description: Mapped[str | None]
    header_row: Mapped[int | None]
    first_data_row: Mapped[int | None]
    last_data_row: Mapped[int | None]
    excluded_rows_json: Mapped[str | None]
    row_count: Mapped[int] = mapped_column(default=0)
    column_count: Mapped[int] = mapped_column(default=0)
    columns: Mapped[list["DatasetColumn"]] = relationship(
        order_by="DatasetColumn.ordinal", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def active_columns(self) -> list["DatasetColumn"]:
        return [c for c in self.columns if not c.is_excluded]


class DatasetColumn(Base):
    __tablename__ = "dataset_columns"
    id: Mapped[int] = mapped_column(primary_key=True)
    table_id: Mapped[int] = mapped_column(ForeignKey("dataset_tables.id", ondelete="CASCADE"))
    ordinal: Mapped[int]
    source_name: Mapped[str]
    column_name: Mapped[str]
    data_type: Mapped[str]
    inferred_type: Mapped[str]
    type_overridden: Mapped[int] = mapped_column(default=0)
    semantic_role: Mapped[str]
    unit: Mapped[str | None]
    description: Mapped[str | None]
    is_excluded: Mapped[int] = mapped_column(default=0)
    null_count: Mapped[int | None]
    distinct_count: Mapped[int | None]
    parse_failure_count: Mapped[int] = mapped_column(default=0)
    min_value: Mapped[str | None]
    max_value: Mapped[str | None]
    mean: Mapped[float | None]
    median: Mapped[float | None]
    stddev: Mapped[float | None]
    top_values_json: Mapped[str | None]
    sample_values_json: Mapped[str | None]
    histogram_json: Mapped[str | None]


class AnalysisSession(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(default="New analysis")
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now)


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"))
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str]
    intent: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="RUNNING")
    final_attempt_id: Mapped[int | None]
    answer_text: Mapped[str | None]
    answer_source: Mapped[str | None]
    assumptions_json: Mapped[str | None]
    clarification_question: Mapped[str | None]
    clarification_options_json: Mapped[str | None]
    parent_question_id: Mapped[int | None] = mapped_column(ForeignKey("questions.id", ondelete="SET NULL"))
    refusal_reason: Mapped[str | None]
    result_columns_json: Mapped[str | None]
    result_row_count: Mapped[int | None]
    result_truncated: Mapped[int | None]
    result_path: Mapped[str | None]
    computed_facts_json: Mapped[str | None]
    chart_spec_json: Mapped[str | None]
    chart_source: Mapped[str | None]
    anomaly_run_id: Mapped[int | None] = mapped_column(ForeignKey("anomaly_runs.id", ondelete="SET NULL"))
    model_name: Mapped[str | None]
    prompt_version: Mapped[str | None]
    timings_json: Mapped[str | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=now)
    finished_at: Mapped[str | None]


class SqlAttempt(Base):
    __tablename__ = "sql_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    attempt_no: Mapped[int]
    origin: Mapped[str]
    raw_llm_response: Mapped[str | None]
    sql_proposed: Mapped[str | None]
    sql_executed: Mapped[str | None]
    guard_status: Mapped[str]
    guard_violations_json: Mapped[str | None]
    exec_status: Mapped[str] = mapped_column(default="NOT_RUN")
    exec_error: Mapped[str | None]
    row_count: Mapped[int | None]
    llm_ms: Mapped[int | None]
    exec_ms: Mapped[int | None]
    created_at: Mapped[str] = mapped_column(default=now)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rating: Mapped[int]
    comment: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=now)


class AnomalyRun(Base):
    __tablename__ = "anomaly_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    trigger: Mapped[str]
    params_json: Mapped[str]
    status: Mapped[str] = mapped_column(default="QUEUED")
    summary_json: Mapped[str | None]
    started_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[str] = mapped_column(default=now)
    finished_at: Mapped[str | None]


class Anomaly(Base):
    __tablename__ = "anomalies"
    id: Mapped[int] = mapped_column(primary_key=True)
    anomaly_run_id: Mapped[int] = mapped_column(ForeignKey("anomaly_runs.id", ondelete="CASCADE"))
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    table_id: Mapped[int] = mapped_column(ForeignKey("dataset_tables.id", ondelete="CASCADE"))
    detector: Mapped[str]
    method: Mapped[str]
    column_name: Mapped[str | None]
    group_json: Mapped[str | None]
    row_ids_json: Mapped[str | None]
    affected_rows: Mapped[int | None]
    period_start: Mapped[str | None]
    period_end: Mapped[str | None]
    observed_value: Mapped[float | None]
    expected_low: Mapped[float | None]
    expected_high: Mapped[float | None]
    score: Mapped[float]
    severity: Mapped[str]
    explanation: Mapped[str]
    explanation_source: Mapped[str] = mapped_column(default="TEMPLATE")
    status: Mapped[str] = mapped_column(default="NEW")
    status_note: Mapped[str | None]
    status_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status_at: Mapped[str | None]
    dedupe_key: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)
    context_json: Mapped[str | None]


class Pin(Base):
    __tablename__ = "pins"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    title: Mapped[str]
    position: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[str] = mapped_column(default=now)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[str]
    payload_json: Mapped[str]
    status: Mapped[str] = mapped_column(default="QUEUED")
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=2)
    run_after: Mapped[str] = mapped_column(default=now)
    locked_at: Mapped[str | None]
    progress: Mapped[float] = mapped_column(default=0)
    last_error: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=now)
    finished_at: Mapped[str | None]


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[str]
    actor_type: Mapped[str]
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[int | None]
    detail_json: Mapped[str | None]
    prev_hash: Mapped[str]
    entry_hash: Mapped[str]


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    suite: Mapped[str]
    dataset_version: Mapped[str]
    model_name: Mapped[str | None]
    prompt_version: Mapped[str | None]
    settings_json: Mapped[str]
    git_commit: Mapped[str | None]
    status: Mapped[str]
    metrics_json: Mapped[str | None]
    started_at: Mapped[str] = mapped_column(default=now)
    finished_at: Mapped[str | None]


class EvalItem(Base):
    __tablename__ = "eval_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    eval_run_id: Mapped[int] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"))
    item_key: Mapped[str]
    category: Mapped[str]
    input_json: Mapped[str]
    expected_json: Mapped[str | None]
    actual_json: Mapped[str | None]
    outcome: Mapped[str]
    detail_json: Mapped[str | None]


class RevokedSession(Base):
    __tablename__ = "revoked_sessions"
    session_key: Mapped[str] = mapped_column(primary_key=True)
    revoked_at: Mapped[str] = mapped_column(default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(primary_key=True)
    value_json: Mapped[str]
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[str] = mapped_column(default=now, onupdate=now)
