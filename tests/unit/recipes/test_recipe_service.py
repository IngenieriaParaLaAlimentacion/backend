from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.domain.user import UserActor, UserRole
from app.exceptions.domain_exceptions import AiDisabledError
from app.schemas.recipes.recipe_schema import RecommendationInput
from app.services.recipes.recipe_service import RecipeService


async def test_generation_with_ai_turned_off_is_rejected_without_calling_the_llm(
    stub_ai_switches,
):
    uow = AsyncMock()
    stub_ai_switches(uow, platform=False)
    llm = AsyncMock()
    data = RecommendationInput(
        establishment_id=uuid4(), children_count=30, meal_type="lunch"
    )
    actor = UserActor(user_id=uuid4(), role=UserRole.ADMIN)

    with pytest.raises(AiDisabledError):
        await RecipeService(uow, llm).generate(data, actor)

    llm.complete.assert_not_awaited()
    uow.recipe_repo.create.assert_not_awaited()
