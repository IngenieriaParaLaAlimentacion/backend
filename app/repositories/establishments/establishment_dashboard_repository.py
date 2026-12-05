from collections.abc import AsyncIterator
from uuid import UUID

from sqlalchemy import Row, asc, case, desc, distinct, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app.domain.establishment_dashboard import (
    EstablishmentFieldWorkerListingParams,
    EstablishmentSubjectListingParams,
)
from app.domain.measurement import STATURE_ALERT_TYPES, AlertSeverity
from app.domain.measurement_assessment import AssessmentStatus
from app.models.auth.user import User
from app.models.auth.user_establishment import UserEstablishment
from app.models.establishments.establishment import Establishment
from app.models.food_intakes.food_intake import FoodIntake
from app.models.food_outflows.food_outflow import FoodOutflow
from app.models.measurements.measurement import Measurement
from app.models.measurements.measurement_alert import MeasurementAlert
from app.models.measurements.measurement_assessment import MeasurementAssessment
from app.models.subjects.subject import Subject
from app.repositories.establishments.constants import (
    AGE_MONTHS,
    SUBJECT_SORT_CLAUSES,
)
from app.repositories.measurements.measurement_assessment_repository import (
    evaluated_assessment,
)
from app.repositories.subjects.subject_repository import subject_search_condition
from app.utils.db import ilike_condition


class EstablishmentDashboardRepository:
    """Aggregation queries backing the per-establishment dashboard."""

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _field_worker_search_condition(search: str | None):
        """Case-insensitive name/last-name/email match for ``search``, or None."""
        if not search:
            return None
        return or_(
            ilike_condition(User.name, search),
            ilike_condition(User.last_name, search),
            ilike_condition(User.email, search),
        )

    @staticmethod
    def _measurements_taken_here(establishment_id: UUID):
        """Correlated subquery: how many measurements the user took here.

        Correlated on User so it re-evaluates per row of the outer query,
        yielding the count for the user being listed rather than a global one.
        """
        return (
            select(func.count(Measurement.id))
            .where(
                Measurement.establishment_id == establishment_id,
                Measurement.responsible_id == User.id,
            )
            .correlate(User)
            .scalar_subquery()
        )

    @staticmethod
    def _last_measured_here(establishment_id: UUID):
        """Correlated subquery: when the user last measured here, or NULL.

        NULL for users enrolled at the establishment who never measured there,
        which the service surfaces as an absence rather than a placeholder date.
        """
        return (
            select(func.max(Measurement.measured_at))
            .where(
                Measurement.establishment_id == establishment_id,
                Measurement.responsible_id == User.id,
            )
            .correlate(User)
            .scalar_subquery()
        )

    @classmethod
    def _restrict_to_enrolled(
        cls,
        query,
        establishment_id: UUID,
        params: EstablishmentFieldWorkerListingParams,
    ):
        """Narrow a query to the users enrolled here under the asked-for status.

        Applied identically to the page and count queries so the total always
        describes exactly the rows being paginated.
        """
        query = query.join(
            UserEstablishment, UserEstablishment.user_id == User.id
        ).where(
            UserEstablishment.establishment_id == establishment_id,
            UserEstablishment.status.in_(params.relation_status),
        )
        condition = cls._field_worker_search_condition(params.search)
        return query if condition is None else query.where(condition)

    @classmethod
    def _field_worker_page_query(
        cls, establishment_id: UUID, params: EstablishmentFieldWorkerListingParams
    ):
        """One row per enrolled user: the user, their relation status, and the
        activity they accumulated at this establishment."""
        return cls._restrict_to_enrolled(
            select(
                User,
                UserEstablishment.status.label("relation_status"),
                cls._measurements_taken_here(establishment_id).label(
                    "measurement_count"
                ),
                cls._last_measured_here(establishment_id).label("last_measured_at"),
            ),
            establishment_id,
            params,
        )

    @classmethod
    def _field_worker_count_query(
        cls, establishment_id: UUID, params: EstablishmentFieldWorkerListingParams
    ):
        """How many users the page query matches in total, ignoring the window."""
        return cls._restrict_to_enrolled(
            select(func.count()).select_from(User), establishment_id, params
        )

    @staticmethod
    def _latest_per_subject(establishment_id: UUID | None = None):
        """Subquery: id and establishment_id of each subject's most recent
        measurement at each establishment, or only at ``establishment_id``
        when given.

        Uses Postgres DISTINCT ON, whose distinct expression must lead the
        ORDER BY; ``id`` breaks ties between measurements sharing ``measured_at``
        so the pick is deterministic. Selecting only the ids (rather than the
        whole entity) lets callers join it and then order the outer query
        freely, which DISTINCT ON would otherwise forbid.
        """
        query = (
            select(
                Measurement.id.label("id"),
                Measurement.establishment_id.label("establishment_id"),
            )
            .distinct(Measurement.establishment_id, Measurement.subject_id)
            .order_by(
                Measurement.establishment_id,
                Measurement.subject_id,
                desc(Measurement.measured_at),
                desc(Measurement.id),
            )
        )
        if establishment_id is not None:
            query = query.where(Measurement.establishment_id == establishment_id)
        return query.subquery()

    async def get_metrics(self, establishment_id: UUID) -> Row:
        """Return one row of aggregated metrics over each subject's latest
        measurement at this establishment.

        Averages are None when the establishment has no measurements, which the
        service surfaces as an explicit empty state rather than zeros.
        """
        latest = self._latest_per_subject(establishment_id)
        result = await self.db.execute(
            select(
                func.count().label("subject_count"),
                func.max(Measurement.measured_at).label("last_measured_at"),
                func.avg(Measurement.height_cm).label("avg_height_cm"),
                func.avg(Measurement.weight_kg).label("avg_weight_kg"),
                func.avg(Measurement.bmi).label("avg_bmi"),
                func.avg(AGE_MONTHS).label("avg_age_months"),
            )
            .select_from(latest)
            .join(Measurement, Measurement.id == latest.c.id)
            .join(Subject, Measurement.subject_id == Subject.id)
        )
        return result.one()

    async def get_last_movement_dates(self, establishment_id: UUID) -> Row:
        """Return the most recent intake and outflow dates, None where absent.

        Independent of the measurement metrics: an establishment may hold food
        before any subject is registered.
        """
        result = await self.db.execute(
            select(
                select(func.max(FoodIntake.occurred_at))
                .where(FoodIntake.establishment_id == establishment_id)
                .scalar_subquery()
                .label("last_intake_at"),
                select(func.max(FoodOutflow.occurred_at))
                .where(FoodOutflow.establishment_id == establishment_id)
                .scalar_subquery()
                .label("last_outflow_at"),
            )
        )
        return result.one()

    async def count_measurements(self, establishment_id: UUID) -> int:
        """Return the total number of measurements ever taken here."""
        result = await self.db.execute(
            select(func.count())
            .select_from(Measurement)
            .where(Measurement.establishment_id == establishment_id)
        )
        return result.scalar_one()

    @staticmethod
    def _summary_alerts(latest):
        """Subquery: the alert that summarizes each of the ``latest`` measurements.

        A measurement can raise one alert per indicator, so counting all of them
        would count a subject more than once. The order matches
        ``status_from_alerts``.
        """
        severity_rank = case(
            (MeasurementAlert.severity == AlertSeverity.CRITICAL, 3),
            (MeasurementAlert.severity == AlertSeverity.HIGH, 2),
            else_=1,
        )
        return (
            select(
                MeasurementAlert.measurement_id,
                MeasurementAlert.alert_type,
                MeasurementAlert.severity,
            )
            .where(MeasurementAlert.measurement_id.in_(select(latest.c.id)))
            .distinct(MeasurementAlert.measurement_id)
            .order_by(
                MeasurementAlert.measurement_id,
                severity_rank.desc(),
                MeasurementAlert.alert_type.in_(STATURE_ALERT_TYPES),
                MeasurementAlert.alert_type,
            )
            .subquery()
        )

    @staticmethod
    def _status_distribution_query(latest, summary, columns: list):
        """Build the status-count query shared by the single-establishment and
        all-establishments distributions.

        ``columns`` are both selected and grouped by -- e.g. just
        ``(alert_type, severity)`` when ``latest`` is already scoped to one
        establishment, or ``(establishment_id, alert_type, severity)`` when
        it spans every establishment.

        The join to alerts is an OUTER join on purpose: subjects whose latest
        measurement raised no alert are the healthy ones, and a plain join
        would drop them from the distribution entirely. They come back with a
        NULL alert_type, which the service maps to NutritionalStatus.NORMAL.
        """
        return (
            select(*columns, func.count().label("count"))
            .select_from(latest)
            .outerjoin(summary, summary.c.measurement_id == latest.c.id)
            .group_by(*columns)
        )

    async def get_status_distribution(self, establishment_id: UUID) -> list[Row]:
        """Return (alert_type, severity, count) over each subject's latest
        measurement at this establishment."""
        latest = self._latest_per_subject(establishment_id)
        summary = self._summary_alerts(latest)
        query = self._status_distribution_query(
            latest, summary, [summary.c.alert_type, summary.c.severity]
        )
        result = await self.db.execute(query)
        return list(result.all())

    async def get_status_distribution_for_all(self) -> list[Row]:
        """Return (establishment_id, alert_type, severity, count) over each
        subject's latest measurement at each establishment, across every
        establishment, in a single grouped query."""
        latest = self._latest_per_subject()
        summary = self._summary_alerts(latest)
        query = self._status_distribution_query(
            latest,
            summary,
            [latest.c.establishment_id, summary.c.alert_type, summary.c.severity],
        )
        result = await self.db.execute(query)
        return list(result.all())

    async def get_assessment_distribution(
        self, establishment_id: UUID
    ) -> tuple[int, int, list[Row]]:
        """Return total subjects, unique at-risk subjects, and evaluated groups."""
        latest_scope = self._latest_per_subject(establishment_id)
        latest = select(latest_scope.c.id).cte("latest_measurements")
        assessment = MeasurementAssessment
        evaluated = (
            select(
                latest.c.id,
                assessment.indicator,
                assessment.classification,
                assessment.alert_severity,
            )
            .join(assessment, assessment.measurement_id == latest.c.id)
            .where(assessment.status == AssessmentStatus.EVALUATED)
            .cte("evaluated")
        )
        totals = select(
            func.count(distinct(evaluated.c.id)).label("total"),
            func.count(distinct(evaluated.c.id))
            .filter(evaluated.c.alert_severity.is_not(None))
            .label("at_risk_count"),
        ).subquery()
        groups = (
            select(
                evaluated.c.indicator,
                evaluated.c.classification,
                # Every result of a classification carries the same severity.
                func.max(evaluated.c.alert_severity).label("severity"),
                func.count().label("count"),
            )
            .group_by(evaluated.c.indicator, evaluated.c.classification)
            .subquery()
        )
        result = await self.db.execute(
            select(totals, groups).select_from(totals.outerjoin(groups, true()))
        )
        rows = list(result.all())
        return (
            rows[0].total,
            rows[0].at_risk_count,
            [row for row in rows if row.indicator is not None],
        )

    @classmethod
    def _subject_listing_query(
        cls,
        establishment_id: UUID,
        params: EstablishmentSubjectListingParams,
    ):
        """Build the filtered, ordered subject-listing query for this establishment.

        Returns the ``(measurement, measurement_count)`` query already filtered
        and ordered, plus the matching count query. Shared by the paginated
        listing and the export so both always resolve the same rows in the same
        order; only the limit/offset window differs.

        This one cannot go through ``execute_paginated_rows``: the base query is
        built on the DISTINCT ON subquery from ``_latest_per_subject``, so the
        joins have to be assembled here.
        """
        latest = cls._latest_per_subject(establishment_id)
        measurement_count = (
            select(func.count(Measurement.id))
            .where(
                Measurement.establishment_id == establishment_id,
                Measurement.subject_id == Subject.id,
            )
            .correlate(Subject)
            .scalar_subquery()
        )

        base_query = (
            select(Measurement, measurement_count.label("measurement_count"))
            .select_from(latest)
            .join(Measurement, Measurement.id == latest.c.id)
            .join(Subject, Measurement.subject_id == Subject.id)
            .join(Establishment, Measurement.establishment_id == Establishment.id)
            .options(
                contains_eager(Measurement.subject),
                contains_eager(Measurement.establishment),
            )
        )
        count_query = (
            select(func.count())
            .select_from(latest)
            .join(Measurement, Measurement.id == latest.c.id)
            .join(Subject, Measurement.subject_id == Subject.id)
        )

        condition = subject_search_condition(params.search)
        if condition is not None:
            base_query = base_query.where(condition)
            count_query = count_query.where(condition)

        if params.indicator is not None:
            assessment_match = evaluated_assessment(
                Measurement.id,
                indicator=params.indicator,
                classification=params.classification,
            )
            base_query = base_query.where(assessment_match)
            count_query = count_query.where(assessment_match)

        order_by = SUBJECT_SORT_CLAUSES[params.sort_order]
        return base_query.order_by(order_by, asc(Subject.id)), count_query

    async def get_subject_listing(
        self,
        establishment_id: UUID,
        limit: int,
        offset: int,
        params: EstablishmentSubjectListingParams,
    ) -> tuple[list[Row], int]:
        """Return a paginated list of the subjects attending this establishment.

        One row per subject, carrying their most recent measurement here plus
        how many measurements they have at this establishment. ``search``
        behaves exactly as in the general subject listing.
        """
        base_query, count_query = self._subject_listing_query(establishment_id, params)
        total = (await self.db.execute(count_query)).scalar_one()
        rows = await self.db.execute(base_query.limit(limit).offset(offset))
        return list(rows.all()), total

    async def stream_for_export(
        self,
        establishment_id: UUID,
        params: EstablishmentSubjectListingParams,
    ) -> AsyncIterator[Row]:
        """Stream every subject attending this establishment, unpaginated.

        Shares its query with ``get_subject_listing``, so an export always
        carries the same rows in the same order as the listing it was launched
        from. The caller's transaction must stay open for the whole iteration.
        """
        base_query, _ = self._subject_listing_query(establishment_id, params)
        result = await self.db.stream(base_query.execution_options(yield_per=1000))
        async for row in result:
            yield row

    async def count_for_export(
        self,
        establishment_id: UUID,
        params: EstablishmentSubjectListingParams,
    ) -> int:
        """Return how many subjects the listing matches here, fetching none."""
        _, count_query = self._subject_listing_query(establishment_id, params)
        return (await self.db.execute(count_query)).scalar_one()

    async def get_field_worker_listing(
        self,
        establishment_id: UUID,
        limit: int,
        offset: int,
        params: EstablishmentFieldWorkerListingParams,
    ) -> tuple[list[Row], int]:
        """Return a paginated list of the users enrolled in this establishment,
        with how many measurements each has taken here and when they last did.
        """
        count_query = self._field_worker_count_query(establishment_id, params)
        base_query = self._field_worker_page_query(establishment_id, params)

        total = (await self.db.execute(count_query)).scalar_one()
        rows = await self.db.execute(
            base_query.order_by(asc(User.last_name), asc(User.id))
            .limit(limit)
            .offset(offset)
        )
        return list(rows.all()), total
