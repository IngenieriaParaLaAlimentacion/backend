import structlog

from app.core.interfaces.ai_usage_recorder import IAiUsageRecorder
from app.db.unit_of_work import UnitOfWork
from app.domain.ai import AiUsageContext, LlmUsage
from app.models.platform import AiUsageRecord

logger = structlog.get_logger()


class AiUsageRecorder(IAiUsageRecorder):
    """Record billed AI calls in the database, apart from the caller's work."""

    async def record(self, context: AiUsageContext, usage: LlmUsage) -> None:
        """Save the call in a transaction of its own and commit it.

        A failure is logged and swallowed.
        """
        # Its own transaction: a billed call stays recorded even when the
        # request that made it rolls back.
        try:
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
