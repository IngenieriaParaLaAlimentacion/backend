from abc import ABC, abstractmethod
from typing import Any

from app.domain.ai import AiUsageContext, LlmKeyUsage
from app.exceptions.domain_exceptions import LlmUnavailableError


class ILlmClient(ABC):
    """Port for structured text and optional image completions.

    Receipt and recipe callers supply prompts and wire schemas. The adapter
    validates the response envelope and JSON object shape; callers retain
    authoritative domain and per-item validation.
    """

    @abstractmethod
    async def complete(
        self,
        *,
        prompt: str,
        response_schema: dict[str, Any],
        image: bytes | None = None,
        image_content_type: str | None = None,
        models: list[str] | None = None,
        usage_context: AiUsageContext | None = None,
    ) -> dict[str, Any]:
        """Return a parsed JSON object requested through response_schema.

        ``models`` picks the models for this call; without it the adapter picks
        them by whether an image is sent. With ``usage_context``, every billed
        attempt is recorded for that feature and establishment.

        Raises:
            LlmQuotaExhaustedError: provider usage limit prevented completion.
            LlmUnavailableError: no eligible endpoint completed the request.
            LlmClientError: invalid, refused or incomplete structured content.
        """
        ...

    async def key_usage(self) -> LlmKeyUsage:
        """Return the spending and limit of the provider API key.

        Raises:
            LlmUnavailableError: the key is not configured or the provider did
                not answer.
        """
        raise LlmUnavailableError("Key usage is not available")

    async def aclose(self) -> None:
        """Release resources owned by this client."""
        return None
