"""Add the outcome of the last email deliveries to the platform settings.

Revision ID: e5a1c7d39f42
Revises: d9b3f5a27c18
"""

import sqlalchemy as sa

from alembic import op

revision = "e5a1c7d39f42"
down_revision = "d9b3f5a27c18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the last email success and failure columns."""
    op.add_column(
        "platform_settings",
        sa.Column("last_email_success_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "platform_settings",
        sa.Column("last_email_failure_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "platform_settings",
        sa.Column("last_email_failure_type", sa.String(), nullable=True),
    )


def downgrade() -> None:
    """Drop the last email success and failure columns."""
    op.drop_column("platform_settings", "last_email_failure_type")
    op.drop_column("platform_settings", "last_email_failure_at")
    op.drop_column("platform_settings", "last_email_success_at")
