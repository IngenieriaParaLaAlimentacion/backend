from decimal import Decimal

import pytest

from app.domain.food_catalog import EntryMeasure
from app.schemas.food_catalog.food_schema import FoodMeasureOption


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # str() of a normalized Decimal would give "1E+3" and "1E-7"
        ("1000", "1000"),
        ("0.0000001", "0.0000001"),
        ("0.2000", "0.2"),
        ("0.0009708737864077669902912621359", "0.0009708737864077669902912621359"),
    ],
)
def test_base_per_measure_is_a_plain_decimal_string(value, expected):
    """A factor is sent as a positional decimal string, never in exponent form."""
    option = FoodMeasureOption(
        measure=EntryMeasure.GRAMOS, base_per_measure=Decimal(value)
    )

    assert option.model_dump(mode="json")["base_per_measure"] == expected
