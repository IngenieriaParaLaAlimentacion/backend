from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.platform import PLATFORM_SETTINGS_ID, PlatformSettings


class PlatformSettingsRepository:
    """Persistence operations for the platform-wide settings row."""

    def __init__(self, db: AsyncSession):
        self.db = db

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
        values = {"ai_enabled": enabled, "updated_by": updated_by}
        await self.db.execute(
            insert(PlatformSettings)
            .values(id=PLATFORM_SETTINGS_ID, **values)
            .on_conflict_do_update(
                index_elements=[PlatformSettings.id],
                set_={**values, "updated_at": func.now()},
            )
        )
