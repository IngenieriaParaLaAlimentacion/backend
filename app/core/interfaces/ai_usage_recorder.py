from abc import ABC, abstractmethod

from app.domain.ai import AiUsageContext, LlmUsage


class IAiUsageRecorder(ABC):
    """Port that keeps a record of every billed AI call."""

    @abstractmethod
    async def record(self, context: AiUsageContext, usage: LlmUsage) -> None:
        """Record one billed call. Never raises."""
        ...
