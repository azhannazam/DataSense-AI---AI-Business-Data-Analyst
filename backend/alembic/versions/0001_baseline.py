"""Baseline schema: specification section 6.3, verbatim, plus deviation D3."""

import sqlite3
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = [
    "settings", "eval_items", "eval_runs", "audit_log", "jobs", "pins", "anomalies", "feedback",
    "sql_attempts", "questions", "anomaly_runs", "sessions", "dataset_columns", "dataset_tables",
    "datasets", "users",
]


def _statements(sql: str) -> list[str]:
    out: list[str] = []
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            out.append(buffer.strip())
            buffer = ""
    return out


def upgrade() -> None:
    sql = Path(__file__).with_name("0001_baseline.sql").read_text(encoding="utf-8")
    connection = op.get_bind()
    for statement in _statements(sql):
        connection.exec_driver_sql(statement)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
