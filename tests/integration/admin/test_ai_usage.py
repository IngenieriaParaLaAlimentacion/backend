from datetime import datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from pydantic import SecretStr

from app.core.dependencies import get_llm_client
from app.core.interfaces.llm_client import ILlmClient
from app.domain.ai import AiFeature, LlmKeyUsage
from app.domain.user import UserRole
from app.models.establishments.establishment import Establishment
from app.models.platform import AiUsageRecord
from app.services.llm.ai_usage_recorder import AiUsageRecorder
from app.services.llm.openrouter_llm_client import OpenRouterLlmClient
from app.utils.dates import ARGENTINA_TZ, today_in_argentina
from tests.integration.urls import ADMIN_AI_URL

USAGE_URL = f"{ADMIN_AI_URL}/usage"
KEY_URL = f"{ADMIN_AI_URL}/key"
RECEIPT_PROPOSAL_URL = "/api/v1/food-intakes/from-photo"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _start_of_month() -> datetime:
    return datetime.combine(today_in_argentina().replace(day=1), time.min, ARGENTINA_TZ)


async def _record(establishment_id, feature, cost, *, at=None, tokens=(100, 20)):
    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        session.add(
            AiUsageRecord(
                establishment_id=establishment_id,
                feature=feature,
                model="synthetic/model",
                prompt_tokens=tokens[0],
                completion_tokens=tokens[1],
                cost=Decimal(cost),
                created_at=at or datetime.now(ARGENTINA_TZ),
            )
        )
        await session.commit()


@pytest_asyncio.fixture
async def other_establishment():
    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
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


@pytest_asyncio.fixture
async def usage(db_establishment, other_establishment):
    """Calls of this month for two establishments and a deleted one, plus a
    call of last month."""
    await _record(db_establishment.id, AiFeature.RECEIPT, "0.01")
    await _record(db_establishment.id, AiFeature.RECIPE, "0.03", tokens=(300, 60))
    await _record(other_establishment.id, AiFeature.RECIPE, "0.02")
    await _record(None, AiFeature.REPORT, "0.005")
    await _record(
        db_establishment.id,
        AiFeature.RECEIPT,
        "1",
        at=_start_of_month() - timedelta(days=1),
    )
    return db_establishment, other_establishment


async def test_usage_of_the_current_month_is_added_up_and_broken_down(
    client, admin_headers, usage
):
    first, other = usage

    response = await client.get(USAGE_URL, headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["date_from"] == today_in_argentina().replace(day=1).isoformat()
    assert body["date_to"] == today_in_argentina().isoformat()
    # Last month's call is left out of the default period.
    assert (body["calls"], body["prompt_tokens"], body["completion_tokens"]) == (
        4,
        600,
        120,
    )
    assert Decimal(body["cost"]) == Decimal("0.065")
    assert [
        (row["feature"], row["calls"], Decimal(row["cost"]))
        for row in body["by_feature"]
    ] == [
        ("recipe", 2, Decimal("0.05")),
        ("receipt", 1, Decimal("0.01")),
        ("report", 1, Decimal("0.005")),
    ]
    assert [
        (row["establishment_id"], row["name"], Decimal(row["cost"]))
        for row in body["by_establishment"]
    ] == [
        (str(first.id), first.name, Decimal("0.04")),
        (str(other.id), other.name, Decimal("0.02")),
        (None, None, Decimal("0.005")),
    ]


@pytest.mark.parametrize(
    ("filters", "calls", "cost"),
    [
        ("establishment", 1, "0.02"),
        ({"feature": "receipt"}, 1, "0.01"),
        ("last_month", 1, "1"),
    ],
    ids=["establishment", "feature", "period"],
)
async def test_usage_covers_only_the_calls_that_match_the_filters(
    client, admin_headers, usage, filters, calls, cost
):
    _, other = usage
    if filters == "establishment":
        filters = {"establishment_id": str(other.id)}
    elif filters == "last_month":
        last_day = (_start_of_month() - timedelta(days=1)).date()
        filters = {
            "date_from": last_day.replace(day=1).isoformat(),
            "date_to": last_day.isoformat(),
        }

    response = await client.get(USAGE_URL, params=filters, headers=admin_headers)

    body = response.json()
    assert (body["calls"], Decimal(body["cost"])) == (calls, Decimal(cost))


async def test_inverted_period_returns_400(client, admin_headers):
    response = await client.get(
        USAGE_URL,
        params={"date_from": "2026-09-30", "date_to": "2026-09-01"},
        headers=admin_headers,
    )

    assert response.status_code == 400


@pytest.mark.parametrize("url", [USAGE_URL, KEY_URL])
@pytest.mark.parametrize("role", [UserRole.ANALYST, UserRole.FIELD_WORKER])
async def test_role_without_permission_returns_403(
    client, make_user_with_role, role, url
):
    headers, _ = await make_user_with_role(role)

    response = await client.get(url, headers=headers)

    assert response.status_code == 403


class KeyLlm(ILlmClient):
    async def complete(self, **_):
        raise AssertionError("no completion is expected")

    async def key_usage(self) -> LlmKeyUsage:
        return LlmKeyUsage(
            usage=Decimal("25.5"),
            usage_daily=Decimal("1.25"),
            usage_weekly=Decimal("6"),
            usage_monthly=Decimal("20.75"),
            limit=Decimal("100"),
            limit_remaining=Decimal("74.5"),
            limit_reset="monthly",
        )


async def test_key_usage_is_returned_as_the_provider_reports_it(
    app, client, admin_headers
):
    app.dependency_overrides[get_llm_client] = KeyLlm
    try:
        response = await client.get(KEY_URL, headers=admin_headers)
    finally:
        app.dependency_overrides.pop(get_llm_client, None)

    assert response.status_code == 200
    body = response.json()
    assert {
        key: Decimal(body[key]) for key in ("usage", "limit", "limit_remaining")
    } == {
        "usage": Decimal("25.5"),
        "limit": Decimal("100"),
        "limit_remaining": Decimal("74.5"),
    }
    assert body["limit_reset"] == "monthly"


async def test_key_usage_the_provider_cannot_give_returns_503(
    client, admin_headers, fake_llm_client
):
    # The scripted client, like a missing key, has no key usage to give.
    response = await client.get(KEY_URL, headers=admin_headers)

    assert response.status_code == 503
    assert response.json()["type"] == "/errors/ai/unavailable"


async def test_billed_receipt_extraction_shows_up_in_the_usage(
    app, client, admin_headers, db_establishment
):
    def openrouter(request):
        return httpx.Response(
            200,
            json={
                "model": "synthetic/served",
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"lines": []}'}}
                ],
                "usage": {
                    "prompt_tokens": 900,
                    "completion_tokens": 40,
                    "cost": 0.0021,
                },
            },
        )

    adapter = OpenRouterLlmClient(
        settings=SimpleNamespace(
            openrouter_api_key=SecretStr("test-key"),
            openrouter_receipt_models=["synthetic/model"],
            openrouter_recipe_models=["synthetic/model"],
            openrouter_allowed_providers=[],
            openrouter_request_timeout_seconds=25,
            openrouter_completion_timeout_seconds=40,
            openrouter_max_output_tokens=8192,
        ),
        usage_recorder=AiUsageRecorder(),
        transport=httpx.MockTransport(openrouter),
    )
    app.dependency_overrides[get_llm_client] = lambda: adapter
    try:
        proposal = await client.post(
            RECEIPT_PROPOSAL_URL,
            data={"establishment_id": str(db_establishment.id)},
            files={"image": ("receipt.png", PNG_BYTES, "image/png")},
            headers=admin_headers,
        )
    finally:
        app.dependency_overrides.pop(get_llm_client, None)
        await adapter.aclose()
    usage = await client.get(USAGE_URL, headers=admin_headers)

    assert proposal.status_code == 200
    body = usage.json()
    assert [(row["feature"], row["prompt_tokens"]) for row in body["by_feature"]] == [
        ("receipt", 900)
    ]
    [establishment] = body["by_establishment"]
    assert establishment["establishment_id"] == str(db_establishment.id)
    assert Decimal(establishment["cost"]) == Decimal("0.0021")
