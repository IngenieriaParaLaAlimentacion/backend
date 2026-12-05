"""Add anthropometric assessments, stature method and correction audit."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "6e07c14a52fd"
down_revision = "b7f2e4c9a613"
branch_labels = None
depends_on = None

_ALERT_TYPES = (
    "overweight_risk",
    "severely_stunted",
    "stunted",
    "severely_low_weight_for_age",
    "low_weight_for_age",
)


def upgrade() -> None:
    for value in _ALERT_TYPES:
        op.execute(f"ALTER TYPE alerttype ADD VALUE IF NOT EXISTS '{value}'")
    op.execute(
        "ALTER TYPE subjecteventtype ADD VALUE IF NOT EXISTS 'MEASUREMENT_CORRECTED'"
    )
    op.add_column("measurements", sa.Column("stature_method", sa.String(16)))
    op.create_check_constraint(
        "ck_measurements_stature_method",
        "measurements",
        "stature_method IN ('recumbent', 'standing')",
    )
    op.create_table(
        "measurement_assessments",
        sa.Column(
            "measurement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("measurements.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("indicator", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("reference_version", sa.String(128), nullable=False),
        sa.Column("classification", sa.String(64), nullable=True),
        sa.Column("classification_label", sa.String(128), nullable=True),
        sa.Column("z_score", sa.Float(), nullable=True),
        sa.Column("alert_severity", sa.String(12), nullable=True),
        sa.Column("alert_detail", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint(
            "measurement_id", "indicator", name="pk_measurement_assessments"
        ),
        sa.CheckConstraint(
            "indicator IN ('length_for_age', 'weight_for_age', 'bmi_for_age', "
            "'height_for_age', 'adult_bmi')",
            name="ck_measurement_assessments_indicator",
        ),
        sa.CheckConstraint(
            "status IN ('evaluated', 'insufficient_data', 'not_applicable')",
            name="ck_measurement_assessments_status",
        ),
        sa.CheckConstraint(
            "(status = 'evaluated' AND classification IS NOT NULL AND "
            "classification_label IS NOT NULL AND "
            "((indicator = 'adult_bmi' AND z_score IS NULL) OR "
            "(indicator <> 'adult_bmi' AND z_score IS NOT NULL))) OR "
            "(status <> 'evaluated' AND classification IS NULL AND "
            "classification_label IS NULL AND z_score IS NULL AND "
            "alert_severity IS NULL)",
            name="ck_measurement_assessments_result",
        ),
        sa.CheckConstraint(
            "(alert_severity IS NULL AND alert_detail IS NULL) OR "
            "(alert_severity IS NOT NULL AND "
            "alert_severity IN ('medium', 'high', 'critical') AND "
            "alert_detail IS NOT NULL)",
            name="ck_measurement_assessments_alert",
        ),
    )
    op.create_index(
        "ix_measurement_assessments_filter",
        "measurement_assessments",
        ["indicator", "classification", "measurement_id"],
        postgresql_where=sa.text("status = 'evaluated'"),
    )


def downgrade() -> None:
    # PostgreSQL cannot drop enum values; keeping them is harmless.
    op.drop_table("measurement_assessments")
    op.drop_constraint("ck_measurements_stature_method", "measurements")
    op.drop_column("measurements", "stature_method")
