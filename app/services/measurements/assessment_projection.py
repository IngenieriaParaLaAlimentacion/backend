from collections.abc import Iterable
from typing import TypeVar
from uuid import UUID

from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.establishment_dashboard import EstablishmentSubjectListingParams
from app.domain.measurement import MeasurementListingParams
from app.domain.measurement_assessment import AssessmentDomain, Indicator
from app.domain.subject import SubjectListingParams
from app.exceptions.domain_exceptions import FilterNotApplicableError
from app.reference_data.growth_reference import load_growth_reference

ListingParams = TypeVar(
    "ListingParams",
    MeasurementListingParams,
    SubjectListingParams,
    EstablishmentSubjectListingParams,
)


async def begin_assessment_read(uow: IUnitOfWork) -> None:
    """Keep the measurements and their assessments on one snapshot."""
    await uow.begin_consistent_read()


def assessment_filter_options() -> dict[Indicator, dict[str, str]]:
    """Return the classifications of each indicator with their labels."""
    reference = load_growth_reference()
    return {
        indicator: reference.classification_labels(indicator) for indicator in Indicator
    }


def validate_assessment_filters(params: ListingParams) -> ListingParams:
    """Reject a classification that does not belong to the filtered indicator."""
    if params.classification is None:
        return params
    if params.indicator is None:
        raise FilterNotApplicableError("Classification requires an indicator.")
    if params.classification not in assessment_filter_options()[params.indicator]:
        raise FilterNotApplicableError(
            "The classification does not belong to the selected indicator."
        )
    return params


async def assessments_by_id(
    uow: IUnitOfWork, ids: Iterable[UUID]
) -> dict[UUID, tuple[AssessmentDomain, ...]]:
    """Load the assessments of a batch of measurements in one query."""
    measurement_ids = list(ids)
    if not measurement_ids:
        return {}
    return await uow.measurement_assessment_repo.list_for_measurements(measurement_ids)
