from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.measurement import AlertSeverity


class Indicator(StrEnum):
    """Anthropometric indicators available for assessment."""

    LENGTH_FOR_AGE = "length_for_age"
    WEIGHT_FOR_AGE = "weight_for_age"
    BMI_FOR_AGE = "bmi_for_age"
    HEIGHT_FOR_AGE = "height_for_age"
    ADULT_BMI = "adult_bmi"


INDICATOR_LABELS = {
    Indicator.LENGTH_FOR_AGE: "Longitud para la edad",
    Indicator.WEIGHT_FOR_AGE: "Peso para la edad",
    Indicator.BMI_FOR_AGE: "IMC para la edad",
    Indicator.HEIGHT_FOR_AGE: "Talla para la edad",
    Indicator.ADULT_BMI: "IMC adulto",
}

CLASSIFICATION_LABELS = {
    "low": "Bajo",
    "high": "Alto",
    "normal": "Normal",
    "underweight": "Bajo peso",
    "severe_underweight": "Bajo peso severo",
    "overweight": "Sobrepeso",
    "obese": "Obesidad",
}


class AssessmentStatus(StrEnum):
    """Whether an indicator applies and could be assessed."""

    EVALUATED = "evaluated"
    INSUFFICIENT_DATA = "insufficient_data"
    NOT_APPLICABLE = "not_applicable"


class StatureMethod(StrEnum):
    """How the recorded length or height was measured."""

    RECUMBENT = "recumbent"
    STANDING = "standing"


@dataclass(frozen=True, slots=True)
class AssessmentAlertDomain:
    """An alert produced by an individual indicator."""

    severity: "AlertSeverity"
    detail: str


@dataclass(frozen=True, slots=True)
class AssessmentDomain:
    """The outcome for one indicator under a versioned reference."""

    indicator: Indicator
    status: AssessmentStatus
    classification: str | None = None
    z_score: float | None = None
    reference_version: str | None = None
    alert: AssessmentAlertDomain | None = None
