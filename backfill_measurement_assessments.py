"""Evaluate the measurements that lack assessments for the current reference."""

import argparse
import asyncio
from uuid import UUID

from app.db.unit_of_work import UnitOfWork
from app.reference_data.growth_reference import REFERENCE_VERSION
from app.services.measurements.assessment_service import refresh_measurement_evaluation

SUBJECT_PAGE_SIZE = 100


async def backfill(*, apply: bool) -> int:
    """Report coverage and, when applying, evaluate the missing measurements."""
    async with UnitOfWork() as uow:
        missing = await uow.measurement_assessment_repo.count_missing(REFERENCE_VERSION)
    print(f"reference={REFERENCE_VERSION} missing_before={missing} apply={apply}")
    if not apply:
        return 0

    after: UUID | None = None
    processed = 0
    while True:
        async with UnitOfWork() as uow:
            subject_ids = await uow.measurement_assessment_repo.list_subjects_missing(
                REFERENCE_VERSION, after, SUBJECT_PAGE_SIZE
            )
        if not subject_ids:
            break

        for subject_id in subject_ids:
            async with UnitOfWork() as uow:
                subject = await uow.subject_repo.get_for_update(subject_id)
                if subject is None:
                    continue
                pending = (
                    await uow.measurement_assessment_repo.list_missing_for_subject(
                        REFERENCE_VERSION, subject_id
                    )
                )
                for measurement in pending:
                    await refresh_measurement_evaluation(uow, measurement, subject)
                await uow.commit()
                processed += len(pending)
        after = subject_ids[-1]

    async with UnitOfWork() as uow:
        remaining = await uow.measurement_assessment_repo.count_missing(
            REFERENCE_VERSION
        )
    print(f"evaluated={processed} missing_after={remaining}")
    return int(remaining != 0)


def main() -> int:
    """Run the requested coverage or backfill operation."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    return asyncio.run(backfill(apply=parser.parse_args().apply))


if __name__ == "__main__":
    raise SystemExit(main())
