"""What a finding was computed from (aggregation, granularity, time column), so its chart can be redrawn (deviation D13)."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE anomalies ADD COLUMN context_json TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE anomalies DROP COLUMN context_json")
