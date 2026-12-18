"""Pairing and its ordered, append-only status history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001_pairing"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "pairing",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("status", sa.String(48), server_default="NEW", nullable=False),
        sa.Column("attempt", sa.Integer, server_default="1", nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_encrypted", sa.Text, nullable=False),
        sa.Column("backup_email", sa.String(254)),
        sa.Column("steam_id", sa.String(64)),
        sa.Column("steam_guard_r_code_encrypted", sa.Text),
        sa.Column("ma_file_url", sa.Text),
        sa.Column("metadata", JSONB, server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_pairing_created", "pairing", ["created_at", "id"])
    op.create_table(
        "pairing_event",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("pairing_id", UUID(as_uuid=False), sa.ForeignKey("pairing.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("status", sa.String(48), nullable=False),
        sa.Column("reason", sa.String(32)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_pairing_event_history", "pairing_event", ["pairing_id", "id"])


def downgrade() -> None:
    op.drop_table("pairing_event")
    op.drop_table("pairing")
