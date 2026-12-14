from abc import ABC, abstractmethod

from app.domain.mail import EmailErrorType


class IEmailDeliveryRecorder(ABC):
    """Port that keeps the outcome of the last email deliveries."""

    @abstractmethod
    async def record(self, error_type: EmailErrorType | None) -> None:
        """Record one delivery: a success when ``error_type`` is None. Never
        raises."""
        ...
