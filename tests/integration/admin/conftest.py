import uuid
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi import status

import app.db.database as db_module
from app.core.security import create_access_token
from app.domain.establishment import (
    EstablishmentRequestStatus,
    UserEstablishmentStatus,
)
from app.domain.user import UserRole, UserStatus
from app.models.auth.user import User
from app.models.auth.user_establishment import UserEstablishment
from app.models.establishments.establishment import Establishment
from app.models.establishments.establishment_request import EstablishmentRequest
from tests.integration.urls import (
    ADMIN_AI_KEY_URL,
    ADMIN_AI_URL,
    ADMIN_AI_USAGE_URL,
    ADMIN_ESTABLISHMENT_AI_URL,
    ADMIN_MAIL_CHECK_URL,
    ADMIN_MAIL_URL,
    ADMIN_STORAGE_CLEANUP_URL,
    ADMIN_STORAGE_PREVIEW_URL,
    ADMIN_STORAGE_URL,
)

ADMIN_USERS_URL = "/api/v1/admin/users"
ADMIN_USER_URL = "/api/v1/admin/users/{user_id}"
ADMIN_SUBJECTS_URL = "/api/v1/admin/subjects"
ADMIN_ESTABLISHMENT_REQUESTS_URL = "/api/v1/admin/establishment-requests"
APPROVE_ESTABLISHMENT_REQUEST_URL = (
    "/api/v1/admin/establishment-requests/{request_id}/approve"
)
REJECT_ESTABLISHMENT_REQUEST_URL = (
    "/api/v1/admin/establishment-requests/{request_id}/reject"
)
REGISTER_FIELD_WORKER_URL = "/api/v1/auth/register/field-worker"
APPROVE_URL = "/api/v1/admin/field-worker/{user_id}/establishments/approve"
REJECT_URL = "/api/v1/admin/field-worker/{user_id}/establishments/reject"
REVOKE_URL = "/api/v1/admin/field-worker/{user_id}/establishments/revoke"
APPROVE_FIELD_WORKER_URL = "/api/v1/admin/field-worker/{user_id}/approve"
REJECT_FIELD_WORKER_URL = "/api/v1/admin/field-worker/{user_id}/reject"
PENDING_ESTABLISHMENTS_URL = "/api/v1/admin/field-worker/establishments/pending"
BLOCK_USER_URL = "/api/v1/admin/users/{user_id}/block"
UNBLOCK_USER_URL = "/api/v1/admin/users/{user_id}/unblock"


async def _make_list_request(client, *, headers=None):
    return await client.get(ADMIN_USERS_URL, headers=headers or {})


async def _make_list_establishment_requests_request(client, *, headers=None):
    return await client.get(ADMIN_ESTABLISHMENT_REQUESTS_URL, headers=headers or {})


async def _make_approve_establishment_request_request(client, *, headers=None):
    return await client.patch(
        APPROVE_ESTABLISHMENT_REQUEST_URL.format(request_id=uuid.uuid4()),
        json={
            "name": "Comedor Test",
            "formatted_address": "Calle Test 123",
            "latitude": -34.6037,
            "longitude": -58.3816,
            "place_id": "place-test-001",
            "city": "Buenos Aires",
            "province": "Buenos Aires",
        },
        headers=headers or {},
    )


async def _make_reject_establishment_request_request(client, *, headers=None):
    return await client.patch(
        REJECT_ESTABLISHMENT_REQUEST_URL.format(request_id=uuid.uuid4()),
        json={},
        headers=headers or {},
    )


async def _make_list_pending_establishments_request(client, *, headers=None):
    return await client.get(PENDING_ESTABLISHMENTS_URL, headers=headers or {})


async def _make_approve_request(client, *, headers=None):
    return await client.patch(
        APPROVE_URL.format(user_id=uuid.uuid4()),
        json={"establishment_ids": [str(uuid.uuid4())]},
        headers=headers or {},
    )


async def _make_reject_request(client, *, headers=None):
    return await client.patch(
        REJECT_URL.format(user_id=uuid.uuid4()),
        json={"establishment_ids": [str(uuid.uuid4())]},
        headers=headers or {},
    )


async def _make_revoke_request(client, *, headers=None):
    return await client.patch(
        REVOKE_URL.format(user_id=uuid.uuid4()),
        json={"establishment_ids": [str(uuid.uuid4())]},
        headers=headers or {},
    )


async def _make_approve_field_worker_request(client, *, headers=None):
    return await client.patch(
        APPROVE_FIELD_WORKER_URL.format(user_id=uuid.uuid4()),
        json={"establishment_ids": []},
        headers=headers or {},
    )


async def _make_reject_field_worker_request(client, *, headers=None):
    return await client.patch(
        REJECT_FIELD_WORKER_URL.format(user_id=uuid.uuid4()),
        headers=headers or {},
    )


async def _make_block_user_request(client, *, headers=None):
    return await client.patch(
        BLOCK_USER_URL.format(user_id=uuid.uuid4()), headers=headers or {}
    )


async def _make_unblock_user_request(client, *, headers=None):
    return await client.patch(
        UNBLOCK_USER_URL.format(user_id=uuid.uuid4()), headers=headers or {}
    )


async def _make_get_ai_status_request(client, *, headers=None):
    return await client.get(ADMIN_AI_URL, headers=headers or {})


async def _make_switch_global_ai_request(client, *, headers=None):
    return await client.put(
        ADMIN_AI_URL, json={"enabled": False}, headers=headers or {}
    )


async def _make_switch_establishment_ai_request(client, *, headers=None):
    return await client.put(
        ADMIN_ESTABLISHMENT_AI_URL.format(establishment_id=uuid.uuid4()),
        json={"enabled": False},
        headers=headers or {},
    )


async def _make_ai_usage_request(client, *, headers=None):
    return await client.get(ADMIN_AI_USAGE_URL, headers=headers or {})


async def _make_ai_key_request(client, *, headers=None):
    return await client.get(ADMIN_AI_KEY_URL, headers=headers or {})


async def _make_storage_usage_request(client, *, headers=None):
    return await client.get(ADMIN_STORAGE_URL, headers=headers or {})


async def _make_storage_preview_request(client, *, headers=None):
    return await client.get(ADMIN_STORAGE_PREVIEW_URL, headers=headers or {})


async def _make_storage_cleanup_request(client, *, headers=None):
    return await client.post(
        ADMIN_STORAGE_CLEANUP_URL,
        json={"all": True},
        headers=headers or {},
    )


async def _make_mail_status_request(client, *, headers=None):
    return await client.get(ADMIN_MAIL_URL, headers=headers or {})


async def _make_mail_check_request(client, *, headers=None):
    return await client.post(ADMIN_MAIL_CHECK_URL, headers=headers or {})


@pytest.fixture(
    params=[
        pytest.param(_make_list_request, id="GET /admin/users"),
        pytest.param(
            _make_approve_request,
            id="PATCH /admin/field-worker/{id}/establishments/approve",
        ),
        pytest.param(
            _make_reject_request,
            id="PATCH /admin/field-worker/{id}/establishments/reject",
        ),
        pytest.param(
            _make_revoke_request,
            id="PATCH /admin/field-worker/{id}/establishments/revoke",
        ),
        pytest.param(
            _make_approve_field_worker_request,
            id="PATCH /admin/field-worker/{id}/approve",
        ),
        pytest.param(
            _make_reject_field_worker_request,
            id="PATCH /admin/field-worker/{id}/reject",
        ),
        pytest.param(_make_block_user_request, id="PATCH /admin/users/{id}/block"),
        pytest.param(_make_unblock_user_request, id="PATCH /admin/users/{id}/unblock"),
        pytest.param(
            _make_list_pending_establishments_request,
            id="GET /admin/field-worker/establishments/pending",
        ),
        pytest.param(
            _make_list_establishment_requests_request,
            id="GET /admin/establishment-requests",
        ),
        pytest.param(
            _make_approve_establishment_request_request,
            id="PATCH /admin/establishment-requests/{id}/approve",
        ),
        pytest.param(
            _make_reject_establishment_request_request,
            id="PATCH /admin/establishment-requests/{id}/reject",
        ),
        pytest.param(_make_get_ai_status_request, id="GET /admin/ai"),
        pytest.param(_make_switch_global_ai_request, id="PUT /admin/ai"),
        pytest.param(
            _make_switch_establishment_ai_request,
            id="PUT /admin/establishments/{id}/ai",
        ),
        pytest.param(_make_ai_usage_request, id="GET /admin/ai/usage"),
        pytest.param(_make_ai_key_request, id="GET /admin/ai/key"),
        pytest.param(_make_storage_usage_request, id="GET /admin/storage"),
        pytest.param(
            _make_storage_preview_request, id="GET /admin/storage/cleanup-preview"
        ),
        pytest.param(_make_storage_cleanup_request, id="POST /admin/storage/cleanup"),
        pytest.param(_make_mail_status_request, id="GET /admin/mail"),
        pytest.param(_make_mail_check_request, id="POST /admin/mail/check"),
    ]
)
def any_admin_request(request):
    return request.param


@pytest_asyncio.fixture
async def registered_field_worker(client, db_establishment):
    """Register a field worker linked to the test establishment and return the response
    body."""
    response = await client.post(
        REGISTER_FIELD_WORKER_URL,
        json={
            "email": f"field_worker_{uuid.uuid4().hex[:6]}@test.com",
            "password": "Password123!",
            "name": "Test",
            "last_name": "Field Worker",
            "establishments": [str(db_establishment.id)],
        },
    )
    assert response.status_code == status.HTTP_201_CREATED
    user_data = response.json()
    # Mark email as verified so admin operations work
    async with db_module.AsyncSessionLocal() as session:
        user = await session.get(User, user_data["id"])
        user.is_email_verified = True
        await session.commit()
    return user_data


@pytest_asyncio.fixture
async def accepted_field_worker(client, admin_headers, registered_field_worker):
    """Register a field worker and accept their account without approving any
    establishment, leaving every request pending."""
    response = await client.patch(
        APPROVE_FIELD_WORKER_URL.format(user_id=registered_field_worker["id"]),
        json={"establishment_ids": []},
        headers=admin_headers,
    )
    assert response.status_code == status.HTTP_204_NO_CONTENT
    return registered_field_worker


@pytest_asyncio.fixture
async def db_establishment_2(app):
    """Insert a second Establishment row and return the ORM instance."""
    async with db_module.AsyncSessionLocal() as session:
        establishment = Establishment(
            name="Centro B",
            formatted_address="Calle B 456",
            latitude=-34.6037,
            longitude=-58.3816,
            place_id="place-test-002",
            city="Buenos Aires",
            province="Buenos Aires",
        )
        session.add(establishment)
        await session.commit()
        await session.refresh(establishment)
        return establishment


@pytest_asyncio.fixture
async def field_worker_headers(field_worker_user_id):
    token = create_access_token(field_worker_user_id, role=UserRole.FIELD_WORKER)
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def field_worker_user_id(app):
    """Insert an active establishment field worker and return its UUID."""
    return await _insert_user(UserRole.FIELD_WORKER, UserStatus.ACTIVE)


@pytest_asyncio.fixture
async def non_field_worker_user_id(app):
    """Insert an active admin user and return its UUID."""
    # An admin, not an analyst: analysts go through establishment review too.
    return await _insert_user(UserRole.ADMIN, UserStatus.ACTIVE)


async def _insert_user(
    role: UserRole,
    user_status: UserStatus,
    *,
    name: str = "Test",
    last_name: str = "User",
    email: str | None = None,
) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with db_module.AsyncSessionLocal() as session:
        session.add(
            User(
                id=user_id,
                name=name,
                last_name=last_name,
                email=email or f"{user_id}@test.com",
                role=role,
                status=user_status,
                is_email_verified=True,
            )
        )
        await session.commit()
    return user_id


async def _insert_relation(
    user_id: uuid.UUID,
    establishment_id: uuid.UUID,
    relation_status: UserEstablishmentStatus,
) -> None:
    async with db_module.AsyncSessionLocal() as session:
        session.add(
            UserEstablishment(
                user_id=user_id,
                establishment_id=establishment_id,
                status=relation_status,
            )
        )
        await session.commit()


async def _insert_establishment_request(
    user_id: uuid.UUID,
    *,
    name: str = "Comedor Test",
    formatted_address: str = "Calle Test 123",
    city: str | None = "Buenos Aires",
    province: str | None = "Buenos Aires",
    request_status: EstablishmentRequestStatus = EstablishmentRequestStatus.PENDING,
    created_at: datetime | None = None,
) -> uuid.UUID:
    """Insert an EstablishmentRequest row for the given requester and return its id.

    ``created_at`` can be pinned explicitly so ordering tests don't depend on
    wall-clock timing between two inserts.
    """
    request_id = uuid.uuid4()
    async with db_module.AsyncSessionLocal() as session:
        request = EstablishmentRequest(
            id=request_id,
            user_id=user_id,
            name=name,
            formatted_address=formatted_address,
            city=city,
            province=province,
            status=request_status,
        )
        if created_at is not None:
            request.created_at = created_at
        session.add(request)
        await session.commit()
    return request_id


def _subject_body(**overrides):
    return {
        "dni": 12345678,
        "sex": "male",
        "name": "Juan",
        "last_name": "Perez",
        "birth_date": "2010-01-01",
        "is_rural": False,
        "is_indigenous": False,
        **overrides,
    }


@pytest_asyncio.fixture
async def other_establishment():
    """A second real establishment, next to ``db_establishment``."""
    async with db_module.AsyncSessionLocal() as session:
        establishment = Establishment(
            name="Comedor Otro",
            formatted_address="Otra calle 456",
            latitude=-34.6,
            longitude=-58.4,
            place_id="place-test-002",
            city="Rosario",
            province="Santa Fe",
        )
        session.add(establishment)
        await session.commit()
        await session.refresh(establishment)
        return establishment
