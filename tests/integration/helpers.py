"""Helpers shared by several integration test modules."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.domain.food_catalog import EntryMeasure, EquivalenceKind, EquivalenceMatchType
from app.domain.subject import Sex
from app.models.food_catalog.food_equivalence import FoodEquivalence
from app.models.food_catalog.food_measure_weight import FoodMeasureWeight
from app.models.measurements.measurement_alert import MeasurementAlert
from app.reference_data.growth_reference import load_growth_reference
from app.services.measurements.assessment_service import (
    AssessmentInput,
    alerts_from,
    evaluate_measurement,
)
from tests.integration.urls import SURVEYS_URL


@dataclass
class Foods:
    rice: UUID  # "Arroz", kilogramos
    eggs: UUID  # "Huevo", unidades


def bmi_for(weight_kg: float, height_cm: float) -> float:
    """Body mass index for the given weight and height."""
    return weight_kg / (height_cm / 100) ** 2


def alerts_for(measurement, subject) -> list[MeasurementAlert]:
    """The alert rows the backend would derive for a seeded measurement."""
    data = AssessmentInput(
        sex=Sex(subject.sex),
        birth_date=subject.birth_date,
        measured_at=measurement.measured_at,
        weight_kg=measurement.weight_kg,
        height_cm=measurement.height_cm,
        stature_method=None,
    )
    results = evaluate_measurement(data, load_growth_reference())
    return [
        MeasurementAlert(
            measurement_id=measurement.id,
            alert_type=alert_type,
            severity=severity,
            detail=detail,
        )
        for alert_type, severity, detail in alerts_from(results)
    ]


def responses_url(survey_id, *parts) -> str:
    """Path of a survey's responses collection, extended with ``parts``."""
    segments = [SURVEYS_URL, str(survey_id), "responses"] + [str(p) for p in parts]
    return "/".join(segments)


def food_line(food_id, quantity, measure: str | None = None) -> dict:
    """A food movement request line, carrying ``measure`` only when one is given."""
    line = {"food_id": str(food_id), "quantity": str(quantity)}
    if measure is not None:
        line["measure"] = measure
    return line


def equivalence_row(food_id, kind, value: str) -> FoodEquivalence:
    """A food equivalence row with placeholder provenance."""
    return FoodEquivalence(
        food_id=food_id,
        kind=kind,
        value=Decimal(value),
        source="test",
        source_ref="test",
        match_type=EquivalenceMatchType.DIRECT,
    )


def measure_weight_row(food_id, measure, grams: str) -> FoodMeasureWeight:
    """A food measure weight row with placeholder provenance."""
    return FoodMeasureWeight(
        food_id=food_id,
        measure=EntryMeasure(measure),
        grams=Decimal(grams),
        source="test",
        source_ref="test",
        match_type=EquivalenceMatchType.DIRECT,
    )


async def seed_conversion_factors(
    food_id: UUID,
    *,
    density_g_ml: str | None = None,
    unit_weight_g: str | None = None,
    measure_grams: dict[str, str] | None = None,
) -> None:
    """Give a seeded food the equivalences and household grams a test needs."""
    from app.db.database import AsyncSessionLocal

    rows = [
        equivalence_row(food_id, kind, value)
        for kind, value in (
            (EquivalenceKind.DENSITY_G_ML, density_g_ml),
            (EquivalenceKind.UNIT_WEIGHT_G, unit_weight_g),
        )
        if value is not None
    ]
    rows += [
        measure_weight_row(food_id, measure, grams)
        for measure, grams in (measure_grams or {}).items()
    ]
    async with AsyncSessionLocal() as session:
        session.add_all(rows)
        await session.commit()
