import asyncio
import uuid
from decimal import Decimal

from structlog.testing import capture_logs

from app.domain.ai import AiFeature, AiUsageContext, LlmUsage
from app.services.llm.ai_usage_recorder import AiUsageRecorder


async def test_failure_to_record_is_logged_and_never_raised(monkeypatch):
    class BrokenUnitOfWork:
        async def __aenter__(self):
            raise ConnectionError("database down")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(
        "app.services.llm.ai_usage_recorder.UnitOfWork", BrokenUnitOfWork
    )

    with capture_logs() as logs:
        await AiUsageRecorder().record(
            AiUsageContext(AiFeature.REPORT, uuid.uuid4()),
            LlmUsage("synthetic/model", 10, 5, Decimal("0.001")),
        )

    [entry] = [log for log in logs if log["event"] == "ai_usage.record_failed"]
    assert (entry["feature"], entry["error_type"]) == ("report", "ConnectionError")


async def test_recording_that_takes_too_long_is_given_up_and_logged(monkeypatch):
    class StuckUnitOfWork:
        async def __aenter__(self):
            await asyncio.Event().wait()

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(
        "app.services.llm.ai_usage_recorder.UnitOfWork", StuckUnitOfWork
    )
    monkeypatch.setattr(
        "app.services.llm.ai_usage_recorder._RECORD_TIMEOUT_SECONDS", 0.01
    )

    with capture_logs() as logs:
        await AiUsageRecorder().record(
            AiUsageContext(AiFeature.REPORT, uuid.uuid4()),
            LlmUsage("synthetic/model", 10, 5, Decimal("0.001")),
        )

    [entry] = [log for log in logs if log["event"] == "ai_usage.record_failed"]
    assert entry["error_type"] == "TimeoutError"
