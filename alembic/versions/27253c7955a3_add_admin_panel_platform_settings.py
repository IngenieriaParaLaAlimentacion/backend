"""Add the platform settings, the AI switches and the record of billed AI calls.

Revision ID: 27253c7955a3
Revises: b7f2e4c9a613
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "27253c7955a3"
down_revision = "b7f2e4c9a613"
branch_labels = None
depends_on = None

ai_feature = postgresql.ENUM(
    "receipt", "recipe", "report", name="aifeature", create_type=False
)


def upgrade() -> None:
    """Create the platform settings row, the establishment AI switch and
    ai_usage_records with its feature enum."""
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
        sa.Column("last_email_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_email_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_email_failure_type", sa.String(), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_platform_settings_singleton"),
    )
    op.execute("INSERT INTO platform_settings (id) VALUES (1)")
    op.add_column(
        "establishments",
        sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    ai_feature.create(op.get_bind(), checkfirst=False)
    op.create_table(
        "ai_usage_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "establishment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("establishments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("feature", ai_feature, nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("cost", sa.Numeric(12, 6), nullable=False),
    )
    op.create_index(
        "ix_ai_usage_records_created_at", "ai_usage_records", ["created_at"]
    )


def downgrade() -> None:
    """Drop ai_usage_records with its feature enum, the establishment AI switch
    and the platform settings table."""
    op.drop_index("ix_ai_usage_records_created_at", table_name="ai_usage_records")
    op.drop_table("ai_usage_records")
    ai_feature.drop(op.get_bind(), checkfirst=False)

    op.drop_column("establishments", "ai_enabled")
    op.drop_table("platform_settings")
