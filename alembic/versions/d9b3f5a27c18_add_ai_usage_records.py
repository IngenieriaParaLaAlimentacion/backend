"""Add the record of billed AI calls.

Revision ID: d9b3f5a27c18
Revises: c4e8a2f61d3b
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d9b3f5a27c18"
down_revision = "c4e8a2f61d3b"
branch_labels = None
depends_on = None

ai_feature = postgresql.ENUM(
    "receipt", "recipe", "report", name="aifeature", create_type=False
)


def upgrade() -> None:
    """Create ai_usage_records and its feature enum."""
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
    """Drop ai_usage_records and its feature enum."""
    op.drop_index("ix_ai_usage_records_created_at", table_name="ai_usage_records")
    op.drop_table("ai_usage_records")
    ai_feature.drop(op.get_bind(), checkfirst=False)
