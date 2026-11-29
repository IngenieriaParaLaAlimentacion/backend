import asyncio
import base64
import json
import random
from decimal import Decimal
from typing import Any

import httpx
import structlog
from fastapi import status

from app.core.interfaces.ai_usage_recorder import IAiUsageRecorder
from app.core.interfaces.llm_client import ILlmClient
from app.domain.ai import AiUsageContext, LlmKeyUsage, LlmUsage
from app.exceptions.domain_exceptions import (
    LlmClientError,
    LlmQuotaExhaustedError,
    LlmUnavailableError,
)
from app.services.llm.retry_policy import retry_after_seconds
from app.services.llm.structured_schema import structured_schema

logger = structlog.get_logger()

_MAX_ATTEMPTS = 2
_RETRY_BACKOFF_MAX_SECONDS = 2


class _PermanentUnavailable(LlmUnavailableError):
    pass


def _optional_decimal(value: Any) -> Decimal | None:
    """Return the value as a Decimal, keeping None."""
    return None if value is None else Decimal(str(value))


class OpenRouterLlmClient(ILlmClient):
    """Structured text and image completions through configured OpenRouter models."""

    def __init__(
        self,
        *,
        settings,
        usage_recorder: IAiUsageRecorder | None = None,
        transport=None,
    ):
        self.settings = settings
        self.usage_recorder = usage_recorder
        self._http = httpx.AsyncClient(
            base_url="https://openrouter.ai/api/v1/",
            timeout=httpx.Timeout(settings.openrouter_request_timeout_seconds),
            follow_redirects=False,
            transport=transport,
        )

    async def key_usage(self) -> LlmKeyUsage:
        """Return the spending and limit of the API key, as OpenRouter reports them.

        Raises:
            LlmUnavailableError: the key is not configured, or OpenRouter did not
                answer with the key's data.
        """
        key = self.settings.openrouter_api_key
        if not key:
            raise LlmUnavailableError("Inference is not configured")
        try:
            response = await self._http.get(
                "key", headers={"Authorization": f"Bearer {key.get_secret_value()}"}
            )
            response.raise_for_status()
            data = response.json()["data"]
            return LlmKeyUsage(
                usage=Decimal(str(data["usage"])),
                usage_daily=Decimal(str(data["usage_daily"])),
                usage_weekly=Decimal(str(data["usage_weekly"])),
                usage_monthly=Decimal(str(data["usage_monthly"])),
                limit=_optional_decimal(data.get("limit")),
                limit_remaining=_optional_decimal(data.get("limit_remaining")),
                limit_reset=data.get("limit_reset"),
            )
        except (httpx.HTTPError, ArithmeticError, KeyError, TypeError, ValueError):
            logger.warning("llm.key_usage_unavailable", gateway="openrouter")
            raise LlmUnavailableError("Key usage unavailable") from None

    async def aclose(self) -> None:
        """Close reusable network connections."""
        if self._http.is_closed:
            return
        try:
            await self._http.aclose()
        except Exception:
            raise LlmClientError("Inference transport cleanup failed") from None

    @staticmethod
    def _read_body(response: httpx.Response) -> dict[str, Any]:
        """Return the response body, or raise for a response that reports an
        error."""
        code = response.status_code
        has_error = code >= status.HTTP_400_BAD_REQUEST
        body = {}
        if not has_error:
            try:
                body = response.json()
            except ValueError:
                raise LlmClientError(
                    "Provider returned invalid response JSON"
                ) from None
            if not isinstance(body, dict):
                raise LlmClientError("Provider returned a non-object response")
            has_error = "error" in body
            error = body.get("error")
            if isinstance(error, dict):
                try:
                    code = int(error.get("code", code))
                except (OverflowError, TypeError, ValueError):
                    pass
        if has_error:
            if code == status.HTTP_429_TOO_MANY_REQUESTS:
                raise LlmQuotaExhaustedError(
                    retry_after_seconds(response.headers.get("Retry-After"))
                )
            if code in {
                status.HTTP_401_UNAUTHORIZED,
                status.HTTP_402_PAYMENT_REQUIRED,
                status.HTTP_403_FORBIDDEN,
            }:
                raise _PermanentUnavailable("Provider configuration unavailable")
            if (
                code
                in {
                    status.HTTP_404_NOT_FOUND,
                    status.HTTP_408_REQUEST_TIMEOUT,
                }
                or code >= status.HTTP_500_INTERNAL_SERVER_ERROR
            ):
                raise LlmUnavailableError("Provider unavailable")
            raise LlmClientError("Provider rejected structured completion")
        return body

    @staticmethod
    def _read_content(body: dict[str, Any]) -> dict[str, Any]:
        """Return the JSON object the completion holds."""
        try:
            choice = body["choices"][0]
            message = choice["message"]
            if choice.get("finish_reason") != "stop" or message.get("refusal"):
                raise ValueError("Incomplete or refused completion")
            content = message["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Missing completion content")
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError("Completion is not an object")
            return result
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            raise LlmClientError(
                "Provider returned invalid structured content"
            ) from None

    @staticmethod
    def _read_usage(body: dict[str, Any], requested_model: str) -> LlmUsage | None:
        """Return the usage the provider reported, or None if it reported none."""
        usage = body.get("usage")
        if not isinstance(usage, dict):
            return None
        model = body.get("model")
        try:
            return LlmUsage(
                model=model if isinstance(model, str) and model else requested_model,
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                cost=Decimal(str(usage.get("cost") or 0)),
            )
        except (ArithmeticError, TypeError, ValueError):
            return None

    async def _record_usage(
        self,
        context: AiUsageContext | None,
        body: dict[str, Any],
        requested_model: str,
    ) -> None:
        """Record the usage of a billed attempt when a context was given."""
        if context is None or self.usage_recorder is None:
            return
        usage = self._read_usage(body, requested_model)
        if usage is not None:
            await self.usage_recorder.record(context, usage)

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
        """Return one parsed JSON object within a single completion budget."""
        try:
            async with asyncio.timeout(
                self.settings.openrouter_completion_timeout_seconds
            ):
                body, model = await self._complete(
                    prompt=prompt,
                    response_schema=response_schema,
                    image=image,
                    image_content_type=image_content_type,
                    models=models,
                )
        except TimeoutError:
            raise LlmUnavailableError("Completion deadline exceeded") from None
        # Outside the deadline: recording must not turn an answer into a failure.
        # Recorded before the content is checked: an invalid answer is billed all
        # the same.
        await self._record_usage(usage_context, body, model)
        return self._read_content(body)

    async def _complete(
        self,
        *,
        prompt,
        response_schema,
        image,
        image_content_type,
        models,
    ) -> tuple[dict[str, Any], str]:
        """Return the response body of the first attempt that got one, and the
        model it was asked of."""
        settings = self.settings
        key = settings.openrouter_api_key
        if models is not None:
            configured = models
        elif image is not None:
            configured = settings.openrouter_receipt_models
        else:
            configured = settings.openrouter_recipe_models
        providers = settings.openrouter_allowed_providers
        if not key or not configured:
            raise LlmUnavailableError("Inference is not configured")
        models = list(dict.fromkeys(configured))
        content = [{"type": "text", "text": prompt}]
        if image is not None:
            if image_content_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise LlmClientError("Unsupported completion image type")
            encoded = base64.b64encode(image).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image_content_type};base64,{encoded}"},
                }
            )
        schema = structured_schema(response_schema)
        for attempt in range(_MAX_ATTEMPTS):
            model = models[min(attempt, len(models) - 1)]
            payload = {
                "model": model,
                "stream": False,
                "messages": [{"role": "user", "content": content}],
                "max_tokens": settings.openrouter_max_output_tokens,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "structured_completion",
                        "strict": True,
                        "schema": schema,
                    },
                },
                "provider": {
                    "allow_fallbacks": False,
                    "require_parameters": True,
                    "data_collection": "deny",
                },
            }
            if providers:
                payload["provider"]["only"] = providers
            logger.info(
                "llm.call",
                gateway="openrouter",
                model=model,
                attempt=attempt + 1,
                has_image=image is not None,
            )
            try:
                response = await self._http.post(
                    "chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {key.get_secret_value()}"},
                )
                return self._read_body(response), model
            except (LlmQuotaExhaustedError, _PermanentUnavailable):
                raise  # Account quota/auth failures are not fixed by model fallback.
            except (httpx.TransportError, LlmUnavailableError) as exc:
                logger.warning(
                    "llm.unavailable",
                    gateway="openrouter",
                    model=model,
                    attempt=attempt + 1,
                    error_type=type(exc).__name__,
                )
                if attempt + 1 == _MAX_ATTEMPTS:
                    raise LlmUnavailableError("Inference attempts exhausted") from None
                await asyncio.sleep(random.uniform(0, _RETRY_BACKOFF_MAX_SECONDS))
        raise LlmUnavailableError("Inference attempts exhausted")
