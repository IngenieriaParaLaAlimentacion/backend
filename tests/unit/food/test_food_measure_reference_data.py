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


def test_no_density_for_produce_counted_by_the_whole_piece():
    """A food weighed by its gross piece has no density in food_equivalences.csv."""
    # A density would offer cups and spoons of a whole papa; such produce is
    # received and handed out by weight or by the piece.
    rows = read_reference_csv("food_equivalences.csv")
    whole_pieces = {
        r["food_code"]
        for r in rows
        if r["kind"] == "unit_weight_g" and "P. Bruto" in r["source_ref"]
    }

    assert [
        r["food_code"]
        for r in rows
        if r["kind"] == "density_g_ml" and r["food_code"] in whole_pieces
    ] == []
