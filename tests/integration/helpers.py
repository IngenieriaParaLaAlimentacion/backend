"""Helpers shared by several integration test modules."""

from dataclasses import dataclass
from uuid import UUID

from app.domain.subject import Sex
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
