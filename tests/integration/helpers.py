"""Helpers shared by several integration test modules."""

from dataclasses import dataclass
from uuid import UUID

from tests.integration.urls import SURVEYS_URL


@dataclass
class Foods:
    rice: UUID  # "Arroz", kilogramos
    eggs: UUID  # "Huevo", unidades


def bmi_for(weight_kg: float, height_cm: float) -> float:
    """Body mass index for the given weight and height."""
    return weight_kg / (height_cm / 100) ** 2


def responses_url(survey_id, *parts) -> str:
    """Path of a survey's responses collection, extended with ``parts``."""
    segments = [SURVEYS_URL, str(survey_id), "responses"] + [str(p) for p in parts]
    return "/".join(segments)


async def seed_conversion_factors(
    food_id: UUID,
    *,
    density_g_ml: str | None = None,
    unit_weight_g: str | None = None,
    measure_grams: dict[str, str] | None = None,
) -> None:
    """Give a seeded food the equivalences and household grams a test needs."""
    from decimal import Decimal

    from app.db.database import AsyncSessionLocal
    from app.domain.food_catalog import (
        EntryMeasure,
        EquivalenceKind,
        EquivalenceMatchType,
    )
    from app.models.food_catalog.food_equivalence import FoodEquivalence
    from app.models.food_catalog.food_measure_weight import FoodMeasureWeight

    rows = [
        FoodEquivalence(
            food_id=food_id,
            kind=kind,
            value=Decimal(value),
            source="test",
            source_ref="test",
            match_type=EquivalenceMatchType.DIRECT,
        )
        for kind, value in (
            (EquivalenceKind.DENSITY_G_ML, density_g_ml),
            (EquivalenceKind.UNIT_WEIGHT_G, unit_weight_g),
        )
        if value is not None
    ]
    rows += [
        FoodMeasureWeight(
            food_id=food_id,
            measure=EntryMeasure(measure),
            grams=Decimal(grams),
            source="test",
            source_ref="test",
            match_type=EquivalenceMatchType.DIRECT,
        )
        for measure, grams in (measure_grams or {}).items()
    ]
    async with AsyncSessionLocal() as session:
        session.add_all(rows)
        await session.commit()
