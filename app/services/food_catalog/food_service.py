from uuid import UUID

from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.food_catalog import (
    FoodCategoryListingParams,
    FoodDetailDomain,
    FoodListingParams,
    FoodListItemDomain,
)
from app.domain.pagination import PaginatedResult
from app.exceptions.domain_exceptions import FoodNotFoundError
from app.models.food_catalog.food_category import FoodCategory
from app.services.food_lines import measures_for


class FoodService:
    """Business logic for reading the food catalog and its categories."""

    def __init__(self, uow: IUnitOfWork) -> None:
        self.uow = uow

    async def list_categories(
        self, params: FoodCategoryListingParams
    ) -> list[FoodCategory]:
        """Return every food category, sorted per ``params.sort_order``."""
        return await self.uow.food_category_repo.get_all(params.sort_order)

    async def get_food(self, food_id: UUID) -> FoodDetailDomain:
        """Return a food's full detail, including its nutrient composition and
        the measures it accepts.

        Raises:
            FoodNotFoundError: If no food with that id exists.
        """
        food = await self.uow.food_repo.get_by_id(food_id)
        if food is None:
            raise FoodNotFoundError(str(food_id))
        measures = await measures_for(self.uow, [food])
        return FoodDetailDomain.from_db(food, measures=measures[food.id])

    async def list_foods(
        self,
        page: int,
        page_size: int,
        params: FoodListingParams,
    ) -> PaginatedResult[FoodListItemDomain]:
        """Return a paginated, filtered and sorted list of foods, each with the
        measures it accepts."""
        page = max(1, page)
        offset = (page - 1) * page_size
        foods, total = await self.uow.food_repo.list(
            limit=page_size, offset=offset, params=params
        )
        measures = await measures_for(self.uow, foods)
        return PaginatedResult.build(
            items=[
                FoodListItemDomain.from_db(food, measures=measures[food.id])
                for food in foods
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
