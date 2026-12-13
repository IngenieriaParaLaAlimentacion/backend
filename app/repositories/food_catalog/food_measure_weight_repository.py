from collections import defaultdict
from collections.abc import Collection
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.food_catalog import EntryMeasure
from app.models.food_catalog.food_measure_weight import FoodMeasureWeight


class FoodMeasureWeightRepository:
    """Persistence operations for FoodMeasureWeight entities."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, weight: FoodMeasureWeight) -> FoodMeasureWeight:
        """Stage a new food measure weight for insertion."""
        self.db.add(weight)
        return weight

    async def update(self, weight: FoodMeasureWeight) -> FoodMeasureWeight:
        """Persist changes made to an existing food measure weight."""
        await self.db.flush()
        return weight

    async def get_all(self) -> list[FoodMeasureWeight]:
        """Return every stored food measure weight."""
        # Loads the whole table: meant for the seed, not request-time code.
        result = await self.db.execute(select(FoodMeasureWeight))
        return list(result.scalars().all())

    async def get_grams_by_food_ids(
        self, food_ids: Collection[UUID]
    ) -> dict[UUID, dict[EntryMeasure, Decimal]]:
        """Return the grams of each household measure, per food.

        Only foods with at least one measure weight are in the mapping.
        """
        if not food_ids:
            return {}

        result = await self.db.execute(
            select(
                FoodMeasureWeight.food_id,
                FoodMeasureWeight.measure,
                FoodMeasureWeight.grams,
            ).where(FoodMeasureWeight.food_id.in_(food_ids))
        )
        grams: dict[UUID, dict[EntryMeasure, Decimal]] = defaultdict(dict)
        for food_id, measure, value in result.all():
            grams[food_id][measure] = value
        return dict(grams)
