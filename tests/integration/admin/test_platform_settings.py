from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from sqlalchemy import delete, select

from app.config.settings import settings
from app.domain.user import UserRole
from app.models.platform import PlatformSettings
from app.services.email_service import send_recovery_email
from tests.integration.urls import ADMIN_AI_URL, ADMIN_MAIL_URL

_EXPIRES_AT = datetime(2024, 6, 1, 15, 7, tzinfo=timezone.utc)


async def _delete_settings_row() -> None:
    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        await session.execute(delete(PlatformSettings))
        await session.commit()


async def _settings_row() -> PlatformSettings | None:
    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        return await session.scalar(select(PlatformSettings))


async def _send_email_successfully(monkeypatch) -> None:
    monkeypatch.setattr(settings, "smtp_enabled", True)
    with patch("app.services.email_service.aiosmtplib.send", new_callable=AsyncMock):
        await send_recovery_email("a@b.c", "https://app/reset", _EXPIRES_AT)


async def test_missing_settings_row_reads_as_defaults(client, admin_headers):
    """Without the settings row, AI reads as on and no delivery as recorded."""
    await _delete_settings_row()

    ai = await client.get(ADMIN_AI_URL, headers=admin_headers)
    mail = await client.get(ADMIN_MAIL_URL, headers=admin_headers)

    assert ai.status_code == 200
    assert ai.json()["enabled"] is True
    assert mail.status_code == 200
    assert set(mail.json()["last_delivery"].values()) == {None}


async def test_turning_ai_off_without_the_settings_row_is_kept(
    client, make_user_with_role
):
    headers, _ = await make_user_with_role(UserRole.SUPERADMIN)
    await _delete_settings_row()

    await client.put(ADMIN_AI_URL, json={"enabled": False}, headers=headers)
    response = await client.get(ADMIN_AI_URL, headers=headers)

    assert response.json()["enabled"] is False


async def test_email_delivery_without_the_settings_row_is_recorded(monkeypatch):
    await _delete_settings_row()

    await _send_email_successfully(monkeypatch)

    row = await _settings_row()
    assert row is not None
    assert row.last_email_success_at is not None
    # The row is recreated with its defaults, not with AI off.
    assert row.ai_enabled is True


async def test_email_delivery_leaves_the_admin_switch_audit_untouched(monkeypatch):
    before = await _settings_row()

    await _send_email_successfully(monkeypatch)

    after = await _settings_row()
    assert after.last_email_success_at is not None
    assert (after.updated_at, after.updated_by) == (
        before.updated_at,
        before.updated_by,
    )
