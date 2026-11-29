from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import aiosmtplib
import pytest

from app.config.settings import settings
from app.domain.mail import EmailErrorType
from app.domain.user import UserRole
from app.services.email_service import send_recovery_email

MAIL_URL = "/api/v1/admin/mail"
_EXPIRES_AT = datetime(2024, 6, 1, 15, 7, tzinfo=timezone.utc)


@pytest.fixture
def smtp_enabled(monkeypatch):
    monkeypatch.setattr(settings, "smtp_enabled", True)


@pytest.mark.parametrize("role", [UserRole.ANALYST, UserRole.FIELD_WORKER])
async def test_role_without_permission_returns_403(client, make_user_with_role, role):
    headers, _ = await make_user_with_role(role)

    response = await client.get(MAIL_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["type"] == "/errors/role-not-allowed"


async def test_disabled_delivery_is_reported_without_checking_the_server(
    client, admin_headers, monkeypatch
):
    monkeypatch.setattr(settings, "smtp_enabled", False)

    with patch(
        "app.services.platform_admin_service.check_smtp_connection",
        new_callable=AsyncMock,
    ) as check:
        response = await client.get(MAIL_URL, headers=admin_headers)

    assert response.status_code == 200
    assert response.json() == {
        "enabled": False,
        "check": None,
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
async def test_enabled_delivery_reports_the_server_check(
    client, admin_headers, smtp_enabled, error_type, reachable
):
    with patch(
        "app.services.platform_admin_service.check_smtp_connection",
        new_callable=AsyncMock,
        return_value=error_type,
    ):
        response = await client.get(MAIL_URL, headers=admin_headers)

    check = response.json()["check"]
    assert (check["reachable"], check["error_type"]) == (reachable, error_type)
    assert check["checked_at"] is not None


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

    with patch(
        "app.services.platform_admin_service.check_smtp_connection",
        new_callable=AsyncMock,
        return_value=None,
    ):
        response = await client.get(MAIL_URL, headers=admin_headers)

    delivery = response.json()["last_delivery"]
    assert delivery["last_failure_type"] == "connection"
    assert delivery["last_success_at"] >= delivery["last_failure_at"]
