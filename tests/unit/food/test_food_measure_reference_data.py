from tests.unit.nutrition.helpers import read_reference_csv


def test_no_measure_weight_for_a_food_stocked_in_litres():
    """food_measure_weights.csv holds no row for a food stocked in litres."""
    # A household measure of a litre food converts by its capacity; a gram
    # weight would bring the density back and give a volume the spoon cannot hold.
    litre_foods = {
        row["code"]
        for row in read_reference_csv("foods.csv")
        if row["base_unit"] == "litros"
    }
    rows = read_reference_csv("food_measure_weights.csv")

    assert [r["food_code"] for r in rows if r["food_code"] in litre_foods] == []
