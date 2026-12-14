import asyncio
import uuid
from decimal import Decimal

import pytest
from structlog.testing import capture_logs

from app.db.recorders import AiUsageRecorder, EmailDeliveryRecorder
from app.domain.ai import AiFeature, AiUsageContext, LlmUsage
from app.domain.mail import EmailErrorType


class _BrokenUnitOfWork:
    async def __aenter__(self):
        raise ConnectionError("database down")

    async def __aexit__(self, *args):
        return False


class _StuckUnitOfWork:
    async def __aenter__(self):
        await asyncio.Event().wait()

    async def __aexit__(self, *args):
        return False


async def _record_ai_usage():
    await AiUsageRecorder().record(
        AiUsageContext(AiFeature.REPORT, uuid.uuid4()),
        LlmUsage("synthetic/model", 10, 5, Decimal("0.001")),
    )


async def _record_email_failure():
    await EmailDeliveryRecorder().record(EmailErrorType.CONNECTION)


_RECORDERS = [
    pytest.param(_record_ai_usage, "ai_usage.record_failed", id="ai_usage"),
    pytest.param(
        _record_email_failure, "email_delivery.record_failed", id="email_delivery"
    ),
]


@pytest.mark.parametrize(("record", "event"), _RECORDERS)
async def test_failure_to_record_is_logged_and_never_raised(monkeypatch, record, event):
    monkeypatch.setattr("app.db.recorders.UnitOfWork", _BrokenUnitOfWork)

    with capture_logs() as logs:
        await record()

    [entry] = [log for log in logs if log["event"] == event]
    assert entry["error_type"] == "ConnectionError"


@pytest.mark.parametrize(("record", "event"), _RECORDERS)
async def test_recording_that_takes_too_long_is_given_up_and_logged(
    monkeypatch, record, event
):
    monkeypatch.setattr("app.db.recorders.UnitOfWork", _StuckUnitOfWork)
    monkeypatch.setattr("app.db.recorders._RECORD_TIMEOUT_SECONDS", 0.01)

    with capture_logs() as logs:
        await record()

    [entry] = [log for log in logs if log["event"] == event]
    assert entry["error_type"] == "TimeoutError"


async def test_failed_ai_usage_record_names_its_feature(monkeypatch):
    monkeypatch.setattr("app.db.recorders.UnitOfWork", _BrokenUnitOfWork)

    with capture_logs() as logs:
        await _record_ai_usage()

    [entry] = [log for log in logs if log["event"] == "ai_usage.record_failed"]
    assert entry["feature"] == "report"
