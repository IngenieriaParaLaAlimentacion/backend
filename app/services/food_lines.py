"""Food lines and measures shared by the services that read and move food."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.food_catalog import EntryMeasure
from app.domain.unit_conversion import (
    MeasureOption,
    Unconverted,
    allowed_measures,
    to_base_unit,
)
from app.exceptions.domain_exceptions import (
    FoodNotFoundError,
    UnconvertibleQuantityError,
)
from app.models.food_catalog.food import Food
from app.schemas.food_intakes.food_intake_schema import FoodLineRequest


@dataclass(frozen=True)
class ResolvedLine:
    """A request line with its catalog food and its quantity in the base unit.

    ``entered_quantity`` and ``entered_measure`` are what the user typed, and
    are both None when the line was sent in the base unit.
    """

    food: Food
    quantity: Decimal
    entered_quantity: Decimal | None = None
    entered_measure: EntryMeasure | None = None


async def resolve_lines(
    uow: IUnitOfWork, items: Sequence[FoodLineRequest]
) -> list[ResolvedLine]:
    """Resolve each line's food and convert its quantity to the food's base unit.

    The factors of every food on a line with a measure are read in one query;
    a request with no measured line reads none.

    Raises:
        FoodNotFoundError: a line references a food that does not exist.
        UnconvertibleQuantityError: the first line, in request order, whose
            quantity cannot be converted to its food's base unit.
    """
    foods = await _resolve_foods(uow, [item.food_id for item in items])
    measured = {item.food_id for item in items if item.measure is not None}
    factors = (
        await uow.food_equivalence_repo.get_factors_by_food_ids(measured)
        if measured
        else {}
    )

    lines: list[ResolvedLine] = []
    for item in items:
        food = foods[item.food_id]
        if item.measure is None:
            lines.append(ResolvedLine(food=food, quantity=item.quantity))
            continue
        result = to_base_unit(
            item.quantity, item.measure, food.base_unit, factors[food.id]
        )
        if isinstance(result, Unconverted):
            raise UnconvertibleQuantityError(
                food_id=str(food.id),
                measure=item.measure.value,
                reason=result.reason.value,
            )
        lines.append(
            ResolvedLine(
                food=food,
                quantity=result.value,
                entered_quantity=item.quantity,
                entered_measure=item.measure,
            )
        )
    return lines


def aggregate_quantities(lines: Iterable[ResolvedLine]) -> dict[UUID, Decimal]:
    """Sum the lines' base-unit quantities per food, one entry per food."""
    totals: dict[UUID, Decimal] = {}
    for line in lines:
        totals[line.food.id] = totals.get(line.food.id, Decimal(0)) + line.quantity
    return totals


async def measures_for(
    uow: IUnitOfWork, foods: Collection[Food]
) -> dict[UUID, list[MeasureOption]]:
    """Return the measures each food accepts, reading all their factors at once."""
    factors = await uow.food_equivalence_repo.get_factors_by_food_ids(
        {food.id for food in foods}
    )
    return {
        food.id: allowed_measures(food.base_unit, factors[food.id]) for food in foods
    }


async def _resolve_foods(uow: IUnitOfWork, food_ids: list[UUID]) -> dict[UUID, Food]:
    """Return the referenced catalog foods, keyed by id.

    Raises:
        FoodNotFoundError: a referenced food does not exist.
    """
    # Resolved up front rather than left to the foreign key: a bad reference
    # must answer 404 naming the food, not surface as an integrity error. The
    # rows are kept and attached to the lines, so building the response does
    # not have to read them back.
    rows = await uow.food_repo.get_by_ids(food_ids)
    found = {food.id: food for food in rows}
    for food_id in food_ids:
        if food_id not in found:
            raise FoodNotFoundError(str(food_id))
    return found
