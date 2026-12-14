from datetime import date
from unittest.mock import AsyncMock

import pytest

from app.exceptions.domain_exceptions import InvalidDateRangeError
from app.services.platform_admin_service import PlatformAdminService

TODAY = date(2026, 11, 29)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(
        "app.services.platform_admin_service.today_in_argentina", lambda: TODAY
    )


@pytest.mark.parametrize(
    "period",
    [
        # Before the first day of the current month, the default date_from.
        {"date_to": date(2026, 10, 15)},
        # After today, the default date_to.
        {"date_from": date(2026, 12, 1)},
    ],
    ids=["date_to_before_default_date_from", "date_from_after_default_date_to"],
)
async def test_ai_usage_period_inverted_by_its_defaults_is_rejected(period):
    """A single bound that ends up after or before its default raises."""
    service = PlatformAdminService(AsyncMock(), AsyncMock())

    with pytest.raises(InvalidDateRangeError):
        await service.get_ai_usage(**period)
