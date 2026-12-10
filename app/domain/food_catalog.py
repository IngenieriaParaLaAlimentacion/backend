from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID

from app.domain.common_domains import IdentifierRefDomain, normalize_optional_str

if TYPE_CHECKING:
    # unit_conversion imports MeasurementUnit from this module.
    from app.domain.unit_conversion import MeasureOption


class MeasurementUnit(StrEnum):
    """Unit a food's stock quantity is persisted in."""

    UNIDADES = "unidades"
    KILOGRAMOS = "kilogramos"
    LITROS = "litros"


class EquivalenceKind(StrEnum):
    """Which factor a food equivalence gives."""

    DENSITY_G_ML = "density_g_ml"
    UNIT_WEIGHT_G = "unit_weight_g"


class EquivalenceMatchType(StrEnum):
    """Whether an equivalence was taken for the food itself or a similar one."""

    DIRECT = "direct"
    FAMILY = "family"


class EntryMeasure(StrEnum):
    """A measure a food movement line can be entered in.

    ``kilogramos``, ``litros`` and ``unidades`` share their value with
    ``MeasurementUnit``, so ``EntryMeasure(base_unit.value)`` is a food's own
    base unit as a measure.
    """

    GRAMOS = "gramos"
    KILOGRAMOS = "kilogramos"
    MILILITROS = "mililitros"
    LITROS = "litros"
    UNIDADES = "unidades"
    TAZA = "taza"
    VASO = "vaso"
    CUCHARON = "cucharon"
    CUCHARADA = "cucharada"
    CUCHARA_POSTRE = "cuchara_postre"
    CUCHARADITA = "cucharadita"


# The measures whose grams may come from a per-food row in food_measure_weights.
HOUSEHOLD_MEASURES: frozenset[EntryMeasure] = frozenset(
    {
        EntryMeasure.TAZA,
        EntryMeasure.VASO,
        EntryMeasure.CUCHARON,
        EntryMeasure.CUCHARADA,
        EntryMeasure.CUCHARA_POSTRE,
        EntryMeasure.CUCHARADITA,
    }
)


class NutrientGroup(StrEnum):
    """Which of SARA 2's two composition tables a nutrient belongs to."""

    MACRONUTRIENT = "macronutrient"
    VITAMIN = "vitamin"
    MINERAL = "mineral"
    FATTY_ACID = "fatty_acid"


class FoodSortOrder(StrEnum):
    """Sort orders accepted by the food catalog and food category listings."""

    NAME_ASC = "name_asc"
    NAME_DESC = "name_desc"


@dataclass
class FoodListingParams:
    """Query parameters for a paginated food catalog listing."""

    search: str | None = None
    category_id: UUID | None = None
    sort_order: FoodSortOrder = FoodSortOrder.NAME_ASC

    def __post_init__(self) -> None:
        self.search = normalize_optional_str(self.search)


@dataclass
class FoodCategoryListingParams:
    """Query parameters for the food category listing."""

    sort_order: FoodSortOrder = FoodSortOrder.NAME_ASC


@dataclass
class FoodListItemDomain:
    """A summarized food row for the catalog listing view, with the measures
    the food accepts."""

    id: UUID
    code: str
    name: str
    base_unit: MeasurementUnit
    category: IdentifierRefDomain
    measures: list["MeasureOption"] = field(default_factory=list)

    @classmethod
    def from_db(
        cls, food, measures: Sequence["MeasureOption"] = ()
    ) -> "FoodListItemDomain":
        """Build a list item from a food row with ``category`` loaded."""
        return cls(
            id=food.id,
            code=food.code,
            name=food.name,
            base_unit=food.base_unit,
            category=IdentifierRefDomain.from_db(food.category),
            measures=list(measures),
        )


@dataclass
class NutrientRefDomain:
    """A nutrient's own definition, as referenced from a food's composition."""

    id: UUID
    name: str
    unit: str
    group: NutrientGroup

    @classmethod
    def from_db(cls, nutrient) -> "NutrientRefDomain":
        return cls(
            id=nutrient.id,
            name=nutrient.name,
            unit=nutrient.unit,
            group=nutrient.group,
        )


@dataclass
class FoodNutrientValueDomain:
    """A single (food, nutrient) reading, as returned in a food's detail view."""

    nutrient: NutrientRefDomain
    amount_per_100g: Decimal

    @classmethod
    def from_db(cls, value) -> "FoodNutrientValueDomain":
        """Build from a FoodNutrientValue row with ``nutrient`` loaded."""
        return cls(
            nutrient=NutrientRefDomain.from_db(value.nutrient),
            amount_per_100g=value.amount_per_100g,
        )


class FoodNutrientRow(NamedTuple):
    """One (food, nutrient) reading with the food's GAPA group, no relations."""

    food_id: UUID
    gapa_category_code: str | None
    nutrient_code: str
    amount_per_100g: Decimal
    food_name: str = ""


# SARA 2's own table split: macronutrients (fatty acids as their sub-list)
# first, then vitamins/minerals — NutrientGroup's declaration order doesn't
# match this, so the order is spelled out explicitly rather than relied upon.
_NUTRIENT_GROUP_ORDER = {
    NutrientGroup.MACRONUTRIENT: 0,
    NutrientGroup.FATTY_ACID: 1,
    NutrientGroup.VITAMIN: 2,
    NutrientGroup.MINERAL: 3,
}


@dataclass
class FoodDetailDomain:
    """A food's full detail, including its nutrient composition and the
    measures it accepts."""

    id: UUID
    code: str
    name: str
    base_unit: MeasurementUnit
    category: IdentifierRefDomain
    nutrients: list[FoodNutrientValueDomain]
    measures: list["MeasureOption"] = field(default_factory=list)

    @classmethod
    def from_db(
        cls, food, measures: Sequence["MeasureOption"] = ()
    ) -> "FoodDetailDomain":
        """Build from a food row with ``category`` and ``nutrient_values``
        (each with its ``nutrient``) loaded.

        Nutrients are sorted by group then name — mirrors SARA 2's own split
        into a macronutrient table and a vitamins/minerals table, as a flat,
        client-groupable list rather than pre-nested by group.
        """
        nutrients = sorted(
            (FoodNutrientValueDomain.from_db(v) for v in food.nutrient_values),
            key=lambda v: (_NUTRIENT_GROUP_ORDER[v.nutrient.group], v.nutrient.name),
        )
        return cls(
            id=food.id,
            code=food.code,
            name=food.name,
            base_unit=food.base_unit,
            category=IdentifierRefDomain.from_db(food.category),
            nutrients=nutrients,
            measures=list(measures),
        )
