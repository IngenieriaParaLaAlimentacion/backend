import json
from datetime import datetime, timedelta, timezone

import boto3
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.domain.user import UserRole
from app.models.food_intakes.food_intake import FoodIntake
from app.services import storage_admin_service
from app.utils.dates import today_in_argentina
from tests.integration.urls import (
    ADMIN_STORAGE_CLEANUP_URL,
    ADMIN_STORAGE_PREVIEW_URL,
    ADMIN_STORAGE_URL,
)

CONFIRM_URL = "/api/v1/food-intakes/from-photo/confirm"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PHOTO_SIZE = len(PNG_BYTES)


def _bucket(storage_config):
    s3 = boto3.client(
        "s3",
        endpoint_url=storage_config["endpoint_url"],
        aws_access_key_id=storage_config["access_key_id"],
        aws_secret_access_key=storage_config["secret_access_key"],
        region_name="us-east-1",
    )
    return s3, storage_config["bucket"]


def _stored_keys(storage_config) -> set[str]:
    s3, bucket = _bucket(storage_config)
    return {
        item["Key"] for item in s3.list_objects_v2(Bucket=bucket).get("Contents", [])
    }


async def _photo_keys() -> dict[str, str | None]:
    """Return the photo key of every intake, by intake id."""
    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(FoodIntake.id, FoodIntake.photo_key))
        return {str(intake_id): key for intake_id, key in result.all()}


@pytest.fixture(autouse=True)
def no_grace_window(monkeypatch):
    """Photos here are uploaded right before the cleanup; count them anyway."""
    monkeypatch.setattr(storage_admin_service, "_IN_PROGRESS_GRACE", timedelta(0))


@pytest.fixture(autouse=True)
def empty_bucket(storage_config):
    """The moto bucket lives for the whole session; start each test empty."""
    s3, bucket = _bucket(storage_config)
    keys = [{"Key": key} for key in _stored_keys(storage_config)]
    if keys:
        s3.delete_objects(Bucket=bucket, Delete={"Objects": keys})


@pytest_asyncio.fixture
async def superadmin_headers(make_user_with_role):
    headers, _ = await make_user_with_role(UserRole.SUPERADMIN)
    return headers


@pytest_asyncio.fixture
async def photo_intakes(
    client, superadmin_headers, db_establishment, other_establishment, foods
):
    """Two intakes with a receipt photo for one establishment and one for the
    other, loaded through the real confirm flow."""

    async def confirm(establishment):
        payload = {
            "establishment_id": str(establishment.id),
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "origin_type": "other",
            "is_recurring": False,
            "items": [{"food_id": str(foods.rice), "quantity": "1"}],
        }
        response = await client.post(
            CONFIRM_URL,
            data={"data": json.dumps(payload)},
            files={"image": ("receipt.png", PNG_BYTES, "image/png")},
            headers=superadmin_headers,
        )
        assert response.status_code == 201
        return response.json()

    first = [await confirm(db_establishment), await confirm(db_establishment)]
    other = [await confirm(other_establishment)]
    return db_establishment, other_establishment, first, other


async def test_usage_is_reported_per_establishment_against_the_limit(
    client, admin_headers, photo_intakes
):
    first, other, *_ = photo_intakes

    response = await client.get(ADMIN_STORAGE_URL, headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert (body["photos"], body["bytes"]) == (3, 3 * PHOTO_SIZE)
    assert body["limit_bytes"] == 10 * 1024**3
    assert [
        (row["establishment_id"], row["name"], row["photos"])
        for row in body["by_establishment"]
    ] == [(str(first.id), first.name, 2), (str(other.id), other.name, 1)]


@pytest.mark.parametrize(
    ("days_from_today", "photos"),
    [(-1, 0), (1, 3)],
    ids=["before_any_upload", "after_every_upload"],
)
async def test_preview_counts_by_upload_day_without_deleting(
    client, admin_headers, storage_config, photo_intakes, days_from_today, photos
):
    uploaded_before = today_in_argentina() + timedelta(days=days_from_today)

    response = await client.get(
        ADMIN_STORAGE_PREVIEW_URL,
        params={"uploaded_before": uploaded_before.isoformat()},
        headers=admin_headers,
    )

    assert response.json() == {"photos": photos, "bytes": photos * PHOTO_SIZE}
    assert len(_stored_keys(storage_config)) == 3


async def test_cleanup_deletes_the_photos_and_keeps_their_intakes_without_one(
    client, admin_headers, storage_config, photo_intakes
):
    first, _, first_intakes, other_intakes = photo_intakes

    response = await client.post(
        ADMIN_STORAGE_CLEANUP_URL,
        json={"establishment_id": str(first.id)},
        headers=admin_headers,
    )

    assert response.status_code == 200
    assert response.json() == {"photos": 2, "bytes": 2 * PHOTO_SIZE, "failed": 0}
    [kept] = other_intakes
    assert _stored_keys(storage_config) == {kept["photo_key"]}
    photo_keys = {
        str(intake_id): key for intake_id, key in (await _photo_keys()).items()
    }
    assert photo_keys == {
        first_intakes[0]["id"]: None,
        first_intakes[1]["id"]: None,
        kept["id"]: kept["photo_key"],
    }


async def test_admin_can_delete_every_photo(
    client, admin_headers, storage_config, photo_intakes
):
    response = await client.post(
        ADMIN_STORAGE_CLEANUP_URL, json={"all": True}, headers=admin_headers
    )

    assert response.json() == {"photos": 3, "bytes": 3 * PHOTO_SIZE, "failed": 0}
    assert _stored_keys(storage_config) == set()
    assert set((await _photo_keys()).values()) == {None}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"establishmentId": "00000000-0000-0000-0000-000000000000"},
        {"all": True, "uploaded_before": "2020-01-01"},
    ],
    ids=["empty", "misspelled_filter", "filter_and_all"],
)
async def test_cleanup_without_one_explicit_choice_returns_422_and_deletes_nothing(
    client, admin_headers, storage_config, photo_intakes, body
):
    response = await client.post(
        ADMIN_STORAGE_CLEANUP_URL, json=body, headers=admin_headers
    )

    assert response.status_code == 422
    assert len(_stored_keys(storage_config)) == 3
    assert None not in set((await _photo_keys()).values())
