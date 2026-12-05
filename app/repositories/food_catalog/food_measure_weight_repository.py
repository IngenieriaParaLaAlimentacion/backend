from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
        """Return every stored food measure weight.

        Loads the whole table, so it belongs to the seed and not to request-time
        code.
        """
        result = await self.db.execute(select(FoodMeasureWeight))
        return list(result.scalars().all())
