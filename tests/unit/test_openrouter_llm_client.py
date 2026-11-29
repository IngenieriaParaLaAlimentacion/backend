"""Inference transport, bounded work and privacy contracts."""

import asyncio
import base64
import contextlib
import copy
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.utils import format_datetime
from types import SimpleNamespace

import httpx
import pytest
import structlog
from pydantic import SecretStr

from app.core.interfaces.ai_usage_recorder import IAiUsageRecorder
from app.domain.ai import AiFeature, AiUsageContext, LlmKeyUsage, LlmUsage
from app.exceptions.domain_exceptions import (
    LlmClientError,
    LlmQuotaExhaustedError,
    LlmUnavailableError,
)
from app.services.llm.openrouter_llm_client import OpenRouterLlmClient
from app.services.llm.retry_policy import retry_after_seconds
from app.services.llm.structured_schema import structured_schema, without_bounds


@pytest.fixture
def configured_settings(monkeypatch):
    monkeypatch.setattr(
        "app.services.llm.openrouter_llm_client.random.uniform", lambda *_: 0
    )
    return SimpleNamespace(
        openrouter_api_key=SecretStr("test-key"),
        openrouter_receipt_models=["synthetic/model:free"],
        openrouter_recipe_models=["synthetic/model:free"],
        openrouter_allowed_providers=["synthetic-host"],
        openrouter_request_timeout_seconds=25,
        openrouter_completion_timeout_seconds=40,
        openrouter_max_output_tokens=8192,
    )


def completion(content='{"lines": []}', **message):
    return {
        "choices": [
            {"finish_reason": "stop", "message": {"content": content, **message}}
        ]
    }


def make_client(settings, handler):
    return OpenRouterLlmClient(
        settings=settings, transport=httpx.MockTransport(handler)
    )


async def test_image_schema_and_routing_are_explicit(configured_settings):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=completion())

    client = make_client(configured_settings, handler)
    try:
        assert await client.complete(
            prompt="synthetic",
            response_schema={"type": "object"},
            image=b"synthetic-image",
            image_content_type="image/png",
        ) == {"lines": []}
        payload = json.loads(calls[0].content)
        assert calls[0].url == "https://openrouter.ai/api/v1/chat/completions"
        assert calls[0].headers["Authorization"] == "Bearer test-key"
        assert payload["provider"] == {
            "only": ["synthetic-host"],
            "allow_fallbacks": False,
            "require_parameters": True,
            "data_collection": "deny",
        }
        assert payload["stream"] is False
        assert payload["max_tokens"] == 8192
        assert payload["response_format"]["json_schema"] == {
            "name": "structured_completion",
            "strict": True,
            "schema": {"type": "object", "required": [], "additionalProperties": False},
        }
        image = payload["messages"][0]["content"][1]["image_url"]["url"]
        assert (
            image
            == "data:image/png;base64," + base64.b64encode(b"synthetic-image").decode()
        )
    finally:
        await client.aclose()


@pytest.mark.parametrize("has_image", [False, True])
@pytest.mark.parametrize("providers", [[], ["synthetic-host"]])
async def test_configured_models_are_used_without_catalogue_requests(
    configured_settings,
    has_image,
    providers,
):
    configured_settings.openrouter_allowed_providers = providers
    configured_settings.openrouter_receipt_models = ["google/gemini-2.5-flash-lite"]
    configured_settings.openrouter_recipe_models = ["operator/recipe-model"]
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.url.path == "/api/v1/chat/completions"
        return httpx.Response(200, json=completion())

    client = make_client(configured_settings, handler)
    try:
        await client.complete(
            prompt="synthetic",
            response_schema={},
            image=b"image" if has_image else None,
            image_content_type="image/png" if has_image else None,
        )
        assert len(requests) == 1
        payload = json.loads(requests[0].content)
        expected = (
            "google/gemini-2.5-flash-lite" if has_image else "operator/recipe-model"
        )
        assert payload["model"] == expected
        if providers:
            assert payload["provider"]["only"] == providers
        else:
            assert "only" not in payload["provider"]
        assert "max_price" not in payload["provider"]
    finally:
        await client.aclose()


@pytest.mark.parametrize("status,body", [(429, {}), (200, {"error": {"code": 429}})])
@pytest.mark.parametrize("retry,expected", [("12", 12), ("bad", None), (None, None)])
async def test_quota_stops_without_fallback(
    configured_settings, status, body, retry, expected
):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            status, json=body, headers={"Retry-After": retry} if retry else {}
        )

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmQuotaExhaustedError) as caught:
            await client.complete(prompt="synthetic", response_schema={})
        assert caught.value.retry_after == expected
        assert len(calls) == 1
    finally:
        await client.aclose()


@pytest.mark.parametrize("status", [401, 402, 403])
@pytest.mark.parametrize("embedded", [False, True])
async def test_permanent_failure_does_not_retry(configured_settings, status, embedded):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200 if embedded else status, json={"error": {"code": status}}
        )

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmUnavailableError):
            await client.complete(prompt="synthetic", response_schema={})
        assert len(calls) == 1
    finally:
        await client.aclose()


@pytest.mark.parametrize("failure", ["transport", "html503", "404", "embedded503"])
async def test_shared_attempt_budget_and_configured_model_fallback(
    configured_settings, failure
):
    first = configured_settings.openrouter_recipe_models[0]
    second = "synthetic/second:free"
    configured_settings.openrouter_recipe_models.append(second)
    attempts = []

    def handler(request):
        attempts.append(json.loads(request.content))
        if len(attempts) == 1:
            if failure == "transport":
                raise httpx.ConnectError("private upstream body", request=request)
            if failure == "html503":
                return httpx.Response(503, text="private upstream body")
            if failure == "404":
                return httpx.Response(404, text="missing")
            return httpx.Response(200, json={"error": {"code": 503}})
        return httpx.Response(200, json=completion())

    client = OpenRouterLlmClient(
        settings=configured_settings, transport=httpx.MockTransport(handler)
    )
    try:
        await client.complete(prompt="synthetic", response_schema={})
        assert [p["model"] for p in attempts] == [first, second]
    finally:
        await client.aclose()


async def test_transport_exhaustion_is_sanitized(configured_settings):
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadError("PRIVATE upstream", request=request)

    client = make_client(configured_settings, handler)
    try:
        with structlog.testing.capture_logs() as logs:
            with pytest.raises(LlmUnavailableError) as caught:
                await client.complete(prompt="PRIVATE prompt", response_schema={})
        assert len(calls) == 2
        assert caught.value.__cause__ is None
        assert caught.value.__suppress_context__
        assert "PRIVATE" not in str(logs) + str(caught.value)
        assert "test-key" not in str(logs)
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {},
        {"choices": []},
        {"choices": [None]},
        {"choices": [1]},
        completion(""),
        completion("private invalid JSON"),
        completion("[]"),
        completion('"string"'),
        completion("null"),
        completion("1"),
        completion(refusal="private refusal"),
        {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]},
        {"error": {"code": 400, "message": "private error"}},
        {"error": {"code": "Infinity", "message": "private error"}},
    ],
)
async def test_invalid_envelopes_do_not_retry_or_leak_content(
    configured_settings, body
):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=body)

    client = make_client(configured_settings, handler)
    try:
        with structlog.testing.capture_logs() as logs:
            with pytest.raises(LlmClientError) as caught:
                await client.complete(prompt="private prompt", response_schema={})
        assert not isinstance(caught.value, LlmUnavailableError)
        assert len(calls) == 1
        assert "private" not in str(logs) + str(caught.value)
        assert caught.value.__cause__ is None
    finally:
        await client.aclose()


@pytest.mark.parametrize("status", [400, 422])
async def test_bad_schema_request_never_loosens_or_retries(configured_settings, status):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, json={"error": {"code": status}})

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmClientError):
            await client.complete(prompt="synthetic", response_schema={})
        assert len(calls) == 1
    finally:
        await client.aclose()


@pytest.mark.parametrize("has_image", [False, True])
async def test_models_given_for_the_call_replace_the_configured_ones(
    configured_settings, has_image
):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=completion())

    client = make_client(configured_settings, handler)
    try:
        await client.complete(
            prompt="synthetic",
            response_schema={},
            image=b"image" if has_image else None,
            image_content_type="image/png" if has_image else None,
            models=["operator/report-model"],
        )
        assert json.loads(requests[0].content)["model"] == "operator/report-model"
    finally:
        await client.aclose()


async def test_no_models_given_for_the_call_makes_no_network_calls(
    configured_settings,
):
    def handler(request):
        pytest.fail("Missing models must not make HTTP requests")

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmUnavailableError):
            await client.complete(prompt="synthetic", response_schema={}, models=[])
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "field,value",
    [
        ("openrouter_api_key", None),
        ("openrouter_recipe_models", []),
    ],
)
async def test_missing_config_is_lazy_and_makes_no_network_calls(
    configured_settings, field, value
):
    setattr(configured_settings, field, value)

    def handler(request):
        pytest.fail("Missing config must not make HTTP requests")

    client = OpenRouterLlmClient(
        settings=configured_settings, transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(LlmUnavailableError):
            await client.complete(prompt="synthetic", response_schema={})
    finally:
        await client.aclose()


@pytest.mark.parametrize("stage", ["inference", "backoff"])
async def test_total_deadline_cancels_all_stages_without_more_attempts(
    configured_settings, stage, monkeypatch
):
    monkeypatch.setattr(
        "app.services.llm.openrouter_llm_client.random.uniform", lambda *_: 1
    )
    configured_settings.openrouter_completion_timeout_seconds = 0.02
    calls = []
    cancelled = asyncio.Event()

    async def handler(request):
        calls.append(request.url.path)
        if stage == "inference":
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return httpx.Response(503)

    client = OpenRouterLlmClient(
        settings=configured_settings, transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(LlmUnavailableError):
            await asyncio.wait_for(
                client.complete(prompt="synthetic", response_schema={}), 1
            )
        assert calls.count("/api/v1/chat/completions") <= 1
        if stage != "backoff":
            assert cancelled.is_set()
    finally:
        await client.aclose()


async def test_external_cancellation_propagates(configured_settings):
    async def handler(request):
        raise asyncio.CancelledError

    client = OpenRouterLlmClient(
        settings=configured_settings, transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(asyncio.CancelledError):
            await client.complete(prompt="synthetic", response_schema={})
    finally:
        await client.aclose()


def test_schema_closes_nested_objects_preserves_refs_and_nullable_without_mutation():
    schema = {
        "type": "object",
        "title": "Receipt",
        "properties": {
            "line": {"$ref": "#/$defs/Line"},
            "optional": {"type": "number", "nullable": True, "default": None},
        },
        "$defs": {
            "Line": {"type": "object", "properties": {"text": {"type": "string"}}}
        },
    }
    original = copy.deepcopy(schema)
    normalized = structured_schema(schema)
    assert schema == original
    assert "title" not in normalized
    assert normalized["required"] == ["line", "optional"]
    assert normalized["additionalProperties"] is False
    assert normalized["properties"]["line"] == {"$ref": "#/$defs/Line"}
    assert normalized["properties"]["optional"] == {
        "anyOf": [{"type": "number"}, {"type": "null"}]
    }
    assert normalized["$defs"]["Line"]["additionalProperties"] is False


@pytest.mark.parametrize("field_name", ["title", "default", "nullable", "properties"])
def test_schema_preserves_field_and_definition_names(field_name):
    schema = {
        "type": "object",
        "properties": {
            field_name: {"$ref": f"#/$defs/{field_name}"},
        },
        "$defs": {
            field_name: {
                "type": "object",
                "title": "Metadata to remove",
                "properties": {
                    field_name: {"type": "string", "default": "example"},
                },
            },
        },
    }
    original = copy.deepcopy(schema)
    normalized = structured_schema(schema)
    assert schema == original
    assert normalized["required"] == [field_name]
    assert normalized["properties"][field_name] == {"$ref": f"#/$defs/{field_name}"}
    definition = normalized["$defs"][field_name]
    assert "title" not in definition
    assert definition["required"] == [field_name]
    assert definition["properties"][field_name] == {"type": "string"}
    assert definition["additionalProperties"] is False


def test_schema_preserves_literal_object_values():
    literal = {"title": "Example", "nullable": True, "default": "value"}
    schema = {"type": "object", "properties": {}, "enum": [literal]}
    assert structured_schema(schema)["enum"] == [literal]


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, None),
        ("", None),
        ("12", 12),
        ("0", None),
        ("-1", None),
        ("1.5", None),
        ("604801", None),
        ("bad", None),
        ("∞", None),
    ],
)
def test_retry_after_validation(value, expected):
    assert retry_after_seconds(value) == expected


def test_retry_after_http_date_and_past():
    future = datetime.now(timezone.utc) + timedelta(seconds=30)
    assert 29 <= retry_after_seconds(format_datetime(future)) <= 30
    assert retry_after_seconds(format_datetime(future - timedelta(days=1))) is None


@pytest.mark.parametrize("code", [float("inf"), float("nan"), [], {}])
def test_malformed_embedded_error_code_is_a_controlled_failure(code):
    response = httpx.Response(200, text=json.dumps({"error": {"code": code}}))
    with pytest.raises(LlmClientError):
        OpenRouterLlmClient._read_body(response)


async def test_unsupported_image_type_never_reaches_inference(configured_settings):
    def handler(request):
        pytest.fail("Unsupported images must not reach inference")

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmClientError):
            await client.complete(
                prompt="synthetic",
                response_schema={},
                image=b"x",
                image_content_type="image/gif",
            )
    finally:
        await client.aclose()


@pytest.mark.parametrize("status", [400, 422])
@pytest.mark.parametrize("embedded_code", [429, 503, 401])
async def test_http_schema_rejection_takes_precedence_over_embedded_code(
    configured_settings,
    status,
    embedded_code,
):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, json={"error": {"code": embedded_code}})

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmClientError) as caught:
            await client.complete(prompt="synthetic", response_schema={})
        assert type(caught.value) is LlmClientError
        assert len(calls) == 1
    finally:
        await client.aclose()


def test_bounds_are_left_out_of_every_nested_schema_without_mutation():
    schema = {
        "type": "object",
        "title": "Summary",
        "properties": {
            "text": {
                "type": "string",
                "minLength": 1,
                "maxLength": 5,
                "format": "uuid",
            },
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {"$ref": "#/$defs/Line"},
            },
        },
        "$defs": {"Line": {"type": "string", "maxLength": 9, "default": "x"}},
    }
    original = copy.deepcopy(schema)

    assert without_bounds(schema) == {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "items": {"type": "array", "items": {"$ref": "#/$defs/Line"}},
        },
        "$defs": {"Line": {"type": "string"}},
    }
    assert schema == original


@pytest.mark.parametrize("field_name", ["format", "default", "title", "maxLength"])
def test_bounds_keep_fields_named_like_a_bound_and_literal_values(field_name):
    literal = {"maxLength": 3}
    schema = {
        "type": "object",
        "properties": {
            field_name: {"type": "string", "maxLength": 9, "enum": [literal]}
        },
        "required": [field_name],
    }

    assert without_bounds(schema) == {
        "type": "object",
        "properties": {field_name: {"type": "string", "enum": [literal]}},
        "required": [field_name],
    }


USAGE_CONTEXT = AiUsageContext(AiFeature.RECEIPT, uuid.uuid4())
BILLED_USAGE = {"prompt_tokens": 1200, "completion_tokens": 300, "cost": 0.00042}


class RecordingUsage(IAiUsageRecorder):
    def __init__(self) -> None:
        self.records: list[tuple[AiUsageContext, LlmUsage]] = []

    async def record(self, context, usage) -> None:
        self.records.append((context, usage))


def make_recording_client(settings, handler):
    recorder = RecordingUsage()
    client = OpenRouterLlmClient(
        settings=settings,
        usage_recorder=recorder,
        transport=httpx.MockTransport(handler),
    )
    return client, recorder


async def test_billed_call_is_recorded_with_the_model_that_answered(
    configured_settings,
):
    def handler(request):
        body = {**completion(), "model": "synthetic/served", "usage": BILLED_USAGE}
        return httpx.Response(200, json=body)

    client, recorder = make_recording_client(configured_settings, handler)
    try:
        await client.complete(
            prompt="synthetic", response_schema={}, usage_context=USAGE_CONTEXT
        )
    finally:
        await client.aclose()

    assert recorder.records == [
        (
            USAGE_CONTEXT,
            LlmUsage(
                model="synthetic/served",
                prompt_tokens=1200,
                completion_tokens=300,
                cost=Decimal("0.00042"),
            ),
        )
    ]


async def test_billed_answer_that_cannot_be_used_is_recorded_all_the_same(
    configured_settings,
):
    def handler(request):
        body = {**completion(content="not json"), "usage": BILLED_USAGE}
        return httpx.Response(200, json=body)

    client, recorder = make_recording_client(configured_settings, handler)
    try:
        with pytest.raises(LlmClientError):
            await client.complete(
                prompt="synthetic", response_schema={}, usage_context=USAGE_CONTEXT
            )
    finally:
        await client.aclose()

    # The answer named no model, so the one requested is recorded.
    [(_, usage)] = recorder.records
    assert usage.model == configured_settings.openrouter_recipe_models[0]


async def test_slow_recording_never_turns_an_answer_into_a_failure(
    configured_settings,
):
    configured_settings.openrouter_completion_timeout_seconds = 0.05

    class SlowUsage(IAiUsageRecorder):
        async def record(self, context, usage) -> None:
            await asyncio.sleep(0.1)

    client = OpenRouterLlmClient(
        settings=configured_settings,
        usage_recorder=SlowUsage(),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={**completion(), "usage": BILLED_USAGE})
        ),
    )
    try:
        assert await client.complete(
            prompt="synthetic", response_schema={}, usage_context=USAGE_CONTEXT
        ) == {"lines": []}
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    ("response", "context"),
    [
        (httpx.Response(429, json={"usage": BILLED_USAGE}), USAGE_CONTEXT),
        (
            httpx.Response(200, json={**completion(), "usage": BILLED_USAGE}),
            None,
        ),
    ],
    ids=["provider_error", "no_context"],
)
async def test_call_is_not_recorded_on_error_or_without_context(
    configured_settings, response, context
):
    client, recorder = make_recording_client(configured_settings, lambda _: response)
    try:
        with contextlib.suppress(LlmClientError):
            await client.complete(
                prompt="synthetic", response_schema={}, usage_context=context
            )
    finally:
        await client.aclose()

    assert recorder.records == []


KEY_DATA = {
    "label": "synthetic",
    "usage": 25.5,
    "usage_daily": 1.25,
    "usage_weekly": 6,
    "usage_monthly": 20.75,
    "limit": None,
    "limit_remaining": None,
    "limit_reset": None,
}


async def test_key_usage_is_read_from_the_provider(configured_settings):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": KEY_DATA})

    client = make_client(configured_settings, handler)
    try:
        usage = await client.key_usage()
    finally:
        await client.aclose()

    assert calls[0].url == "https://openrouter.ai/api/v1/key"
    assert calls[0].headers["Authorization"] == "Bearer test-key"
    assert usage == LlmKeyUsage(
        usage=Decimal("25.5"),
        usage_daily=Decimal("1.25"),
        usage_weekly=Decimal("6"),
        usage_monthly=Decimal("20.75"),
        limit=None,
        limit_remaining=None,
        limit_reset=None,
    )


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": {"code": 401, "message": "bad key"}}),
        httpx.Response(200, json={"data": {"label": "missing usage"}}),
        httpx.Response(200, text="not json"),
    ],
    ids=["rejected", "incomplete", "not_json"],
)
async def test_key_usage_that_cannot_be_read_is_unavailable(
    configured_settings, response
):
    client = make_client(configured_settings, lambda _: response)
    try:
        with pytest.raises(LlmUnavailableError):
            await client.key_usage()
    finally:
        await client.aclose()


async def test_key_usage_without_a_key_makes_no_network_calls(configured_settings):
    configured_settings.openrouter_api_key = None

    def handler(request):
        pytest.fail("No key must mean no request")

    client = make_client(configured_settings, handler)
    try:
        with pytest.raises(LlmUnavailableError):
            await client.key_usage()
    finally:
        await client.aclose()
