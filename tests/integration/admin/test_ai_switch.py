import uuid

import pytest

from app.domain.user import UserRole
from tests.integration.urls import ADMIN_AI_URL, ADMIN_ESTABLISHMENT_AI_URL

RECEIPT_PROPOSAL_URL = "/api/v1/food-intakes/from-photo"
FOOD_INTAKES_URL = "/api/v1/food-intakes"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _establishment_ai_url(establishment_id) -> str:
    return ADMIN_ESTABLISHMENT_AI_URL.format(establishment_id=establishment_id)


@pytest.mark.parametrize(
    ("role", "method", "url"),
    [
        (UserRole.ANALYST, "GET", ADMIN_AI_URL),
        (UserRole.FIELD_WORKER, "GET", ADMIN_AI_URL),
        (UserRole.ANALYST, "PUT", ADMIN_AI_URL),
        (UserRole.FIELD_WORKER, "PUT", ADMIN_AI_URL),
        # Turning AI off for the whole platform is reserved for the superadmin.
        (UserRole.ADMIN, "PUT", ADMIN_AI_URL),
        (UserRole.ANALYST, "PUT", "establishment"),
        (UserRole.FIELD_WORKER, "PUT", "establishment"),
    ],
)
async def test_role_without_permission_returns_403(
    client, make_user_with_role, db_establishment, role, method, url
):
    headers, _ = await make_user_with_role(role)
    if url == "establishment":
        url = _establishment_ai_url(db_establishment.id)

    response = await client.request(
        method, url, json={"enabled": False}, headers=headers
    )

    assert response.status_code == 403
    assert response.json()["type"] == "/errors/role-not-allowed"


async def test_superadmin_turns_ai_off_and_back_on_for_the_platform(
    client, make_user_with_role
):
    headers, _ = await make_user_with_role(UserRole.SUPERADMIN)

    off = await client.put(ADMIN_AI_URL, json={"enabled": False}, headers=headers)
    after_off = await client.get(ADMIN_AI_URL, headers=headers)
    on = await client.put(ADMIN_AI_URL, json={"enabled": True}, headers=headers)
    after_on = await client.get(ADMIN_AI_URL, headers=headers)

    assert (off.status_code, on.status_code) == (200, 200)
    assert after_off.json()["enabled"] is False
    assert after_on.json()["enabled"] is True


async def test_admin_turns_ai_off_and_back_on_for_an_establishment(
    client, admin_headers, db_establishment
):
    url = _establishment_ai_url(db_establishment.id)

    off = await client.put(url, json={"enabled": False}, headers=admin_headers)
    after_off = await client.get(ADMIN_AI_URL, headers=admin_headers)
    await client.put(url, json={"enabled": True}, headers=admin_headers)
    after_on = await client.get(ADMIN_AI_URL, headers=admin_headers)

    assert off.status_code == 200
    assert off.json() == {
        "establishment_id": str(db_establishment.id),
        "enabled": False,
    }
    assert after_off.json() == {
        "enabled": True,
        "disabled_establishments": [
            {"id": str(db_establishment.id), "name": db_establishment.name}
        ],
    }
    assert after_on.json()["disabled_establishments"] == []


async def test_unknown_establishment_returns_404(client, admin_headers):
    response = await client.put(
        _establishment_ai_url(uuid.uuid4()),
        json={"enabled": False},
        headers=admin_headers,
    )

    assert response.status_code == 404


async def test_ai_turned_off_rejects_receipt_proposal_but_keeps_manual_intake(
    client,
    make_user_with_role,
    db_establishment,
    foods,
    fake_llm_client,
):
    headers, _ = await make_user_with_role(UserRole.SUPERADMIN)
    # A call to the AI would raise past the extractor's fallback and fail the test.
    fake_llm_client.error = AssertionError("the AI must not be called")
    await client.put(ADMIN_AI_URL, json={"enabled": False}, headers=headers)

    proposal = await client.post(
        RECEIPT_PROPOSAL_URL,
        data={"establishment_id": str(db_establishment.id)},
        files={"image": ("receipt.png", PNG_BYTES, "image/png")},
        headers=headers,
    )
    manual = await client.post(
        FOOD_INTAKES_URL,
        json={
            "establishment_id": str(db_establishment.id),
            "occurred_at": "2026-09-01T10:00:00Z",
            "origin_type": "other",
            "is_recurring": False,
            "items": [{"food_id": str(foods.rice), "quantity": "1"}],
        },
        headers=headers,
    )

    assert proposal.status_code == 403
    assert proposal.json()["type"] == "/errors/ai/disabled"
    assert proposal.json()["scope"] == "global"
    assert manual.status_code == 201
