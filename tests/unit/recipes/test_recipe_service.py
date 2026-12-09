from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.domain.ai import AiFeature, AiUsageContext
from app.domain.user import UserActor, UserRole
from app.exceptions.domain_exceptions import AiDisabledError
from app.schemas.recipes.recipe_schema import (
    CandidateBatch,
    CandidateEnvelope,
    RecommendationInput,
)
from app.services.recipes.generation import RecipeGenerator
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


async def test_generation_is_recorded_as_recipe_usage_of_its_establishment(
    monkeypatch,
):
    contexts = []

    class CapturingGenerator:
        def __init__(self, llm, nutrition_service, usage_context):
            contexts.append(usage_context)

        async def generate(self, data, snapshot):
            return []

    monkeypatch.setattr(
        "app.services.recipes.recipe_service.RecipeGenerator", CapturingGenerator
    )
    service = RecipeService(AsyncMock(), AsyncMock())
    service._generation_snapshot = AsyncMock(return_value=MagicMock())
    service._response = MagicMock()
    data = RecommendationInput(
        establishment_id=uuid4(), children_count=30, meal_type="lunch"
    )

    await service.generate(data, UserActor(user_id=uuid4(), role=UserRole.ADMIN))

    assert contexts == [AiUsageContext(AiFeature.RECIPE, data.establishment_id)]


async def test_every_generator_call_carries_its_usage_context():
    context = AiUsageContext(AiFeature.RECIPE, uuid4())
    llm = AsyncMock()
    llm.complete = AsyncMock(return_value={"candidates": []})
    generator = RecipeGenerator(llm, AsyncMock(), context)

    await generator._completion(
        "selection", "select.txt", {}, CandidateBatch, CandidateEnvelope
    )

    assert llm.complete.await_args.kwargs["usage_context"] == context
