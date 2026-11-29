from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.mail import EmailDeliveryStatus, EmailErrorType
from app.models.platform import PLATFORM_SETTINGS_ID, PlatformSettings


class PlatformSettingsRepository:
    """Persistence operations for the platform-wide settings row."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _upsert(self, values: dict) -> None:
        """Write ``values`` to the settings row, creating the row if missing."""
        await self.db.execute(
            insert(PlatformSettings)
            .values(id=PLATFORM_SETTINGS_ID, **values)
            .on_conflict_do_update(index_elements=[PlatformSettings.id], set_=values)
        )

    async def is_ai_enabled(self) -> bool:
        """Return whether AI is enabled for the whole platform.

        A missing settings row counts as enabled.
        """
        result = await self.db.execute(
            select(PlatformSettings.ai_enabled).where(
                PlatformSettings.id == PLATFORM_SETTINGS_ID
            )
        )
        enabled = result.scalar_one_or_none()
        return enabled is None or enabled

    async def set_ai_enabled(self, enabled: bool, updated_by: UUID) -> None:
        """Turn AI on or off for the whole platform, creating the row if missing."""
        await self._upsert(
            {"ai_enabled": enabled, "updated_by": updated_by, "updated_at": func.now()}
        )

    async def get_email_delivery(self) -> EmailDeliveryStatus:
        """Return the outcome of the last email deliveries.

        A missing settings row counts as no delivery yet.
        """
        result = await self.db.execute(
            select(
                PlatformSettings.last_email_success_at,
                PlatformSettings.last_email_failure_at,
                PlatformSettings.last_email_failure_type,
            ).where(PlatformSettings.id == PLATFORM_SETTINGS_ID)
        )
        row = result.one_or_none()
        if row is None:
            return EmailDeliveryStatus()
        success_at, failure_at, failure_type = row
        return EmailDeliveryStatus(
            last_success_at=success_at,
            last_failure_at=failure_at,
            last_failure_type=EmailErrorType(failure_type) if failure_type else None,
        )

    async def record_email_success(self) -> None:
        """Set the last email success to now."""
        await self._upsert({"last_email_success_at": func.now()})

    async def record_email_failure(self, error_type: EmailErrorType) -> None:
        """Set the last email failure to now, with its kind."""
        await self._upsert(
            {
                "last_email_failure_at": func.now(),
                "last_email_failure_type": error_type.value,
            }
        )
