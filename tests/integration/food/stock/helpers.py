from decimal import Decimal


async def _balance(establishment_id, food_id) -> Decimal | None:
    """Read one balance straight from the table, or None if there is no row."""
    from app.db.database import AsyncSessionLocal
    from app.repositories.food_stock.food_stock_repository import FoodStockRepository

    async with AsyncSessionLocal() as session:
        held = await FoodStockRepository(session).get_many(establishment_id, [food_id])
        return held.get(food_id)


INTAKES_URL = "/api/v1/food-intakes"
OUTFLOWS_URL = "/api/v1/food-outflows"


def _intake_body(establishment_id, items, **overrides) -> dict:
    body = {
        "establishment_id": str(establishment_id),
        "occurred_at": "2026-09-01T10:00:00Z",
        "origin_type": "other",
        "is_recurring": False,
        "items": [_line(*item) for item in items],
    }
    return {**body, **overrides}


def _outflow_body(establishment_id, items, **overrides) -> dict:
    body = {
        "establishment_id": str(establishment_id),
        "occurred_at": "2026-09-02T10:00:00Z",
        "category": "other",
        "items": [_line(*item) for item in items],
    }
    return {**body, **overrides}


def _line(food_id, quantity, measure: str | None = None) -> dict:
    """A request line, carrying ``measure`` only when one is given."""
    line = {"food_id": str(food_id), "quantity": str(quantity)}
    if measure is not None:
        line["measure"] = measure
    return line
