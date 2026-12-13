"""drop whole produce densities

Revision ID: 2c154559a5fb
Revises: c4e7a2d9f1b3
Create Date: 2026-12-06 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "2c154559a5fb"
down_revision: Union[str, Sequence[str], None] = "c4e7a2d9f1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# food code -> (density_g_ml, FAO/INFOODS source, source_ref) removed from the seed.
_DENSITIES = {
    "papa_cruda": ("0.59", "FAO/INFOODS Density DB v2.0 (KEN)", "Potato, english, raw"),
    "batata_cruda": ("0.44", "FAO/INFOODS Density DB v2.0 (KEN)", "Sweet potato, raw"),
    "cebolla_cruda": ("0.55", "FAO/INFOODS Density DB v2.0 (RC)", "Onions, raw, cubed"),
    "choclo_crudo": (
        "0.61",
        "FAO/INFOODS Density DB v2.0 (KEN)",
        "Corn/maize, green, sweet corn, raw",
    ),
    "mandioca_cruda": ("0.63", "FAO/INFOODS Density DB v2.0 (KEN)", "Cassava, raw"),
}


def upgrade() -> None:
    """Delete the density of the whole produce foods no longer in the seed."""
    # The seed only upserts, so a row removed from the CSV must be deleted here.
    op.execute(
        sa.text(
            "DELETE FROM food_equivalences e USING foods f "
            "WHERE e.food_id = f.id AND e.kind = 'density_g_ml' "
            "AND f.code IN :codes"
        ).bindparams(sa.bindparam("codes", tuple(_DENSITIES), expanding=True))
    )


def downgrade() -> None:
    """Restore the deleted densities for the foods that exist."""
    for code, (value, source, source_ref) in _DENSITIES.items():
        op.execute(
            sa.text(
                "INSERT INTO food_equivalences "
                "(id, food_id, kind, value, source, source_ref, match_type) "
                "SELECT gen_random_uuid(), f.id, 'density_g_ml'::equivalencekind, "
                "CAST(:value AS numeric), :source, :source_ref, "
                "'direct'::equivalencematchtype FROM foods f WHERE f.code = :code "
                "ON CONFLICT (food_id, kind) DO NOTHING"
            ).bindparams(value=value, source=source, source_ref=source_ref, code=code)
        )
