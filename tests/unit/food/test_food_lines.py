"""Unit tests for resolving request lines and listing a food's measures."""

import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.domain.food_catalog import EntryMeasure, MeasurementUnit
from app.domain.unit_conversion import ConversionFactors, allowed_measures
from app.exceptions.domain_exceptions import UnconvertibleQuantityError
from app.schemas.food_intakes.food_intake_schema import FoodLineRequest
from app.services.food_lines import (
    aggregate_quantities,
    measures_for,
    resolve_lines,
)

RICE = SimpleNamespace(id=uuid.uuid4(), base_unit=MeasurementUnit.KILOGRAMOS)
EGGS = SimpleNamespace(id=uuid.uuid4(), base_unit=MeasurementUnit.UNIDADES)
# Made-up factors: an egg weighs 50 g, and nothing is known about rice.
FACTORS = {
    RICE.id: ConversionFactors(),
    EGGS.id: ConversionFactors(unit_weight_g=Decimal(50)),
}


@pytest.fixture
def uow():
    """A mocked UoW whose catalog holds rice and eggs."""
    _uow = AsyncMock()
    _uow.food_repo.get_by_ids = AsyncMock(return_value=[RICE, EGGS])
    _uow.food_equivalence_repo.get_factors_by_food_ids = AsyncMock(
        side_effect=lambda food_ids: {food_id: FACTORS[food_id] for food_id in food_ids}
    )
    return _uow


def _line(food, quantity: str, measure: EntryMeasure | None = None):
    return FoodLineRequest(food_id=food.id, quantity=Decimal(quantity), measure=measure)


async def test_lines_without_a_measure_keep_their_quantity_and_read_no_factors(uow):
    """Old clients and recipes send base units and cost no factor query."""
    (line,) = await resolve_lines(uow, [_line(RICE, "2.5")])

    assert line.food is RICE
    assert line.quantity == Decimal("2.5")
    assert line.entered_quantity is None
    assert line.entered_measure is None
    uow.food_equivalence_repo.get_factors_by_food_ids.assert_not_awaited()


async def test_a_measured_line_is_converted_and_keeps_what_was_entered(uow):
    (line,) = await resolve_lines(uow, [_line(EGGS, "600", EntryMeasure.GRAMOS)])

    assert line.quantity == Decimal(12)
    assert line.entered_quantity == Decimal(600)
    assert line.entered_measure is EntryMeasure.GRAMOS


async def test_factors_are_read_once_for_the_measured_foods_only(uow):
    await resolve_lines(
        uow,
        [
            _line(RICE, "1"),
            _line(EGGS, "600", EntryMeasure.GRAMOS),
            _line(EGGS, "1", EntryMeasure.KILOGRAMOS),
        ],
    )

    uow.food_equivalence_repo.get_factors_by_food_ids.assert_awaited_once_with(
        {EGGS.id}
    )


async def test_the_first_unconvertible_line_raises_naming_it(uow):
    with pytest.raises(UnconvertibleQuantityError) as error:
        await resolve_lines(
            uow,
            [
                _line(RICE, "1"),
                # 10 g of a 50 g egg rounds to no egg at all
                _line(EGGS, "10", EntryMeasure.GRAMOS),
                # rice has no unit weight
                _line(RICE, "3", EntryMeasure.UNIDADES),
            ],
        )

    assert error.value.extensions == {
        "food_id": str(EGGS.id),
        "measure": "gramos",
        "reason": "rounds_to_zero",
    }


async def test_aggregate_sums_converted_quantities_per_food(uow):
    lines = await resolve_lines(
        uow, [_line(EGGS, "600", EntryMeasure.GRAMOS), _line(EGGS, "3")]
    )

    assert aggregate_quantities(lines) == {EGGS.id: Decimal(15)}


async def test_measures_for_reads_every_food_factors_once(uow):
    measures = await measures_for(uow, [RICE, EGGS])

    assert measures == {
        RICE.id: allowed_measures(MeasurementUnit.KILOGRAMOS, FACTORS[RICE.id]),
        EGGS.id: allowed_measures(MeasurementUnit.UNIDADES, FACTORS[EGGS.id]),
    }
    uow.food_equivalence_repo.get_factors_by_food_ids.assert_awaited_once_with(
        {RICE.id, EGGS.id}
    )
