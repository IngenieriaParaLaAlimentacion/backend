import csv
from decimal import Decimal
from pathlib import Path

REFERENCE_DATA = Path(__file__).parents[3] / "app" / "reference_data"


def _csv_rows(file: str, key: str, value: str) -> dict[tuple[str, str], tuple]:
    """The rows of a reference CSV, keyed by (food code, ``key``)."""
    with open(REFERENCE_DATA / file, newline="", encoding="utf-8") as f:
        return {
            (row["food_code"], row[key]): (
                Decimal(row[value]),
                row["source"],
                row["source_ref"],
                row["match_type"],
            )
            for row in csv.DictReader(f)
        }


async def _stored_rows(model, key: str, value: str) -> dict[tuple[str, str], tuple]:
    """The stored rows of a per-food factor table, keyed like the CSV rows."""
    from sqlalchemy import select

    from app.db.database import AsyncSessionLocal
    from app.models.food_catalog.food import Food

    async with AsyncSessionLocal() as session:
        rows = await session.execute(
            select(Food.code, model).join(model, model.food_id == Food.id)
        )
        return {
            (code, getattr(row, key).value): (
                getattr(row, value),
                row.source,
                row.source_ref,
                row.match_type.value,
            )
            for code, row in rows.all()
        }


def _csv_equivalences() -> dict[tuple[str, str], tuple]:
    return _csv_rows("food_equivalences.csv", "kind", "value")


async def _stored_equivalences() -> dict[tuple[str, str], tuple]:
    from app.models.food_catalog.food_equivalence import FoodEquivalence

    return await _stored_rows(FoodEquivalence, "kind", "value")


def _csv_measure_weights() -> dict[tuple[str, str], tuple]:
    return _csv_rows("food_measure_weights.csv", "measure", "grams")


async def _stored_measure_weights() -> dict[tuple[str, str], tuple]:
    from app.models.food_catalog.food_measure_weight import FoodMeasureWeight

    return await _stored_rows(FoodMeasureWeight, "measure", "grams")


async def test_seed_loads_every_csv_row_and_can_run_twice(app):
    """Seeding twice stores exactly the rows of the CSV, with no duplicates."""
    import seed_food_catalog as seed

    await seed.seed_food_catalog()
    await seed.seed_food_catalog()

    assert await _stored_equivalences() == _csv_equivalences()
    assert await _stored_measure_weights() == _csv_measure_weights()


async def test_seed_restores_a_value_changed_in_the_database(app):
    """Seeding again overwrites stored values with the ones in the CSV."""
    from sqlalchemy import update

    import seed_food_catalog as seed
    from app.db.database import AsyncSessionLocal
    from app.models.food_catalog.food_equivalence import FoodEquivalence
    from app.models.food_catalog.food_measure_weight import FoodMeasureWeight

    await seed.seed_food_catalog()
    async with AsyncSessionLocal() as session:
        await session.execute(update(FoodEquivalence).values(value=Decimal("9.9999")))
        await session.execute(update(FoodMeasureWeight).values(grams=Decimal("9.9999")))
        await session.commit()

    await seed.seed_food_catalog()

    assert await _stored_equivalences() == _csv_equivalences()
    assert await _stored_measure_weights() == _csv_measure_weights()
