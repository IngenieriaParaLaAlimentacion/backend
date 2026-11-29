"""Audit measurement corrections and bind SAP ruleset versions to fingerprints."""

import sqlalchemy as sa

from alembic import op

revision = "52d8a6cb37a1"
down_revision = "6e07c14a52fd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE subjecteventtype ADD VALUE IF NOT EXISTS 'MEASUREMENT_CORRECTED'"
    )
    op.create_table(
        "measurement_rulesets",
        sa.Column("version", sa.String(128), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
    )
    # Earlier results have no provable manifest identity.
    op.execute(
        "INSERT INTO measurement_rulesets (version, fingerprint) "
        "SELECT DISTINCT ruleset_version, 'unverified' FROM measurement_assessments"
    )


def downgrade() -> None:
    op.drop_table("measurement_rulesets")
    # Keep the enum value and historical audit events intact.
