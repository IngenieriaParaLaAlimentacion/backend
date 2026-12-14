from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from app.config.settings import settings
from app.core.interfaces.llm_client import ILlmClient
from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.ai import (
    AiDisabledEstablishment,
    AiFeature,
    AiStatus,
    AiUsageReport,
    LlmKeyUsage,
)
from app.domain.mail import EmailStatus, SmtpCheck
from app.domain.user import UserActor
from app.exceptions.domain_exceptions import (
    AiUnavailableError,
    InvalidDateRangeError,
    LlmUnavailableError,
    MailDisabledError,
)
from app.services.email_service import check_smtp_connection
from app.utils.dates import ARGENTINA_TZ, today_in_argentina


class PlatformAdminService:
    """Administration of the platform's external services."""

    def __init__(self, uow: IUnitOfWork, llm: ILlmClient) -> None:
        self.uow = uow
        self.llm = llm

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

    async def get_ai_usage(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        establishment_id: UUID | None = None,
        feature: AiFeature | None = None,
    ) -> AiUsageReport:
        """Return the AI usage between two days, inclusive, in Argentina time.

        The period defaults to the current month up to today. The totals and the
        breakdowns cover only the calls that match the filters given.

        Raises:
            InvalidDateRangeError: the period, with its defaults applied, starts
                after it ends.
        """
        today = today_in_argentina()
        date_from = date_from or today.replace(day=1)
        date_to = date_to or today
        if date_from > date_to:
            raise InvalidDateRangeError("date_from cannot be after date_to")
        start = datetime.combine(date_from, time.min, ARGENTINA_TZ)
        end = datetime.combine(date_to + timedelta(days=1), time.min, ARGENTINA_TZ)
        repo = self.uow.ai_usage_repo
        return AiUsageReport(
            date_from=date_from,
            date_to=date_to,
            totals=await repo.totals(start, end, establishment_id, feature),
            by_feature=await repo.by_feature(start, end, establishment_id, feature),
            by_establishment=await repo.by_establishment(
                start, end, establishment_id, feature
            ),
        )

    async def get_key_usage(self) -> LlmKeyUsage:
        """Return the spending of the AI provider key.

        Raises:
            AiUnavailableError: the provider did not answer or the key is not
                configured.
        """
        try:
            return await self.llm.key_usage()
        except LlmUnavailableError as exc:
            raise AiUnavailableError() from exc

    async def get_email_status(self) -> EmailStatus:
        """Return whether email delivery is enabled and the outcome of the last
        deliveries, without contacting the mail server."""
        return EmailStatus(
            enabled=settings.smtp_enabled,
            last_delivery=await self.uow.platform_settings_repo.get_email_delivery(),
        )

    async def check_mail_server(self) -> SmtpCheck:
        """Connect and log in to the mail server, without sending anything, and
        return whether it answered.

        Raises:
            MailDisabledError: email delivery is disabled by configuration.
        """
        if not settings.smtp_enabled:
            raise MailDisabledError()
        error_type = await check_smtp_connection()
        return SmtpCheck(
            reachable=error_type is None,
            checked_at=datetime.now(UTC),
            error_type=error_type,
        )
