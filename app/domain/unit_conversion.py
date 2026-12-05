from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Context, Decimal, Inexact, InvalidOperation
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import NamedTuple, assert_never

from app.domain.food_catalog import HOUSEHOLD_MEASURES, EntryMeasure, MeasurementUnit
from app.domain.printed_quantity import MAX_LINE_QUANTITY
from app.domain.printed_unit import PrintedUnit, normalize_printed_unit


class ConversionFailure(StrEnum):
    """Why a quantity could not be converted."""

    MISSING_DENSITY = "missing_density"
    MISSING_UNIT_WEIGHT = "missing_unit_weight"
    UNSUPPORTED_UNIT = "unsupported_unit"
    MISSING_MEASURE_WEIGHT = "missing_measure_weight"
    ROUNDS_TO_ZERO = "rounds_to_zero"
    EXCEEDS_MAX_QUANTITY = "exceeds_max_quantity"


# UBA "Equivalencias de capacidades": taza tipo café con leche, vaso común,
# cucharón, cuchara sopera, cuchara de postre and cuchara de té.
HOUSEHOLD_CAPACITY_ML: Mapping[EntryMeasure, Decimal] = MappingProxyType(
    {
        EntryMeasure.TAZA: Decimal(250),
        EntryMeasure.VASO: Decimal(200),
        EntryMeasure.CUCHARON: Decimal(100),
        EntryMeasure.CUCHARADA: Decimal(15),
        EntryMeasure.CUCHARA_POSTRE: Decimal(10),
        EntryMeasure.CUCHARADITA: Decimal(5),
    }
)

# The household measures that are spoons rather than cups.
_SPOONS: frozenset[EntryMeasure] = frozenset(
    {EntryMeasure.CUCHARADA, EntryMeasure.CUCHARA_POSTRE, EntryMeasure.CUCHARADITA}
)

# Wide enough to hold a line quantity (at most 12 significant digits) times a
# base-per-measure factor (at most 28) with no rounding at all.
_EXACT_PRODUCT = Context(
    prec=40, rounding=ROUND_HALF_EVEN, traps=[Inexact, InvalidOperation]
)


@dataclass(frozen=True)
class ConversionFactors:
    """A food's known equivalences; None means the food has none of that kind.

    ``measure_grams`` holds the grams one household measure of the food weighs,
    for the household measures the food has its own value for.

    Raises:
        ValueError: a factor is given and is not positive, or ``measure_grams``
            holds a measure that is not a household one.
    """

    density_g_ml: Decimal | None = None
    unit_weight_g: Decimal | None = None
    # Excluded from the hash: a dict is unhashable, and the two scalar factors
    # already tell most foods apart.
    measure_grams: Mapping[EntryMeasure, Decimal] = field(
        default_factory=dict, hash=False
    )

    def __post_init__(self) -> None:
        for name in ("density_g_ml", "unit_weight_g"):
            value = getattr(self, name)
            if value is not None and value <= 0:
                raise ValueError(f"{name} must be positive, got {value}")
        for measure, grams in self.measure_grams.items():
            if measure not in HOUSEHOLD_MEASURES:
                raise ValueError(
                    f"measure_grams only holds household measures, got {measure}"
                )
            if grams <= 0:
                raise ValueError(
                    f"measure_grams[{measure}] must be positive, got {grams}"
                )


@dataclass(frozen=True)
class Converted:
    """A quantity that was converted, expressed in the target unit."""

    value: Decimal


@dataclass(frozen=True)
class Unconverted:
    """A quantity that could not be converted, and why."""

    reason: ConversionFailure


ConversionResult = Converted | Unconverted


@dataclass(frozen=True)
class MeasureOption:
    """A measure a food accepts and how much of its base unit one of it is.

    ``base_per_measure`` is exact, not rounded: a quantity entered in
    ``measure`` converts to ``quantity * base_per_measure`` rounded to the base
    unit's precision.
    """

    measure: EntryMeasure
    base_per_measure: Decimal


class _Dimension(Enum):
    """What a unit measures, named after the unit its size is counted in."""

    MASS = "grams"
    VOLUME = "millilitres"
    COUNT = "units"


class _Measure(NamedTuple):
    """A unit as its dimension and how many grams, millilitres or units it is."""

    dimension: _Dimension
    size: Decimal


_BASE_UNIT_MEASURE: dict[MeasurementUnit, _Measure] = {
    MeasurementUnit.KILOGRAMOS: _Measure(_Dimension.MASS, Decimal(1000)),
    MeasurementUnit.LITROS: _Measure(_Dimension.VOLUME, Decimal(1000)),
    MeasurementUnit.UNIDADES: _Measure(_Dimension.COUNT, Decimal(1)),
}

_PRINTED_UNIT_MEASURE: dict[PrintedUnit, _Measure] = {
    PrintedUnit.GRAMOS: _Measure(_Dimension.MASS, Decimal(1)),
    PrintedUnit.KILOGRAMOS: _Measure(_Dimension.MASS, Decimal(1000)),
    PrintedUnit.MILILITROS: _Measure(_Dimension.VOLUME, Decimal(1)),
    PrintedUnit.CENTILITROS: _Measure(_Dimension.VOLUME, Decimal(10)),
    PrintedUnit.LITROS: _Measure(_Dimension.VOLUME, Decimal(1000)),
    PrintedUnit.UNIDADES: _Measure(_Dimension.COUNT, Decimal(1)),
}

_ENTRY_MEASURE: dict[EntryMeasure, _Measure] = {
    EntryMeasure.GRAMOS: _Measure(_Dimension.MASS, Decimal(1)),
    EntryMeasure.KILOGRAMOS: _Measure(_Dimension.MASS, Decimal(1000)),
    EntryMeasure.MILILITROS: _Measure(_Dimension.VOLUME, Decimal(1)),
    EntryMeasure.LITROS: _Measure(_Dimension.VOLUME, Decimal(1000)),
    EntryMeasure.UNIDADES: _Measure(_Dimension.COUNT, Decimal(1)),
    # A household measure is its capacity in millilitres: a liquid stocked by
    # volume converts by capacity alone; anything else goes through grams.
    **{
        measure: _Measure(_Dimension.VOLUME, capacity)
        for measure, capacity in HOUSEHOLD_CAPACITY_ML.items()
    },
}

# The entered measure that is each base unit itself, always offered first.
_BASE_UNIT_ENTRY: dict[MeasurementUnit, EntryMeasure] = {
    MeasurementUnit.KILOGRAMOS: EntryMeasure.KILOGRAMOS,
    MeasurementUnit.LITROS: EntryMeasure.LITROS,
    MeasurementUnit.UNIDADES: EntryMeasure.UNIDADES,
}

# Kilograms and litres are persisted as Numeric(10, 3); units are counted whole.
_BASE_UNIT_QUANTUM: dict[MeasurementUnit, Decimal] = {
    MeasurementUnit.KILOGRAMOS: Decimal("0.001"),
    MeasurementUnit.LITROS: Decimal("0.001"),
    MeasurementUnit.UNIDADES: Decimal(1),
}


def to_grams(
    quantity: Decimal, base_unit: MeasurementUnit, factors: ConversionFactors
) -> ConversionResult:
    """Convert ``quantity`` of a food's ``base_unit`` to grams.

    Kilograms need no factor, litres need ``factors.density_g_ml`` and units
    need ``factors.unit_weight_g``. A missing factor is returned as
    ``Unconverted`` with its reason. The result is not rounded.
    """
    grams_per_unit = _grams_per(_BASE_UNIT_MEASURE[base_unit], factors)
    if isinstance(grams_per_unit, ConversionFailure):
        return Unconverted(grams_per_unit)
    return Converted(quantity * grams_per_unit)


def from_grams(
    grams: Decimal, base_unit: MeasurementUnit, factors: ConversionFactors
) -> ConversionResult:
    """Convert ``grams`` of a food to its ``base_unit``.

    Kilograms need no factor, litres need ``factors.density_g_ml`` and units
    need ``factors.unit_weight_g``. A missing factor is returned as
    ``Unconverted`` with its reason. The result is not rounded.
    """
    grams_per_unit = _grams_per(_BASE_UNIT_MEASURE[base_unit], factors)
    if isinstance(grams_per_unit, ConversionFailure):
        return Unconverted(grams_per_unit)
    return Converted(grams / grams_per_unit)


def _printed_to_base_unit(
    quantity: Decimal,
    printed_unit: PrintedUnit | None,
    base_unit: MeasurementUnit,
    factors: ConversionFactors,
) -> ConversionResult:
    """Convert a quantity printed on a receipt to the food's ``base_unit``.

    A printed unit of the same dimension as ``base_unit`` converts with no
    factor. Any other goes through grams and needs the factors both units
    call for. A missing ``printed_unit`` is returned as ``Unconverted`` with
    ``UNSUPPORTED_UNIT``, and a missing factor with its reason. The result is
    rounded half-to-even to three decimals, or to a whole number for units.
    """
    if printed_unit is None:
        return Unconverted(ConversionFailure.UNSUPPORTED_UNIT)

    printed = _PRINTED_UNIT_MEASURE[printed_unit]
    per_one = _base_per(printed, _grams_per(printed, factors), base_unit, factors)
    if isinstance(per_one, ConversionFailure):
        return Unconverted(per_one)
    return Converted(_scale_to_base(quantity, per_one, base_unit))


def prefill_from_printed(
    quantity: Decimal | None,
    unit_text: str | None,
    base_unit: MeasurementUnit,
    factors: ConversionFactors,
) -> tuple[Decimal, MeasurementUnit] | None:
    """Convert a receipt-printed quantity to the food's base unit, to prefill.

    Returns the ``(quantity, unit)`` pair to prefill, or None when there is no
    positive quantity, the printed quantity cannot be converted (see
    ``_printed_to_base_unit``), or the result is zero or too large for a line.
    """
    if quantity is None or quantity <= 0:
        return None

    result = _printed_to_base_unit(
        quantity, normalize_printed_unit(unit_text), base_unit, factors
    )
    if isinstance(result, Converted):
        result = _fit_line(result.value)
    # A line needs a positive quantity that fits it; anything else is left for
    # the user to enter rather than offered and then rejected.
    if isinstance(result, Unconverted):
        return None

    return result.value, base_unit


def to_base_unit(
    quantity: Decimal,
    measure: EntryMeasure,
    base_unit: MeasurementUnit,
    factors: ConversionFactors,
) -> ConversionResult:
    """Convert a quantity entered in ``measure`` to the food's ``base_unit``.

    A measure of the same dimension as ``base_unit`` converts by size alone. Any
    other goes through grams: a household measure weighs the food's own grams
    for it when known, else its capacity times the density. The result is
    ``quantity`` times ``allowed_measures``' ``base_per_measure``, multiplied
    exactly and rounded once, half-to-even, to three decimals, or to a whole
    number for units. A missing factor, a result of zero or one too large for a
    line is returned as ``Unconverted`` with its reason.
    """
    per_one = _entry_base_per(measure, base_unit, factors)
    if isinstance(per_one, ConversionFailure):
        return Unconverted(per_one)
    return _measured_line(quantity, per_one, base_unit)


def allowed_measures(
    base_unit: MeasurementUnit, factors: ConversionFactors
) -> list[MeasureOption]:
    """List the measures a food converts from, each with its exact base amount.

    The food's base unit comes first, then every other measure that converts,
    in ``EntryMeasure`` order.
    """
    own = _BASE_UNIT_ENTRY[base_unit]
    options = [MeasureOption(own, Decimal(1))]
    for measure in EntryMeasure:
        if measure is own:
            continue
        per_one = _entry_base_per(measure, base_unit, factors)
        if not isinstance(per_one, ConversionFailure):
            options.append(MeasureOption(measure, per_one))
    return options


def _measured_line(
    quantity: Decimal, base_per_measure: Decimal, base_unit: MeasurementUnit
) -> ConversionResult:
    """Convert ``quantity`` of a measure worth ``base_per_measure`` to a line.

    Returns the rounded base-unit quantity, or why a line cannot hold it.
    """
    return _fit_line(_scale_to_base(quantity, base_per_measure, base_unit))


def _scale_to_base(
    quantity: Decimal, base_per_one: Decimal, base_unit: MeasurementUnit
) -> Decimal:
    """Return ``quantity * base_per_one`` rounded to ``base_unit``'s precision.

    Raises:
        decimal.Inexact: the product does not fit the exact context.
    """
    # Multiplied exactly so the only rounding is the final one: a client that
    # multiplies the same factor exactly then previews what is stored, ties too.
    return _round_base_quantity(
        _EXACT_PRODUCT.multiply(quantity, base_per_one), base_unit
    )


def _fit_line(value: Decimal) -> ConversionResult:
    """Return ``value`` as converted when a line can hold it, or why it cannot."""
    if value <= 0:
        return Unconverted(ConversionFailure.ROUNDS_TO_ZERO)
    if value > MAX_LINE_QUANTITY:
        return Unconverted(ConversionFailure.EXCEEDS_MAX_QUANTITY)
    return Converted(value)


def _base_per(
    source: _Measure,
    grams_per_source: Decimal | ConversionFailure,
    base_unit: MeasurementUnit,
    factors: ConversionFactors,
) -> Decimal | ConversionFailure:
    """Return how much of ``base_unit`` one ``source`` is, or why it is unknown.

    ``grams_per_source`` is only read when the two dimensions differ. The result
    is not rounded beyond the default decimal precision.
    """
    base = _BASE_UNIT_MEASURE[base_unit]
    if source.dimension is base.dimension:
        return source.size / base.size
    if isinstance(grams_per_source, ConversionFailure):
        return grams_per_source
    grams_per_base = _grams_per(base, factors)
    if isinstance(grams_per_base, ConversionFailure):
        return grams_per_base
    return grams_per_source / grams_per_base


def _entry_base_per(
    measure: EntryMeasure, base_unit: MeasurementUnit, factors: ConversionFactors
) -> Decimal | ConversionFailure:
    """Return how much of ``base_unit`` one ``measure`` is, or why it is unknown."""
    return _base_per(
        _ENTRY_MEASURE[measure], _grams_per_entry(measure, factors), base_unit, factors
    )


def _grams_per_entry(
    measure: EntryMeasure, factors: ConversionFactors
) -> Decimal | ConversionFailure:
    """Return the grams one ``measure`` of the food weighs, or why it is unknown."""
    if measure not in HOUSEHOLD_MEASURES:
        return _grams_per(_ENTRY_MEASURE[measure], factors)
    # A spoon of a solid is weighed, not derived: the UBA value for the food
    # beats capacity times density, which ignores how a powder packs.
    specific = factors.measure_grams.get(measure)
    if specific is not None:
        return specific
    # Some UBA spoons are heaped, so a spoon size derived from the density next
    # to them would disagree; a food with any UBA spoon offers only those.
    if measure in _SPOONS and not _SPOONS.isdisjoint(factors.measure_grams):
        return ConversionFailure.MISSING_MEASURE_WEIGHT
    if factors.density_g_ml is None:
        return ConversionFailure.MISSING_MEASURE_WEIGHT
    return _grams_per(_ENTRY_MEASURE[measure], factors)


def _grams_per(
    measure: _Measure, factors: ConversionFactors
) -> Decimal | ConversionFailure:
    """Return the grams one of ``measure`` of the food weighs, or why it is unknown."""
    match measure.dimension:
        case _Dimension.MASS:
            return measure.size
        case _Dimension.VOLUME:
            if factors.density_g_ml is None:
                return ConversionFailure.MISSING_DENSITY
            return measure.size * factors.density_g_ml
        case _Dimension.COUNT:
            if factors.unit_weight_g is None:
                return ConversionFailure.MISSING_UNIT_WEIGHT
            return measure.size * factors.unit_weight_g
        case _:
            # A new dimension must get its own rule here before it can convert.
            assert_never(measure.dimension)


def _round_base_quantity(quantity: Decimal, base_unit: MeasurementUnit) -> Decimal:
    """Round a quantity half-to-even to the precision ``base_unit`` is kept in."""
    # Half-to-even keeps tie roundings from drifting a stock balance upwards.
    return quantity.quantize(_BASE_UNIT_QUANTUM[base_unit], rounding=ROUND_HALF_EVEN)
