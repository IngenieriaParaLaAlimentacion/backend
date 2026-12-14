import asyncio

import structlog

from app.core.interfaces.ai_usage_recorder import IAiUsageRecorder
from app.core.interfaces.email_delivery_recorder import IEmailDeliveryRecorder
from app.db.unit_of_work import UnitOfWork
from app.domain.ai import AiUsageContext, LlmUsage
from app.domain.mail import EmailErrorType
from app.models.platform import AiUsageRecord

logger = structlog.get_logger()

_RECORD_TIMEOUT_SECONDS = 5


class AiUsageRecorder(IAiUsageRecorder):
    """Record billed AI calls in the database, apart from the caller's work."""

    async def record(self, context: AiUsageContext, usage: LlmUsage) -> None:
        """Save the call in a transaction of its own and commit it, within 5
        seconds.

        A failure or timeout is logged and swallowed.
        """
        try:
            # Bounded: with the connection pool exhausted, the caller's answer is
            # delayed briefly and the record lost, instead of the answer waiting.
            async with asyncio.timeout(_RECORD_TIMEOUT_SECONDS):
                # Its own transaction: a billed call stays recorded even when the
                # request that made it rolls back.
                async with UnitOfWork() as uow:
                    await uow.ai_usage_repo.add(
                        AiUsageRecord(
                            establishment_id=context.establishment_id,
                            feature=context.feature,
                            model=usage.model,
                            prompt_tokens=usage.prompt_tokens,
                            completion_tokens=usage.completion_tokens,
                            cost=usage.cost,
                        )
                    )
                    await uow.commit()
        except Exception as exc:
            # Losing a record must never fail the request that made the call.
            logger.warning(
                "ai_usage.record_failed",
                feature=context.feature.value,
                error_type=type(exc).__name__,
            )


class EmailDeliveryRecorder(IEmailDeliveryRecorder):
    """Record the outcome of email deliveries in the platform settings, apart
    from the caller's work."""

    async def record(self, error_type: EmailErrorType | None) -> None:
        """Save the outcome in a transaction of its own and commit it, within 5
        seconds: a success when ``error_type`` is None.

        A failure or timeout is logged and swallowed.
        """
        try:
            # Bounded: with the connection pool exhausted, the email's request is
            # delayed briefly and the outcome lost, instead of the request waiting.
            async with asyncio.timeout(_RECORD_TIMEOUT_SECONDS):
                # Its own transaction: the outcome stays saved even when the
                # request that sent the email rolls back.
                async with UnitOfWork() as uow:
                    repo = uow.platform_settings_repo
                    if error_type is None:
                        await repo.record_email_success()
                    else:
                        await repo.record_email_failure(error_type)
                    await uow.commit()
        except Exception as exc:
            # Losing the outcome must never fail the email or its request.
            logger.warning(
                "email_delivery.record_failed", error_type=type(exc).__name__
            )
