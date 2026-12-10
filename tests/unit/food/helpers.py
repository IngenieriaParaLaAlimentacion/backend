from unittest.mock import AsyncMock

from app.domain.unit_conversion import ConversionFactors


def factors_for_every_food(factors: ConversionFactors) -> AsyncMock:
    """A factors lookup that, like the repository, answers for every food asked."""
    return AsyncMock(side_effect=lambda food_ids: dict.fromkeys(food_ids, factors))
