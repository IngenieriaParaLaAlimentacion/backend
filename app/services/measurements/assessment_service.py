import math
from dataclasses import dataclass
from datetime import date, datetime

from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.measurement import AlertSeverity, AlertType
from app.domain.measurement_assessment import (
    INDICATOR_LABELS,
    AssessmentAlertDomain,
    AssessmentDomain,
    AssessmentStatus,
    Indicator,
    StatureMethod,
)
from app.domain.subject import Sex
from app.models.measurements.measurement import Measurement
from app.models.subjects.subject import Subject
from app.reference_data.growth_reference import (
    ADULT_CLASSIFICATION_LABELS,
    FIRST_BMI_MONTH,
    LMS_TAIL_LIMIT,
    GrowthReference,
    IndicatorReference,
    ReferenceRow,
    load_growth_reference,
)
from app.utils.dates import argentina_calendar_day, completed_months_between

# L is a fitted float that lands close to, but never exactly at, zero, where
# the LMS formula is undefined and its logarithmic form applies.
LAMBDA_ZERO_TOLERANCE = 1e-10

# WHO adult BMI cut-offs, in kg/m^2.
# https://www.who.int/data/gho/data/themes/topics/topic-details/GHO/body-mass-index
BMI_SEVERE_UNDERWEIGHT = 16.0
BMI_UNDERWEIGHT = 18.5
BMI_OVERWEIGHT = 25.0
BMI_OBESE = 30.0

_INFANT_INDICATORS = (Indicator.LENGTH_FOR_AGE, Indicator.WEIGHT_FOR_AGE)
_CHILD_INDICATORS = (Indicator.BMI_FOR_AGE, Indicator.HEIGHT_FOR_AGE)


@dataclass(frozen=True, slots=True)
class AssessmentInput:
    """Raw measurement and demographics for an anthropometric assessment."""

    sex: Sex
    birth_date: date
    measured_at: datetime
    weight_kg: float
    height_cm: float
    stature_method: StatureMethod | None

    @property
    def bmi(self) -> float:
        """Calculate BMI from the original, unrounded values."""
        return self.weight_kg / (self.height_cm / 100) ** 2


def _reference_value(row: ReferenceRow, score: float) -> float:
    if abs(row.lmbda) < LAMBDA_ZERO_TOLERANCE:
        return row.median * math.exp(score * row.sigma)
    return row.median * math.exp(math.log1p(row.lmbda * row.sigma * score) / row.lmbda)


def _z_score(value: float, row: ReferenceRow, reference: IndicatorReference) -> float:
    ratio_log = math.log(value / row.median)
    if abs(row.lmbda) < LAMBDA_ZERO_TOLERANCE:
        score = ratio_log / row.sigma
    else:
        score = math.expm1(row.lmbda * ratio_log) / (row.lmbda * row.sigma)

    if reference.formula != "lms_extended" or abs(score) <= LMS_TAIL_LIMIT:
        return score

    # WHO extends the tails linearly with the distance between the last two
    # standard deviation curves.
    boundary_score = math.copysign(LMS_TAIL_LIMIT, score)
    inner_score = math.copysign(LMS_TAIL_LIMIT - 1, score)
    boundary = _reference_value(row, boundary_score)
    step = abs(boundary - _reference_value(row, inner_score))
    return boundary_score + (value - boundary) / step


def _stature(data: AssessmentInput, stature_table: IndicatorReference) -> float | None:
    if data.stature_method in (None, stature_table.stature_method):
        return data.height_cm
    offset = stature_table.alternate_method_offset_cm
    return None if offset is None else data.height_cm + offset


def _indicator_value(
    data: AssessmentInput,
    table: IndicatorReference,
    months: int,
    reference: GrowthReference,
) -> float | None:
    if table.indicator == Indicator.WEIGHT_FOR_AGE:
        return data.weight_kg
    stature_table: IndicatorReference | None = table
    if table.indicator == Indicator.BMI_FOR_AGE:
        # WHO computes BMI-for-age from the stature converted to the method
        # the height-for-age table of the same age expects.
        stature_table = reference.reference_for(Indicator.HEIGHT_FOR_AGE, months)
    if stature_table is None:
        return None
    stature = _stature(data, stature_table)
    if stature is None or stature <= 0:
        return None
    if table.indicator == Indicator.BMI_FOR_AGE:
        return data.weight_kg / (stature / 100) ** 2
    return stature


def _evaluate_pediatric(
    indicator: Indicator,
    data: AssessmentInput,
    months: int,
    reference: GrowthReference,
) -> AssessmentDomain:
    missing = AssessmentDomain(
        indicator, AssessmentStatus.INSUFFICIENT_DATA, reference.version
    )
    table = reference.reference_for(indicator, months)
    if table is None:
        return missing
    value = _indicator_value(data, table, months, reference)
    if value is None or not math.isfinite(value) or value <= 0:
        return missing
    score = _z_score(value, table.rows_by_age[(data.sex, months)], table)
    if not math.isfinite(score):
        return missing
    band = next(band for band in table.bands if band.contains(score))
    alert = None
    if band.severity is not None:
        detail = f"{INDICATOR_LABELS[indicator]}: {band.label} (Z {score:.2f})"
        alert = AssessmentAlertDomain(band.severity, detail)
    return AssessmentDomain(
        indicator,
        AssessmentStatus.EVALUATED,
        reference.version,
        classification=band.classification,
        classification_label=band.label,
        z_score=score,
        alert=alert,
    )


def _adult_category(bmi: float) -> tuple[str, AssessmentAlertDomain | None]:
    if bmi < BMI_SEVERE_UNDERWEIGHT:
        return AlertType.SEVERE_UNDERWEIGHT.value, AssessmentAlertDomain(
            AlertSeverity.CRITICAL, f"IMC {bmi:.1f} < 16: delgadez severa."
        )
    if bmi < BMI_UNDERWEIGHT:
        return AlertType.UNDERWEIGHT.value, AssessmentAlertDomain(
            AlertSeverity.HIGH, f"IMC {bmi:.1f} < 18.5: delgadez."
        )
    if bmi >= BMI_OBESE:
        return AlertType.OBESE.value, AssessmentAlertDomain(
            AlertSeverity.HIGH, f"IMC {bmi:.1f} ≥ 30: obesidad."
        )
    if bmi >= BMI_OVERWEIGHT:
        return AlertType.OVERWEIGHT.value, AssessmentAlertDomain(
            AlertSeverity.MEDIUM, f"IMC {bmi:.1f} ≥ 25: sobrepeso."
        )
    return "normal", None


def _evaluate_adult(data: AssessmentInput, version: str) -> AssessmentDomain:
    indicator = Indicator.ADULT_BMI
    if data.height_cm <= 0 or not math.isfinite(data.bmi) or data.bmi <= 0:
        return AssessmentDomain(indicator, AssessmentStatus.INSUFFICIENT_DATA, version)
    classification, alert = _adult_category(data.bmi)
    return AssessmentDomain(
        indicator,
        AssessmentStatus.EVALUATED,
        version,
        classification=classification,
        classification_label=ADULT_CLASSIFICATION_LABELS[classification],
        alert=alert,
    )


def evaluate_measurement(
    data: AssessmentInput, reference: GrowthReference
) -> tuple[AssessmentDomain, ...]:
    """Evaluate a measurement against every indicator."""
    measured_day = argentina_calendar_day(data.measured_at)
    if measured_day < data.birth_date:
        return tuple(
            AssessmentDomain(
                indicator, AssessmentStatus.INSUFFICIENT_DATA, reference.version
            )
            for indicator in Indicator
        )
    months = completed_months_between(data.birth_date, measured_day)
    if months < FIRST_BMI_MONTH:
        applicable = _INFANT_INDICATORS
    elif months <= reference.pediatric_max_month:
        applicable = _CHILD_INDICATORS
    else:
        applicable = (Indicator.ADULT_BMI,)

    results = []
    for indicator in Indicator:
        if indicator not in applicable:
            result = AssessmentDomain(
                indicator, AssessmentStatus.NOT_APPLICABLE, reference.version
            )
        elif indicator == Indicator.ADULT_BMI:
            result = _evaluate_adult(data, reference.version)
        else:
            result = _evaluate_pediatric(indicator, data, months, reference)
        results.append(result)
    return tuple(results)


def alerts_from(
    assessments: tuple[AssessmentDomain, ...],
) -> list[tuple[AlertType, AlertSeverity, str]]:
    """Return one (alert_type, severity, detail) per indicator that alerts."""
    return [
        (AlertType(result.classification), result.alert.severity, result.alert.detail)
        for result in assessments
        if result.alert is not None
    ]


async def refresh_measurement_evaluation(
    uow: IUnitOfWork,
    measurement: Measurement,
    subject: Subject,
    *,
    created: bool = False,
) -> tuple[AssessmentDomain, ...]:
    """Store the assessments and their alerts in the caller's transaction."""
    data = AssessmentInput(
        sex=Sex(subject.sex),
        birth_date=subject.birth_date,
        measured_at=measurement.measured_at,
        weight_kg=measurement.weight_kg,
        height_cm=measurement.height_cm,
        stature_method=measurement.stature_method,
    )
    results = evaluate_measurement(data, load_growth_reference())
    await uow.measurement_assessment_repo.upsert(measurement.id, results)
    alerts = alerts_from(results)
    if not created:
        await uow.measurement_alert_repo.replace_for_measurement(measurement, alerts)
    elif alerts:
        measurement.alerts = await uow.measurement_alert_repo.create_bulk(
            measurement.id, alerts
        )
    return results
