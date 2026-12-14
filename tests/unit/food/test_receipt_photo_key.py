import uuid

import pytest

from app.domain.food_intake import establishment_of

ESTABLISHMENT = uuid.uuid4()


def test_receipt_photo_key_names_its_establishment():
    key = f"food-intake-receipts/{ESTABLISHMENT}/{uuid.uuid4()}.png"
    assert establishment_of(key) == ESTABLISHMENT


@pytest.mark.parametrize(
    "key",
    [
        f"other-files/{ESTABLISHMENT}/photo.png",
        "food-intake-receipts/not-a-uuid/photo.png",
        f"food-intake-receipts/{ESTABLISHMENT}",
    ],
    ids=["other_prefix", "folder_not_an_id", "no_file_name"],
)
def test_key_outside_the_receipt_photo_layout_names_no_establishment(key):
    assert establishment_of(key) is None
