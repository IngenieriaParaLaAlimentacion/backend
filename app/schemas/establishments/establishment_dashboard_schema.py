from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.establishment import UserEstablishmentStatus
from app.domain.measurement import AlertSeverity, NutritionalStatus
from app.domain.measurement_assessment import Indicator
from app.domain.subject import Sex
from app.domain.user import UserStatus
from app.schemas.establishments.establishment_characterization_schema import (
    StoredCharacterization,
)
from app.schemas.establishments.establishment_schema import EstablishmentResponse
from app.schemas.measurements.measurement_schema import (
    MeasurementSnapshotBase,
)
from app.schemas.types import Latitude, Longitude, RoundedNullableFloat

# -- Response --


class EstablishmentMetricsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    subject_count: int
    measurement_count: int
    last_measured_at: datetime | None
    last_intake_at: datetime | None
    last_outflow_at: datetime | None
    avg_height_cm: RoundedNullableFloat
    avg_weight_kg: RoundedNullableFloat
    avg_bmi: RoundedNullableFloat
    avg_age_months: int | None


class StatusDistributionEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: NutritionalStatus
    severity: AlertSeverity | None
    count: int
    percentage: float


class EstablishmentAlertStatusResponse(BaseModel):
    """Overall nutritional alert state of an establishment.

    ``severity`` is the worst severity present among its subjects, not an average
    or a prevalence threshold: one critical case makes it ``critical`` even when
    most subjects are ``normal``. It is null when every subject is ``normal``.
    Show it next to ``at_risk_count`` and ``distribution``, not on its own.
    ``dominant_status`` is the most common status, and ties break towards the
    more severe one. ``at_risk_count`` counts the subjects whose status is not
    ``normal``.
    """

    model_config = ConfigDict(from_attributes=True)

    severity: AlertSeverity | None
    dominant_status: NutritionalStatus | None
    total_evaluated: int
    at_risk_count: int
    at_risk_percentage: float | None
    distribution: list[StatusDistributionEntryResponse]


class AssessmentDistributionEntryResponse(BaseModel):
    """Classification count and percentage for one indicator."""

    model_config = ConfigDict(from_attributes=True)

    classification: str
    classification_label: str
    severity: AlertSeverity | None
    count: int
    percentage: float


class IndicatorDistributionResponse(BaseModel):
    """The scoped population and classifications for an evaluated indicator."""

    model_config = ConfigDict(from_attributes=True)

    indicator: Indicator
    evaluated_count: int
    distribution: list[AssessmentDistributionEntryResponse]


class AssessmentSummaryResponse(BaseModel):
    """Risk across subjects and the distribution for each indicator."""

    model_config = ConfigDict(from_attributes=True)

    at_risk_count: int
    at_risk_percentage: float | None
    total_evaluated: int
    indicators: list[IndicatorDistributionResponse]


class EstablishmentDashboardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    establishment: EstablishmentResponse
    has_data: bool
    metrics: EstablishmentMetricsResponse
    alert_status: EstablishmentAlertStatusResponse
    assessment_summary: AssessmentSummaryResponse | None = None
    characterization: StoredCharacterization


class LatestMeasurementResponse(MeasurementSnapshotBase):
    """The subject's latest reading at the establishment being viewed."""

    id: UUID


class EstablishmentSubjectListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dni: int
    name: str
    last_name: str
    sex: Sex
    birth_date: date
    age_months: int
    measurement_count: int
    nutritional_status: NutritionalStatus
    latest_measurement: LatestMeasurementResponse


class EstablishmentFieldWorkerListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    last_name: str
    email: str
    user_status: UserStatus
    relation_status: UserEstablishmentStatus
    measurement_count: int
    last_measured_at: datetime | None


class EstablishmentMapItemResponse(BaseModel):
    """One establishment's location and rolled-up nutritional severity."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    latitude: Latitude
    longitude: Longitude
    has_data: bool
    severity: AlertSeverity | None
    dominant_status: NutritionalStatus | None


class EstablishmentMapResponse(BaseModel):
    """Every establishment's location and nutritional status, for the map."""

    establishments: list[EstablishmentMapItemResponse]
