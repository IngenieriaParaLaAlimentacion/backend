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
