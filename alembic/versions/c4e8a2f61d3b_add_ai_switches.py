"""Add the platform-wide and per-establishment AI switches.

Revision ID: c4e8a2f61d3b
Revises: b7f2e4c9a613
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c4e8a2f61d3b"
down_revision = "b7f2e4c9a613"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the platform settings row and the establishment AI switch."""
    op.create_table(
        "platform_settings",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint("id = 1", name="ck_platform_settings_singleton"),
    )
    op.execute("INSERT INTO platform_settings (id) VALUES (1)")
    op.add_column(
        "establishments",
        sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    """Drop the establishment AI switch and the platform settings table."""
    op.drop_column("establishments", "ai_enabled")
    op.drop_table("platform_settings")
