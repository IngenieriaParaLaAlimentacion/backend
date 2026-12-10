import uuid
from decimal import Decimal

import pytest

from tests.integration.food.stock.helpers import (
    INTAKES_URL,
    OUTFLOWS_URL,
    _balance,
    _intake_body,
    _outflow_body,
)
from tests.integration.helpers import seed_conversion_factors


class TestRegisterIntake:
    async def test_intake_creates_the_stock(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id, [(foods.rice, "25.5"), (foods.eggs, "360")]
            ),
            headers=headers,
        )

        assert response.status_code == 201
        body = response.json()
        assert body["origin_type"] == "other"
        assert body["is_recurring"] is False
        assert len(body["items"]) == 2
        units = {item["food"]["name"]: item["unit"] for item in body["items"]}
        assert units == {"Arroz": "kilogramos", "Huevo": "unidades"}
        # Lines sent without a measure, as older clients do, carry no entry.
        assert all(item["entered"] is None for item in body["items"])
        assert await _balance(db_establishment.id, foods.rice) == Decimal("25.500")

    async def test_a_measured_line_is_converted_and_echoes_what_was_entered(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await seed_conversion_factors(foods.eggs, unit_weight_g="50")

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id,
                [(foods.rice, "500", "gramos"), (foods.eggs, "600", "gramos")],
            ),
            headers=headers,
        )

        assert response.status_code == 201
        rice, eggs = response.json()["items"]
        assert Decimal(rice["quantity"]) == Decimal("0.5")
        assert rice["entered"]["measure"] == "gramos"
        assert Decimal(rice["entered"]["quantity"]) == 500
        assert Decimal(eggs["quantity"]) == 12
        assert await _balance(db_establishment.id, foods.rice) == Decimal("0.500")
        assert await _balance(db_establishment.id, foods.eggs) == Decimal("12.000")

    async def test_a_household_measure_uses_the_food_specific_grams(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await seed_conversion_factors(
            foods.rice, density_g_ml="0.85", measure_grams={"cucharada": "10"}
        )

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "3", "cucharada")]),
            headers=headers,
        )

        assert response.status_code == 201
        # 3 x 10 g, not the 3 x 15 ml x 0.85 the density would give.
        assert await _balance(db_establishment.id, foods.rice) == Decimal("0.030")

    async def test_an_unconvertible_line_answers_422_and_persists_nothing(
        self, client, field_worker_with_access, db_establishment, foods, app
    ) -> None:
        from sqlalchemy import func, select

        from app.db.database import AsyncSessionLocal
        from app.models.food_intakes.food_intake import FoodIntake

        headers, _ = field_worker_with_access
        await seed_conversion_factors(foods.eggs, unit_weight_g="50")

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id,
                [(foods.rice, "1"), (foods.eggs, "10", "gramos")],
            ),
            headers=headers,
        )

        assert response.status_code == 422
        body = response.json()
        assert body["type"] == "/errors/unconvertible-quantity"
        assert body["food_id"] == str(foods.eggs)
        assert body["measure"] == "gramos"
        assert body["reason"] == "rounds_to_zero"
        assert await _balance(db_establishment.id, foods.rice) is None
        assert await _balance(db_establishment.id, foods.eggs) is None
        async with AsyncSessionLocal() as session:
            count = await session.execute(select(func.count()).select_from(FoodIntake))
            assert count.scalar_one() == 0

    async def test_a_replayed_measured_intake_returns_the_stored_entry(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        """A replay answers with what was stored, whatever the re-sent body says."""
        headers, _ = field_worker_with_access
        intake_id = str(uuid.uuid4())

        first = await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id, [(foods.rice, "500", "gramos")], id=intake_id
            ),
            headers=headers,
        )
        second = await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id, [(foods.rice, "500", "kilogramos")], id=intake_id
            ),
            headers=headers,
        )

        assert first.status_code == 201
        assert second.status_code == 200
        (line,) = second.json()["items"]
        assert line["entered"]["measure"] == "gramos"
        assert Decimal(line["entered"]["quantity"]) == 500
        assert await _balance(db_establishment.id, foods.rice) == Decimal("0.500")

    async def test_replayed_intake_does_not_double_the_stock(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        """The whole point of the replay short-circuit."""
        headers, _ = field_worker_with_access
        body = _intake_body(
            db_establishment.id,
            [(foods.rice, "10")],
            id=str(uuid.uuid4()),
            origin_type="foundation",
            is_recurring=True,
        )

        first = await client.post(INTAKES_URL, json=body, headers=headers)
        second = await client.post(INTAKES_URL, json=body, headers=headers)

        assert first.status_code == 201
        assert second.status_code == 200
        assert first.json()["origin_type"] == "foundation"
        assert second.json()["origin_type"] == "foundation"
        assert first.json()["is_recurring"] is second.json()["is_recurring"] is True
        assert await _balance(db_establishment.id, foods.rice) == Decimal("10.000")

    async def test_missing_or_invalid_metadata_returns_canonical_422(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        valid = _intake_body(db_establishment.id, [(foods.rice, "1")])
        invalid = (
            {key: value for key, value in valid.items() if key != "origin_type"},
            {key: value for key, value in valid.items() if key != "is_recurring"},
            {**valid, "origin_type": "unknown"},
            {**valid, "origin_type": "social_organization"},
            {**valid, "is_recurring": "true"},
            {**valid, "is_recurring": 1},
        )
        for body in invalid:
            response = await client.post(INTAKES_URL, json=body, headers=headers)
            assert response.status_code == 422
            assert response.json()["type"] == "/errors/validation-failed"
        assert await _balance(db_establishment.id, foods.rice) is None

    async def test_repeated_lines_of_one_food_add_up(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        """Two lines of the same food are their sum, not the last one."""
        headers, _ = field_worker_with_access

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id, [(foods.rice, "10"), (foods.rice, "2.5")]
            ),
            headers=headers,
        )

        assert response.status_code == 201
        assert len(response.json()["items"]) == 2
        assert await _balance(db_establishment.id, foods.rice) == Decimal("12.500")

    async def test_unknown_food_answers_404(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(uuid.uuid4(), "1")]),
            headers=headers,
        )

        assert response.status_code == 404
        assert response.json()["type"].endswith("food-not-found")

    async def test_field_worker_without_access_is_refused(
        self,
        client,
        make_field_worker_with_access,
        db_establishment,
        foods,
        other_establishment_id,
    ) -> None:
        headers, _ = await make_field_worker_with_access(other_establishment_id)

        response = await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "1")]),
            headers=headers,
        )

        assert response.status_code == 403


class TestRegisterOutflow:
    @pytest.mark.parametrize(
        "category", ["family_delivery", "kitchen", "discard", "other"]
    )
    async def test_each_category_is_stored_and_returned(
        self, client, field_worker_with_access, db_establishment, foods, category
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(
                db_establishment.id, [(foods.rice, "4")], category=category
            ),
            headers=headers,
        )

        assert response.status_code == 201
        assert response.json()["category"] == category
        assert await _balance(db_establishment.id, foods.rice) == Decimal("6.000")

    async def test_legacy_omission_records_other_and_keeps_comments(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )
        body = _outflow_body(
            db_establishment.id, [(foods.rice, "1")], comments="Legacy detail"
        )
        del body["category"]

        response = await client.post(OUTFLOWS_URL, json=body, headers=headers)

        assert response.status_code == 201
        assert response.json()["category"] == "other"
        assert response.json()["comments"] == "Legacy detail"

    async def test_non_other_stores_comments_and_spends_stock(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(
                db_establishment.id,
                [(foods.rice, "4")],
                category="family_delivery",
                comments="Familia Gonzales",
            ),
            headers=headers,
        )

        assert response.status_code == 201
        assert response.json()["comments"] == "Familia Gonzales"
        assert await _balance(db_establishment.id, foods.rice) == Decimal("6.000")

    @pytest.mark.parametrize("category", [None, "unknown"])
    async def test_invalid_category_is_rejected_without_spending(
        self, client, field_worker_with_access, db_establishment, foods, category
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(
                db_establishment.id, [(foods.rice, "4")], category=category
            ),
            headers=headers,
        )

        assert response.status_code == 422
        assert response.json()["type"] == "/errors/validation-failed"
        assert await _balance(db_establishment.id, foods.rice) == Decimal("10.000")

    async def test_replay_keeps_original_category_and_balance(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )
        outflow_id = str(uuid.uuid4())
        original = _outflow_body(
            db_establishment.id,
            [(foods.rice, "4")],
            id=outflow_id,
            category="kitchen",
        )

        first = await client.post(OUTFLOWS_URL, json=original, headers=headers)
        retry = await client.post(
            OUTFLOWS_URL,
            json={**original, "category": "discard"},
            headers=headers,
        )

        assert first.status_code == 201
        assert retry.status_code == 200
        assert retry.json()["category"] == "kitchen"
        assert await _balance(db_establishment.id, foods.rice) == Decimal("6.000")

    async def test_outflow_subtracts_from_the_stock(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(db_establishment.id, [(foods.rice, "4")]),
            headers=headers,
        )

        assert response.status_code == 201
        assert await _balance(db_establishment.id, foods.rice) == Decimal("6.000")

    async def test_repeated_lines_of_one_food_are_spent_together(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        """Folded into one spend, so the balance answers the total once."""
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(
                db_establishment.id, [(foods.rice, "7"), (foods.rice, "6")]
            ),
            headers=headers,
        )

        assert response.status_code == 409
        body = response.json()
        assert body["requested"] == "13"
        assert body["available"] == "10.000"
        assert await _balance(db_establishment.id, foods.rice) == Decimal("10.000")

    async def test_outflow_beyond_the_stock_answers_409_and_persists_nothing(
        self, client, field_worker_with_access, db_establishment, foods, app
    ) -> None:
        from sqlalchemy import func, select

        from app.db.database import AsyncSessionLocal
        from app.models.food_outflows.food_outflow import FoodOutflow

        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(db_establishment.id, [(foods.rice, "11")]),
            headers=headers,
        )

        assert response.status_code == 409
        body = response.json()
        assert body["type"].endswith("insufficient-stock")
        assert body["available"] == "10.000"
        assert body["requested"] == "11"
        assert await _balance(db_establishment.id, foods.rice) == Decimal("10.000")

        async with AsyncSessionLocal() as session:
            count = await session.execute(select(func.count()).select_from(FoodOutflow))
            assert count.scalar_one() == 0

    async def test_a_second_line_failing_rolls_back_the_first(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        """No half-applied outflow: the covered line must not stick."""
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(
                db_establishment.id, [(foods.rice, "10"), (foods.eggs, "5")]
            ),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(
                db_establishment.id, [(foods.rice, "2"), (foods.eggs, "99")]
            ),
            headers=headers,
        )

        assert response.status_code == 409
        # The covered line is not the one that failed: the error must name eggs.
        assert response.json()["food_id"] == str(foods.eggs)
        assert await _balance(db_establishment.id, foods.rice) == Decimal("10.000")
        assert await _balance(db_establishment.id, foods.eggs) == Decimal("5.000")

    async def test_a_measured_outflow_beyond_the_stock_answers_409_in_the_base_unit(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access
        await client.post(
            INTAKES_URL,
            json=_intake_body(db_establishment.id, [(foods.rice, "10")]),
            headers=headers,
        )
        spent = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(db_establishment.id, [(foods.rice, "500", "gramos")]),
            headers=headers,
        )

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(db_establishment.id, [(foods.rice, "11000", "gramos")]),
            headers=headers,
        )

        assert spent.status_code == 201
        assert response.status_code == 409
        body = response.json()
        assert Decimal(body["requested"]) == Decimal("11")
        assert body["available"] == "9.500"
        assert await _balance(db_establishment.id, foods.rice) == Decimal("9.500")

    async def test_outflow_of_a_never_received_food_answers_409(
        self, client, field_worker_with_access, db_establishment, foods
    ) -> None:
        headers, _ = field_worker_with_access

        response = await client.post(
            OUTFLOWS_URL,
            json=_outflow_body(db_establishment.id, [(foods.eggs, "1")]),
            headers=headers,
        )

        assert response.status_code == 409
        assert response.json()["available"] == "0"
