from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from uuid import UUID

import structlog

from app.config.settings import settings
from app.core.interfaces.object_storage import IObjectStorage
from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.food_intake import RECEIPT_PHOTO_PREFIX, establishment_of
from app.domain.storage import (
    CleanupResult,
    EstablishmentStorageUsage,
    PhotoCleanupFilter,
    StorageUsage,
    StoredObject,
)
from app.domain.user import UserActor
from app.exceptions.domain_exceptions import ObjectStorageError, StorageUnavailableError
from app.utils.dates import ARGENTINA_TZ

logger = structlog.get_logger()

# Receipt confirmation saves the photo before it commits the intake that points
# to it: a photo this recent may belong to an intake that is still being saved.
_IN_PROGRESS_GRACE = timedelta(minutes=15)


class StorageAdminService:
    """Usage and cleanup of the receipt photos in external storage."""

    def __init__(self, uow: IUnitOfWork, storage: IObjectStorage) -> None:
        self.uow = uow
        self.storage = storage

    async def _list_photos(self) -> list[StoredObject]:
        """Return every receipt photo in storage.

        Raises:
            StorageUnavailableError: storage could not be listed.
        """
        try:
            # Storage, not the intakes table, is the source of truth: photos whose
            # intake was never saved are counted and cleaned as well.
            return await self.storage.list_objects(RECEIPT_PHOTO_PREFIX)
        except ObjectStorageError as exc:
            logger.warning("storage.list_failed", error_type=type(exc).__name__)
            raise StorageUnavailableError() from exc

    async def _select(self, cleanup_filter: PhotoCleanupFilter) -> list[StoredObject]:
        """Return the receipt photos a cleanup with this filter covers, leaving
        out those uploaded in the last 15 minutes."""
        settled_before = datetime.now(UTC) - _IN_PROGRESS_GRACE
        photos = [
            p for p in await self._list_photos() if p.last_modified < settled_before
        ]
        if cleanup_filter.establishment_id is not None:
            photos = [
                p
                for p in photos
                if establishment_of(p.key) == cleanup_filter.establishment_id
            ]
        if cleanup_filter.uploaded_before is not None:
            cutoff = datetime.combine(
                cleanup_filter.uploaded_before, time.min, ARGENTINA_TZ
            )
            photos = [p for p in photos if p.last_modified < cutoff]
        return photos

    async def get_usage(self) -> StorageUsage:
        """Return how many receipt photos storage holds and how much space they
        take, in total and per establishment (largest first), against the limit.

        Raises:
            StorageUnavailableError: storage could not be listed.
        """
        photos = await self._list_photos()
        per_establishment: dict[UUID | None, list[StoredObject]] = defaultdict(list)
        for photo in photos:
            per_establishment[establishment_of(photo.key)].append(photo)
        known = [e for e in per_establishment if e is not None]
        names = {
            e.id: e.name for e in await self.uow.establishment_repo.find_by_ids(known)
        }
        by_establishment = sorted(
            (
                EstablishmentStorageUsage(
                    establishment_id=establishment_id,
                    name=names.get(establishment_id),
                    photos=len(group),
                    bytes=sum(p.size for p in group),
                )
                for establishment_id, group in per_establishment.items()
            ),
            key=lambda usage: usage.bytes,
            reverse=True,
        )
        return StorageUsage(
            photos=len(photos),
            bytes=sum(p.size for p in photos),
            limit_bytes=settings.storage_limit_bytes,
            by_establishment=by_establishment,
        )

    async def preview_cleanup(
        self, cleanup_filter: PhotoCleanupFilter
    ) -> CleanupResult:
        """Return how many photos and bytes a cleanup with this filter would
        free, without deleting anything.

        Raises:
            StorageUnavailableError: storage could not be listed.
        """
        photos = await self._select(cleanup_filter)
        return CleanupResult(photos=len(photos), bytes=sum(p.size for p in photos))

    async def cleanup(
        self, cleanup_filter: PhotoCleanupFilter, actor: UserActor
    ) -> CleanupResult:
        """Delete the receipt photos this filter covers, keeping their intakes
        without a photo. Photos uploaded in the last 15 minutes are never deleted.

        Raises:
            StorageUnavailableError: storage could not be listed or reached.
        """
        # A snapshot: overlapping cleanups are safe, because detaching keys and
        # deleting objects are both idempotent.
        photos = await self._select(cleanup_filter)
        keys = [p.key for p in photos]
        # Detached and committed before deleting: a failed delete leaves files
        # with no intake, which the next cleanup picks up, rather than intakes
        # pointing at a file that is gone.
        await self.uow.food_intake_repo.clear_photo_keys(keys)
        await self.uow.commit()
        try:
            failed = set(await self.storage.delete(keys)) if keys else set()
        except ObjectStorageError as exc:
            logger.warning("storage.cleanup_failed", photos=len(keys))
            raise StorageUnavailableError() from exc
        freed = [p for p in photos if p.key not in failed]
        logger.info(
            "storage.cleanup",
            actor_id=str(actor.user_id),
            photos=len(freed),
            failed=len(failed),
        )
        return CleanupResult(
            photos=len(freed), bytes=sum(p.size for p in freed), failed=len(failed)
        )
