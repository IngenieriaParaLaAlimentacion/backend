from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.measurement import AlertSeverity
from app.domain.measurement_assessment import (
    AssessmentAlertDomain,
    AssessmentDomain,
    AssessmentStatus,
    Indicator,
)
from app.models.measurements.measurement import Measurement
from app.models.measurements.measurement_assessment import MeasurementAssessment
from app.models.subjects.subject import Subject


def assessment_from_row(row: MeasurementAssessment) -> AssessmentDomain:
    """Convert a persisted assessment to a domain result."""
    return AssessmentDomain(
        indicator=Indicator(row.indicator),
        status=AssessmentStatus(row.status),
        reference_version=row.reference_version,
        classification=row.classification,
        classification_label=row.classification_label,
        z_score=row.z_score,
        alert=(
            AssessmentAlertDomain(AlertSeverity(row.alert_severity), row.alert_detail)
            if row.alert_severity is not None
            else None
        ),
    )


def in_indicator_order(
    assessments: Sequence[AssessmentDomain],
) -> tuple[AssessmentDomain, ...]:
    """Sort the outcomes of one measurement by indicator."""
    order = list(Indicator)
    return tuple(sorted(assessments, key=lambda result: order.index(result.indicator)))


def evaluated_assessment(
    measurement_id,
    *,
    indicator: Indicator,
    classification: str | None = None,
):
    """Match an evaluated indicator on the specified measurement."""
    conditions = [
        MeasurementAssessment.measurement_id == measurement_id,
        MeasurementAssessment.indicator == indicator,
        MeasurementAssessment.status == AssessmentStatus.EVALUATED,
    ]
    if classification is not None:
        conditions.append(MeasurementAssessment.classification == classification)
    return exists(select(1).where(*conditions))


def _missing_assessment(version: str):
    return select(func.count()).select_from(MeasurementAssessment).where(
        MeasurementAssessment.measurement_id == Measurement.id,
        MeasurementAssessment.reference_version == version,
    ).correlate(Measurement).scalar_subquery() < len(Indicator)


class MeasurementAssessmentRepository:
    """Persist and retrieve the assessments of measurements."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def upsert(
        self, measurement_id: UUID, assessments: Sequence[AssessmentDomain]
    ) -> None:
        """Store the supplied outcomes in the current transaction."""
        values = [
            {
                "measurement_id": measurement_id,
                "indicator": result.indicator,
                "status": result.status,
                "reference_version": result.reference_version,
                "classification": result.classification,
                "classification_label": result.classification_label,
                "z_score": result.z_score,
                "alert_severity": result.alert.severity if result.alert else None,
                "alert_detail": result.alert.detail if result.alert else None,
            }
            for result in assessments
        ]
        stmt = insert(MeasurementAssessment).values(values)
        await self.db.execute(
            stmt.on_conflict_do_update(
                constraint="pk_measurement_assessments",
                set_={
                    name: stmt.excluded[name]
                    for name in values[0]
                    if name not in ("measurement_id", "indicator")
                },
            )
        )

    async def list_for_measurements(
        self, ids: Sequence[UUID]
    ) -> dict[UUID, tuple[AssessmentDomain, ...]]:
        """Load the assessments of a batch of measurements."""
        if not ids:
            return {}
        stmt = select(MeasurementAssessment).where(
            MeasurementAssessment.measurement_id.in_(ids)
        )
        by_id = defaultdict(list)
        for row in (await self.db.scalars(stmt)).all():
            by_id[row.measurement_id].append(assessment_from_row(row))
        return {
            measurement_id: in_indicator_order(results)
            for measurement_id, results in by_id.items()
        }

    async def count_missing(self, version: str) -> int:
        """Count measurements without a complete evaluation for this version."""
        stmt = (
            select(func.count())
            .select_from(Measurement)
            .where(_missing_assessment(version))
        )
        return (await self.db.execute(stmt)).scalar_one()

    async def list_subjects_missing(
        self, version: str, after: UUID | None, limit: int
    ) -> Sequence[UUID]:
        """Page through subjects with at least one incomplete measurement."""
        missing = exists(
            select(1)
            .select_from(Measurement)
            .where(
                Measurement.subject_id == Subject.id,
                _missing_assessment(version),
            )
        )
        stmt = select(Subject.id).where(missing).order_by(Subject.id).limit(limit)
        if after is not None:
            stmt = stmt.where(Subject.id > after)
        return (await self.db.scalars(stmt)).all()

    async def list_missing_for_subject(
        self, version: str, subject_id: UUID
    ) -> Sequence[Measurement]:
        """List measurements to evaluate after locking their subject."""
        stmt = (
            select(Measurement)
            .where(
                Measurement.subject_id == subject_id,
                _missing_assessment(version),
            )
            .options(selectinload(Measurement.alerts))
            .order_by(Measurement.id)
        )
        return (await self.db.scalars(stmt)).all()
