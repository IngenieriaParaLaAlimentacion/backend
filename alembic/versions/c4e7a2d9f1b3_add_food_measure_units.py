"""add food measure units

Revision ID: c4e7a2d9f1b3
Revises: 27253c7955a3
Create Date: 2026-12-05 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c4e7a2d9f1b3"
down_revision: Union[str, Sequence[str], None] = "27253c7955a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

entry_measure = postgresql.ENUM(
    "gramos",
    "kilogramos",
    "mililitros",
    "litros",
    "unidades",
    "taza",
    "vaso",
    "cucharon",
    "cucharada",
    "cuchara_postre",
    "cucharadita",
    name="entrymeasure",
    create_type=False,
)

# Created by 601b0eef15b0 for food_equivalences; only referenced here.
match_type = postgresql.ENUM(
    "direct", "family", name="equivalencematchtype", create_type=False
)


def upgrade() -> None:
    """Create food_measure_weights and record each line's entered quantity."""
    entry_measure.create(op.get_bind(), checkfirst=False)

    op.create_table(
        "food_measure_weights",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "food_id",
            sa.UUID(),
            sa.ForeignKey("foods.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("measure", entry_measure, nullable=False),
        sa.Column("grams", sa.Numeric(10, 4), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("source_ref", sa.String(), nullable=False),
        sa.Column("match_type", match_type, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        # Its index (food_id leading) also serves the batched WHERE food_id IN (...).
        sa.UniqueConstraint(
            "food_id", "measure", name="uq_food_measure_weights_food_id_measure"
        ),
        sa.CheckConstraint("grams > 0", name="ck_food_measure_weights_grams_positive"),
        sa.CheckConstraint(
            "measure IN ('taza', 'vaso', 'cucharon', 'cucharada', "
            "'cuchara_postre', 'cucharadita')",
            name="ck_food_measure_weights_measure_household",
        ),
    )

    # Nullable with no default: existing lines are not rewritten.
    op.add_column(
        "food_intake_items",
        sa.Column("entered_quantity", sa.Numeric(10, 3), nullable=True),
    )
    op.add_column(
        "food_intake_items",
        sa.Column("entered_measure", entry_measure, nullable=True),
    )
    op.create_check_constraint(
        "ck_food_intake_items_entered_both_or_neither",
        "food_intake_items",
        "(entered_quantity IS NULL) = (entered_measure IS NULL)",
    )
    op.create_check_constraint(
        "ck_food_intake_items_entered_quantity_positive",
        "food_intake_items",
        "entered_quantity > 0",
    )

    op.add_column(
        "food_outflow_items",
        sa.Column("entered_quantity", sa.Numeric(10, 3), nullable=True),
    )
    op.add_column(
        "food_outflow_items",
        sa.Column("entered_measure", entry_measure, nullable=True),
    )
    op.create_check_constraint(
        "ck_food_outflow_items_entered_both_or_neither",
        "food_outflow_items",
        "(entered_quantity IS NULL) = (entered_measure IS NULL)",
    )
    op.create_check_constraint(
        "ck_food_outflow_items_entered_quantity_positive",
        "food_outflow_items",
        "entered_quantity > 0",
    )


def downgrade() -> None:
    """Drop the entered quantities, food_measure_weights and the entrymeasure enum."""
    op.drop_constraint(
        "ck_food_outflow_items_entered_quantity_positive",
        "food_outflow_items",
        type_="check",
    )
    op.drop_constraint(
        "ck_food_outflow_items_entered_both_or_neither",
        "food_outflow_items",
        type_="check",
    )
    op.drop_column("food_outflow_items", "entered_measure")
    op.drop_column("food_outflow_items", "entered_quantity")

    op.drop_constraint(
        "ck_food_intake_items_entered_quantity_positive",
        "food_intake_items",
        type_="check",
    )
    op.drop_constraint(
        "ck_food_intake_items_entered_both_or_neither",
        "food_intake_items",
        type_="check",
    )
    op.drop_column("food_intake_items", "entered_measure")
    op.drop_column("food_intake_items", "entered_quantity")

    op.drop_table("food_measure_weights")
    entry_measure.drop(op.get_bind(), checkfirst=False)
