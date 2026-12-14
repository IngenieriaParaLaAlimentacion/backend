from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from app.domain.common_domains import IdentifierRefDomain, normalize_optional_str
from app.domain.measurement_assessment import AssessmentDomain, Indicator, StatureMethod
from app.domain.subject import Sex


class MeasurementSortOrder(StrEnum):
    """Sort orders accepted by the measurement listing."""

    DATE_DESC = "date_desc"
    DATE_ASC = "date_asc"
    WEIGHT_DESC = "weight_desc"
    WEIGHT_ASC = "weight_asc"
    HEIGHT_DESC = "height_desc"
    HEIGHT_ASC = "height_asc"


class EvolutionOrder(StrEnum):
    """Chronological order for a subject's anthropometric evolution series."""

    OLDEST_FIRST = "oldest_first"
    NEWEST_FIRST = "newest_first"


class AlertType(StrEnum):
    SEVERELY_WASTED = "severely_wasted"
    WASTED = "wasted"
    OVERWEIGHT = "overweight"
    OBESE = "obese"
    SEVERE_UNDERWEIGHT = "severe_underweight"
    UNDERWEIGHT = "underweight"
    OVERWEIGHT_RISK = "overweight_risk"
    SEVERELY_STUNTED = "severely_stunted"
    STUNTED = "stunted"
    SEVERELY_LOW_WEIGHT_FOR_AGE = "severely_low_weight_for_age"
    LOW_WEIGHT_FOR_AGE = "low_weight_for_age"


class AlertSeverity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"


class NutritionalStatus(StrEnum):
    """Nutritional classification carried by a single measurement.

    Unlike AlertType this includes NORMAL, because a measurement that raised no
    alert still has a clinical reading -- it is the healthy one. Absence of a
    measurement is not a status: callers represent that as None.
    """

    NORMAL = "normal"
    OVERWEIGHT = "overweight"
    OBESE = "obese"
    WASTED = "wasted"
    SEVERELY_WASTED = "severely_wasted"
    UNDERWEIGHT = "underweight"
    SEVERE_UNDERWEIGHT = "severe_underweight"
    OVERWEIGHT_RISK = "overweight_risk"
    SEVERELY_STUNTED = "severely_stunted"
    STUNTED = "stunted"
    SEVERELY_LOW_WEIGHT_FOR_AGE = "severely_low_weight_for_age"
    LOW_WEIGHT_FOR_AGE = "low_weight_for_age"


ALERT_TO_STATUS: dict[AlertType, NutritionalStatus] = {
    AlertType.SEVERELY_WASTED: NutritionalStatus.SEVERELY_WASTED,
    AlertType.WASTED: NutritionalStatus.WASTED,
    AlertType.OVERWEIGHT: NutritionalStatus.OVERWEIGHT,
    AlertType.OBESE: NutritionalStatus.OBESE,
    AlertType.SEVERE_UNDERWEIGHT: NutritionalStatus.SEVERE_UNDERWEIGHT,
    AlertType.UNDERWEIGHT: NutritionalStatus.UNDERWEIGHT,
    AlertType.OVERWEIGHT_RISK: NutritionalStatus.OVERWEIGHT_RISK,
    AlertType.SEVERELY_STUNTED: NutritionalStatus.SEVERELY_STUNTED,
    AlertType.STUNTED: NutritionalStatus.STUNTED,
    AlertType.SEVERELY_LOW_WEIGHT_FOR_AGE: (
        NutritionalStatus.SEVERELY_LOW_WEIGHT_FOR_AGE
    ),
    AlertType.LOW_WEIGHT_FOR_AGE: NutritionalStatus.LOW_WEIGHT_FOR_AGE,
}

STATUS_TO_SEVERITY: dict[NutritionalStatus, AlertSeverity | None] = {
    NutritionalStatus.NORMAL: None,
    NutritionalStatus.OVERWEIGHT: AlertSeverity.MEDIUM,
    NutritionalStatus.OBESE: AlertSeverity.HIGH,
    NutritionalStatus.WASTED: AlertSeverity.HIGH,
    NutritionalStatus.SEVERELY_WASTED: AlertSeverity.CRITICAL,
    NutritionalStatus.UNDERWEIGHT: AlertSeverity.HIGH,
    NutritionalStatus.SEVERE_UNDERWEIGHT: AlertSeverity.CRITICAL,
    NutritionalStatus.OVERWEIGHT_RISK: AlertSeverity.MEDIUM,
    NutritionalStatus.SEVERELY_STUNTED: AlertSeverity.CRITICAL,
    NutritionalStatus.STUNTED: AlertSeverity.HIGH,
    NutritionalStatus.SEVERELY_LOW_WEIGHT_FOR_AGE: AlertSeverity.CRITICAL,
    NutritionalStatus.LOW_WEIGHT_FOR_AGE: AlertSeverity.HIGH,
}

# Ranks severities so callers can pick the worst one present. Higher wins.
SEVERITY_RANK: dict[AlertSeverity | None, int] = {
    None: 0,
    AlertSeverity.MEDIUM: 1,
    AlertSeverity.HIGH: 2,
    AlertSeverity.CRITICAL: 3,
}


# A measurement can raise one alert per indicator. The most severe one comes
# first, and on a tie the weight or BMI reading goes before the stature one.
STATURE_ALERT_TYPES = (AlertType.SEVERELY_STUNTED, AlertType.STUNTED)


def by_priority(alerts) -> list:
    """Order a measurement's alerts, the one that summarizes it first."""
    return sorted(
        alerts,
        key=lambda alert: (
            -SEVERITY_RANK[alert.severity],
            alert.alert_type in STATURE_ALERT_TYPES,
            alert.alert_type,
        ),
    )


def status_from_alerts(alerts) -> NutritionalStatus:
    """Return the nutritional status a measurement's alert list represents.

    An empty list means the measurement was taken and raised nothing, which is
    NORMAL. Callers holding no measurement at all must not call this.
    """
    if not alerts:
        return NutritionalStatus.NORMAL
    return ALERT_TO_STATUS[by_priority(alerts)[0].alert_type]


@dataclass
class AlertDomain:
    """A clinical alert generated from a single measurement."""

    id: UUID
    measurement_id: UUID
    alert_type: AlertType
    severity: AlertSeverity
    detail: str
    created_at: datetime

    @classmethod
    def from_db(cls, obj) -> "AlertDomain":
        """Build an AlertDomain from an ORM MeasurementAlert row."""
        return cls(
            id=obj.id,
            measurement_id=obj.measurement_id,
            alert_type=obj.alert_type,
            severity=obj.severity,
            detail=obj.detail,
            created_at=obj.created_at,
        )


def assessment_fields(obj, assessments: tuple[AssessmentDomain, ...] | None) -> dict:
    """Copy the stored stature method and the selected version's assessments."""
    return dict(
        stature_method=getattr(obj, "stature_method", None), assessments=assessments
    )


@dataclass
class MeasurementBase:
    """The anthropometric values one measurement records, with its alerts."""

    measured_at: datetime
    weight_kg: float
    height_cm: float
    bmi: float
    alerts: list[AlertDomain]
    observation: str | None = field(default=None, kw_only=True)

    stature_method: StatureMethod | None = field(default=None, kw_only=True)
    assessments: tuple[AssessmentDomain, ...] | None = field(default=None, kw_only=True)

    @classmethod
    def _base_kwargs(
        cls, obj, assessments: tuple[AssessmentDomain, ...] | None
    ) -> dict:
        """Copy the shared measurement values off an ORM Measurement."""
        return dict(
            measured_at=obj.measured_at,
            weight_kg=obj.weight_kg,
            height_cm=obj.height_cm,
            bmi=obj.bmi,
            alerts=[AlertDomain.from_db(a) for a in by_priority(obj.alerts)],
            observation=obj.observation,
            **assessment_fields(obj, assessments),
        )

    @classmethod
    def from_db(
        cls, obj, assessments: tuple[AssessmentDomain, ...] | None = None
    ) -> Self:
        """Build from an ORM Measurement with its alerts loaded.

        Subclasses that attach context references override this and feed
        ``_base_kwargs`` alongside their own fields.
        """
        return cls(**cls._base_kwargs(obj, assessments))


@dataclass
class MeasurementDomain:
    """A registered anthropometric measurement with its clinical alerts."""

    id: UUID
    subject_id: UUID
    responsible_id: UUID
    establishment_id: UUID
    weight_kg: float
    height_cm: float
    bmi: float
    measured_at: datetime
    created_at: datetime
    alerts: list[AlertDomain]
    observation: str | None = None
    stature_method: StatureMethod | None = None
    assessments: tuple[AssessmentDomain, ...] | None = None

    @classmethod
    def from_db(
        cls, obj, assessments: tuple[AssessmentDomain, ...] | None = None
    ) -> "MeasurementDomain":
        """Build a MeasurementDomain from ORM."""
        return cls(
            id=obj.id,
            subject_id=obj.subject_id,
            responsible_id=obj.responsible_id,
            establishment_id=obj.establishment_id,
            weight_kg=obj.weight_kg,
            height_cm=obj.height_cm,
            bmi=obj.bmi,
            measured_at=obj.measured_at,
            created_at=obj.created_at,
            alerts=[AlertDomain.from_db(a) for a in by_priority(obj.alerts)],
            observation=obj.observation,
            **assessment_fields(obj, assessments),
        )


@dataclass
class MeasurementListingParams:
    """Query parameters for a paginated measurement listing."""

    subject_id: UUID | None = None
    establishment_id: UUID | None = None
    city: str | None = None
    province: str | None = None
    responsible_id: UUID | None = None
    measured_from: datetime | None = None
    measured_to: datetime | None = None
    min_age: int | None = None
    max_age: int | None = None
    sort_order: MeasurementSortOrder = MeasurementSortOrder.DATE_DESC
    indicator: Indicator | None = None
    classification: str | None = None

    def __post_init__(self) -> None:
        self.city = normalize_optional_str(self.city)
        self.province = normalize_optional_str(self.province)


@dataclass
class SubjectRefDomain:
    """Minimal subject reference embedded in a measurement listing item."""

    id: UUID
    dni: int
    sex: Sex
    name: str
    last_name: str
    birth_date: date

    @classmethod
    def from_db(cls, obj) -> "SubjectRefDomain":
        return cls(
            id=obj.id,
            dni=obj.dni,
            sex=obj.sex,
            name=obj.name,
            last_name=obj.last_name,
            birth_date=obj.birth_date,
        )


@dataclass
class EstablishmentRefDomain:
    """Minimal establishment reference embedded in a measurement listing item."""

    id: UUID
    name: str
    city: str
    province: str

    @classmethod
    def from_db(cls, obj) -> "EstablishmentRefDomain":
        return cls(id=obj.id, name=obj.name, city=obj.city, province=obj.province)


@dataclass
class MeasurementSummaryDomain(MeasurementBase):
    """A single measurement reduced to its clinically relevant facts."""

    id: UUID
    establishment: EstablishmentRefDomain

    @classmethod
    def from_db(
        cls, obj, assessments: tuple[AssessmentDomain, ...] | None = None
    ) -> "MeasurementSummaryDomain":
        """Build from an ORM Measurement with establishment and alerts loaded."""
        return cls(
            **cls._base_kwargs(obj, assessments),
            id=obj.id,
            establishment=EstablishmentRefDomain.from_db(obj.establishment),
        )


@dataclass
class ResponsibleRefDomain(IdentifierRefDomain):
    """Minimal user reference for the responsible of a measurement."""

    last_name: str

    @classmethod
    def from_db(cls, obj) -> "ResponsibleRefDomain":
        return cls(id=obj.id, name=obj.name, last_name=obj.last_name)


@dataclass
class MeasurementListItemDomain(MeasurementBase):
    """An enriched measurement row for the listing view."""

    id: UUID
    subject: SubjectRefDomain
    establishment: EstablishmentRefDomain
    responsible: ResponsibleRefDomain

    @classmethod
    def from_db(
        cls, obj, assessments: tuple[AssessmentDomain, ...] | None = None
    ) -> "MeasurementListItemDomain":
        """Build a listing item from an ORM Measurement with loaded relations."""
        return cls(
            **cls._base_kwargs(obj, assessments),
            id=obj.id,
            subject=SubjectRefDomain.from_db(obj.subject),
            establishment=EstablishmentRefDomain.from_db(obj.establishment),
            responsible=ResponsibleRefDomain.from_db(obj.responsible),
        )
