"""Signed-out sessions, so that a copied cookie stops working at sign-out (deviation D7)."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE revoked_sessions (session_key TEXT PRIMARY KEY, revoked_at TEXT NOT NULL)")


def downgrade() -> None:
    op.execute("DROP TABLE revoked_sessions")
