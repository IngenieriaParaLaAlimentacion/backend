from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.food_catalog import EntryMeasure, MeasurementUnit, NutrientGroup
from app.schemas.common import IdentifierRefSchema
from app.schemas.types import PlainDecimal


class FoodCategoryRefResponse(IdentifierRefSchema):
    pass


class FoodMeasureOption(BaseModel):
    """A measure a food accepts and how much of its base unit one of it is."""

    model_config = ConfigDict(from_attributes=True)

    measure: EntryMeasure
    base_per_measure: PlainDecimal = Field(
        description=(
            "Base-unit amount of one `measure`, to 28 significant digits. A "
            "quantity in `measure` registers as quantity × base_per_measure, "
            "multiplied exactly and rounded half-to-even to 0.001 (kilogramos, "
            "litros) or to a whole number (unidades)."
        )
    )


class FoodListItem(BaseModel):
    """A summarized food row for the catalog listing view."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    base_unit: MeasurementUnit
    category: FoodCategoryRefResponse
    measures: list[FoodMeasureOption] = Field(
        description=(
            "Measures a line of this food may be entered in, the base unit "
            "first. Absent on servers that predate entered measures."
        )
    )


class NutrientRefResponse(BaseModel):
    """A nutrient's own definition, as referenced from a food's composition."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    unit: str
    group: NutrientGroup


class FoodNutrientValueItem(BaseModel):
    """A single (food, nutrient) reading in a food's detail view."""

    model_config = ConfigDict(from_attributes=True)

    nutrient: NutrientRefResponse
    amount_per_100g: Decimal


class FoodDetailResponse(FoodListItem):
    """A food's full detail, including its nutrient composition."""

    nutrients: list[FoodNutrientValueItem]
