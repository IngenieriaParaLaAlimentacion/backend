from uuid import UUID

from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.ai import AiDisabledEstablishment, AiStatus
from app.domain.user import UserActor


class PlatformAdminService:
    """Administration of the platform's external services."""

    def __init__(self, uow: IUnitOfWork) -> None:
        self.uow = uow

    async def get_ai_status(self) -> AiStatus:
        """Return whether AI is on for the platform and which establishments
        have it turned off."""
        enabled = await self.uow.platform_settings_repo.is_ai_enabled()
        disabled = await self.uow.establishment_repo.list_ai_disabled()
        return AiStatus(
            enabled=enabled,
            disabled_establishments=[
                AiDisabledEstablishment(id=e.id, name=e.name) for e in disabled
            ],
        )

    async def set_global_ai(self, enabled: bool, actor: UserActor) -> AiStatus:
        """Turn AI on or off for the whole platform and return the new status."""
        await self.uow.platform_settings_repo.set_ai_enabled(enabled, actor.user_id)
        await self.uow.commit()
        return await self.get_ai_status()

    async def set_establishment_ai(self, establishment_id: UUID, enabled: bool) -> bool:
        """Turn AI on or off for one establishment and return the new value.

        Raises:
            EstablishmentNotFoundError: establishment_id does not exist.
        """
        await self.uow.establishment_repo.get_by_id_or_raise(establishment_id)
        await self.uow.establishment_repo.set_ai_enabled(establishment_id, enabled)
        await self.uow.commit()
        return enabled
