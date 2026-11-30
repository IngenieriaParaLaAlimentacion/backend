import asyncio

import structlog

from app.core.interfaces.ai_usage_recorder import IAiUsageRecorder
from app.db.unit_of_work import UnitOfWork
from app.domain.ai import AiUsageContext, LlmUsage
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
