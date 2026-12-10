import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.domain.storage import PhotoCleanupFilter, StoredObject
from app.domain.user import UserActor, UserRole
from app.exceptions.domain_exceptions import ObjectStorageError, StorageUnavailableError
from app.services.storage_admin_service import StorageAdminService

COMEDOR = uuid.uuid4()
MERENDERO = uuid.uuid4()
DELETED = uuid.uuid4()
ADMIN = UserActor(user_id=uuid.uuid4(), role=UserRole.ADMIN)
# 2026-09-10 00:00 in Argentina (UTC-3).
SEPT_10_ART = datetime(2026, 9, 10, 3, 0, tzinfo=timezone.utc)


def photo(establishment_id, size, uploaded_at=SEPT_10_ART, name=None):
    folder = establishment_id or "not-an-establishment"
    return StoredObject(
        key=f"food-intake-receipts/{folder}/{name or uuid.uuid4()}.jpg",
        size=size,
        last_modified=uploaded_at,
    )


def make_service(photos, deleted_failures=()):
    uow = AsyncMock()
    uow.establishment_repo.find_by_ids = AsyncMock(
        return_value=[
            SimpleNamespace(id=COMEDOR, name="Comedor"),
            SimpleNamespace(id=MERENDERO, name="Merendero"),
        ]
    )
    storage = AsyncMock()
    storage.list_objects = AsyncMock(return_value=photos)
    storage.delete = AsyncMock(return_value=list(deleted_failures))
    return StorageAdminService(uow, storage), uow, storage


async def test_usage_is_added_up_per_establishment_largest_first():
    photos = [
        photo(COMEDOR, 100),
        photo(MERENDERO, 400),
        photo(COMEDOR, 200),
        photo(DELETED, 50),
        photo(None, 10),
    ]
    service, _, _ = make_service(photos)

    usage = await service.get_usage()

    assert (usage.photos, usage.bytes, usage.limit_bytes) == (5, 760, 10 * 1024**3)
    assert [
        (u.establishment_id, u.name, u.photos, u.bytes) for u in usage.by_establishment
    ] == [
        (MERENDERO, "Merendero", 1, 400),
        (COMEDOR, "Comedor", 2, 300),
        (DELETED, None, 1, 50),
        (None, None, 1, 10),
    ]


@pytest.mark.parametrize(
    ("cleanup_filter", "expected"),
    [
        (PhotoCleanupFilter(establishment_id=COMEDOR), {"comedor-old", "comedor-new"}),
        # The day starts at midnight in Argentina, not in UTC.
        (PhotoCleanupFilter(uploaded_before=date(2026, 9, 10)), {"comedor-old"}),
        (
            PhotoCleanupFilter(
                uploaded_before=date(2026, 9, 11), establishment_id=MERENDERO
            ),
            {"merendero"},
        ),
    ],
    ids=["establishment", "uploaded_before", "both"],
)
async def test_preview_and_cleanup_cover_the_same_photos(cleanup_filter, expected):
    one_minute_before = SEPT_10_ART.replace(hour=2, minute=59)
    photos = [
        photo(COMEDOR, 100, one_minute_before, name="comedor-old"),
        photo(COMEDOR, 200, SEPT_10_ART, name="comedor-new"),
        photo(MERENDERO, 400, SEPT_10_ART, name="merendero"),
    ]
    sizes = {p.key: p.size for p in photos}
    service, uow, storage = make_service(photos)

    preview = await service.preview_cleanup(cleanup_filter)
    result = await service.cleanup(cleanup_filter, ADMIN)

    [deleted] = storage.delete.await_args.args
    assert {key.rsplit("/", 1)[1].removesuffix(".jpg") for key in deleted} == expected
    assert (preview.photos, preview.bytes) == (
        len(expected),
        sum(sizes[k] for k in deleted),
    )
    assert (result.photos, result.bytes) == (preview.photos, preview.bytes)
    uow.food_intake_repo.clear_photo_keys.assert_awaited_once_with(deleted)


async def test_photos_uploaded_in_the_last_15_minutes_are_left_out():
    now = datetime.now(timezone.utc)
    settled = photo(COMEDOR, 100, now - timedelta(minutes=16))
    recent = photo(COMEDOR, 300, now - timedelta(minutes=14))
    service, _, storage = make_service([settled, recent])

    preview = await service.preview_cleanup(PhotoCleanupFilter())
    await service.cleanup(PhotoCleanupFilter(), ADMIN)

    assert preview.photos == 1
    storage.delete.assert_awaited_once_with([settled.key])


async def test_photos_are_detached_and_committed_before_they_are_deleted():
    service, uow, storage = make_service([photo(COMEDOR, 100)])
    steps = []
    uow.food_intake_repo.clear_photo_keys.side_effect = lambda _: steps.append("detach")
    uow.commit.side_effect = lambda: steps.append("commit")
    storage.delete.side_effect = lambda _: steps.append("delete") or []

    await service.cleanup(PhotoCleanupFilter(), ADMIN)

    assert steps == ["detach", "commit", "delete"]


async def test_photos_that_could_not_be_deleted_are_reported_and_not_counted():
    kept, gone = photo(COMEDOR, 100), photo(COMEDOR, 300)
    service, _, _ = make_service([kept, gone], deleted_failures=[kept.key])

    result = await service.cleanup(PhotoCleanupFilter(), ADMIN)

    assert (result.photos, result.bytes, result.failed) == (1, 300, 1)


async def test_storage_that_cannot_be_listed_is_unavailable():
    service, _, storage = make_service([])
    storage.list_objects.side_effect = ObjectStorageError(
        "food-intake-receipts/", "down"
    )

    with pytest.raises(StorageUnavailableError):
        await service.get_usage()
