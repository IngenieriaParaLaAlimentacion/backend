from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import aiosmtplib
import pytest

from app.config.settings import settings
from app.domain.mail import EmailErrorType
from app.services.email_service import send_recovery_email
from tests.integration.urls import ADMIN_MAIL_CHECK_URL, ADMIN_MAIL_URL

_EXPIRES_AT = datetime(2024, 6, 1, 15, 7, tzinfo=timezone.utc)
_CHECK = "app.services.platform_admin_service.check_smtp_connection"


@pytest.fixture
def smtp_enabled(monkeypatch):
    monkeypatch.setattr(settings, "smtp_enabled", True)


@pytest.mark.parametrize("enabled", [True, False])
async def test_status_never_contacts_the_mail_server(
    client, admin_headers, monkeypatch, enabled
):
    monkeypatch.setattr(settings, "smtp_enabled", enabled)

    with patch(_CHECK, new_callable=AsyncMock) as check:
        response = await client.get(ADMIN_MAIL_URL, headers=admin_headers)

    assert response.status_code == 200
    assert response.json() == {
        "enabled": enabled,
        "last_delivery": {
            "last_success_at": None,
            "last_failure_at": None,
            "last_failure_type": None,
        },
    }
    check.assert_not_called()


@pytest.mark.parametrize(
    ("error_type", "reachable"),
    [(None, True), (EmailErrorType.AUTHENTICATION, False)],
)
async def test_check_reports_whether_the_mail_server_answered(
    client, admin_headers, smtp_enabled, error_type, reachable
):
    with patch(_CHECK, new_callable=AsyncMock, return_value=error_type):
        response = await client.post(ADMIN_MAIL_CHECK_URL, headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert (body["reachable"], body["error_type"]) == (reachable, error_type)
    assert body["checked_at"] is not None


async def test_check_with_delivery_disabled_returns_409(
    client, admin_headers, monkeypatch
):
    monkeypatch.setattr(settings, "smtp_enabled", False)

    with patch(_CHECK, new_callable=AsyncMock) as check:
        response = await client.post(ADMIN_MAIL_CHECK_URL, headers=admin_headers)

    assert response.status_code == 409
    assert response.json()["type"] == "/errors/mail/disabled"
    check.assert_not_called()


async def test_last_success_and_last_failure_are_both_kept(
    client, admin_headers, smtp_enabled
):
    with patch(
        "app.services.email_service.aiosmtplib.send",
        new_callable=AsyncMock,
        side_effect=[aiosmtplib.SMTPConnectError("refused"), None],
    ):
        await send_recovery_email("a@b.c", "https://app/reset", _EXPIRES_AT)
        await send_recovery_email("a@b.c", "https://app/reset", _EXPIRES_AT)

    response = await client.get(ADMIN_MAIL_URL, headers=admin_headers)

    delivery = response.json()["last_delivery"]
    assert delivery["last_failure_type"] == "connection"
    assert delivery["last_success_at"] >= delivery["last_failure_at"]
