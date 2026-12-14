from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.ai import (
    AiEstablishmentUsage,
    AiFeature,
    AiFeatureUsage,
    AiUsageTotals,
)
from app.models.establishments.establishment import Establishment
from app.models.platform import AiUsageRecord

_CALLS = func.count(AiUsageRecord.id).label("calls")
_PROMPT_TOKENS = func.coalesce(func.sum(AiUsageRecord.prompt_tokens), 0).label(
    "prompt_tokens"
)
_COMPLETION_TOKENS = func.coalesce(func.sum(AiUsageRecord.completion_tokens), 0).label(
    "completion_tokens"
)
_COST = func.coalesce(func.sum(AiUsageRecord.cost), 0).label("cost")
_SUMS = (_CALLS, _PROMPT_TOKENS, _COMPLETION_TOKENS, _COST)


class AiUsageRepository:
    """Persistence operations for the record of billed AI calls."""

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _filtered(
        columns: tuple[Any, ...],
        start: datetime,
        end: datetime,
        establishment_id: UUID | None,
        feature: AiFeature | None,
    ) -> Select:
        """Select ``columns`` over the calls made in ``[start, end)`` that match
        the filters given."""
        stmt = select(*columns).where(
            AiUsageRecord.created_at >= start, AiUsageRecord.created_at < end
        )
        if establishment_id is not None:
            stmt = stmt.where(AiUsageRecord.establishment_id == establishment_id)
        if feature is not None:
            stmt = stmt.where(AiUsageRecord.feature == feature)
        return stmt

    @staticmethod
    def _sums(row: Any) -> dict[str, Any]:
        return {
            "calls": row.calls,
            "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens,
            "cost": row.cost,
        }

    async def add(self, record: AiUsageRecord) -> None:
        """Persist one billed call."""
        self.db.add(record)
        await self.db.flush()

    async def totals(
        self,
        start: datetime,
        end: datetime,
        establishment_id: UUID | None = None,
        feature: AiFeature | None = None,
    ) -> AiUsageTotals:
        """Return the calls, tokens and cost added up over the matching calls."""
        result = await self.db.execute(
            self._filtered(_SUMS, start, end, establishment_id, feature)
        )
        return AiUsageTotals(**self._sums(result.one()))

    async def by_feature(
        self,
        start: datetime,
        end: datetime,
        establishment_id: UUID | None = None,
        feature: AiFeature | None = None,
    ) -> list[AiFeatureUsage]:
        """Return the matching usage per feature, costliest first."""
        stmt = (
            self._filtered(
                (AiUsageRecord.feature, *_SUMS), start, end, establishment_id, feature
            )
            .group_by(AiUsageRecord.feature)
            .order_by(_COST.desc(), AiUsageRecord.feature)
        )
        result = await self.db.execute(stmt)
        return [
            AiFeatureUsage(feature=row.feature, **self._sums(row))
            for row in result.all()
        ]

    async def by_establishment(
        self,
        start: datetime,
        end: datetime,
        establishment_id: UUID | None = None,
        feature: AiFeature | None = None,
    ) -> list[AiEstablishmentUsage]:
        """Return the matching usage per establishment, costliest first.

        Calls of deleted establishments are grouped with no id and no name.
        """
        stmt = (
            self._filtered(
                (AiUsageRecord.establishment_id, Establishment.name, *_SUMS),
                start,
                end,
                establishment_id,
                feature,
            )
            .outerjoin(
                Establishment, Establishment.id == AiUsageRecord.establishment_id
            )
            .group_by(AiUsageRecord.establishment_id, Establishment.name)
            .order_by(_COST.desc(), Establishment.name)
        )
        result = await self.db.execute(stmt)
        return [
            AiEstablishmentUsage(
                establishment_id=row.establishment_id,
                name=row.name,
                **self._sums(row),
            )
            for row in result.all()
        ]
