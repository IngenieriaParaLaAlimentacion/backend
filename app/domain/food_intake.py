from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.domain.common_domains import IdentifierRefDomain
from app.domain.food_catalog import EntryMeasure, MeasurementUnit
from app.domain.measurement import EstablishmentRefDomain

# Receipt photos are stored under this prefix, one folder per establishment:
# ``food-intake-receipts/{establishment_id}/{uuid}.{ext}``.
RECEIPT_PHOTO_PREFIX = "food-intake-receipts/"


def establishment_of(photo_key: str) -> UUID | None:
    """Return the establishment a receipt photo key belongs to, or None when the
    key does not follow the receipt photo layout."""
    if not photo_key.startswith(RECEIPT_PHOTO_PREFIX):
        return None
    folder, _, name = photo_key.removeprefix(RECEIPT_PHOTO_PREFIX).partition("/")
    if not name:
        return None
    try:
        return UUID(folder)
    except ValueError:
        return None


class FoodIntakeSource(StrEnum):
    """How a food intake was loaded into the system."""

    MANUAL = "manual"
    PHOTO = "photo"


class FoodIntakeOriginType(StrEnum):
    """The organization type that supplied an intake."""

    NATIONAL_GOVERNMENT = "national_government"
    PROVINCIAL_GOVERNMENT = "provincial_government"
    MUNICIPAL_GOVERNMENT = "municipal_government"
    PRIVATE_COMPANY = "private_company"
    FOUNDATION = "foundation"
    CHURCH = "church"
    PRIVATE_DONATION = "private_donation"
    COLLECTION_EVENT = "collection_event"
    OTHER = "other"


@dataclass
class EnteredQuantityDomain:
    """A line's quantity as the user typed it, in the measure they chose."""

    quantity: Decimal
    measure: EntryMeasure


@dataclass
class FoodLineDomain:
    """One food line of a movement, with the unit resolved from the catalog.

    ``quantity`` is in ``unit``; ``entered`` is what the user typed when the
    line was sent in another measure, and None otherwise.
    """

    food: IdentifierRefDomain
    unit: MeasurementUnit
    quantity: Decimal
    entered: EnteredQuantityDomain | None = None

    @classmethod
    def from_db(cls, item) -> "FoodLineDomain":
        """Build from an item row with its ``food`` loaded."""
        return cls(
            food=IdentifierRefDomain.from_db(item.food),
            unit=item.food.base_unit,
            quantity=item.quantity,
            entered=(
                EnteredQuantityDomain(
                    quantity=item.entered_quantity, measure=item.entered_measure
                )
                # The database keeps both entered columns null or both set.
                if item.entered_measure is not None
                else None
            ),
        )


@dataclass
class FoodIntakeDomain:
    """A food intake with its lines, as returned after registering one."""

    id: UUID
    establishment_id: UUID
    responsible_id: UUID
    occurred_at: datetime
    comments: str | None
    source: FoodIntakeSource
    origin_type: FoodIntakeOriginType
    is_recurring: bool
    photo_key: str | None
    created_at: datetime
    items: list[FoodLineDomain]

    @classmethod
    def from_db(cls, intake) -> "FoodIntakeDomain":
        """Build from an intake row with ``items`` (each with its food) loaded."""
        return cls(
            id=intake.id,
            establishment_id=intake.establishment_id,
            responsible_id=intake.responsible_id,
            occurred_at=intake.occurred_at,
            comments=intake.comments,
            source=intake.source,
            origin_type=intake.origin_type,
            is_recurring=intake.is_recurring,
            photo_key=intake.photo_key,
            created_at=intake.created_at,
            items=[FoodLineDomain.from_db(item) for item in intake.items],
        )


@dataclass
class FoodMovementListItemDomain:
    """A food intake or outflow row for the activity-feed view."""

    id: UUID
    occurred_at: datetime
    comments: str | None
    source: str
    origin_type: FoodIntakeOriginType | None
    is_recurring: bool | None
    establishment: EstablishmentRefDomain
    items: list[FoodLineDomain]

    @classmethod
    def from_intake(cls, intake) -> "FoodMovementListItemDomain":
        """Build from an intake row with ``establishment`` and ``items`` (each
        with its ``food``) loaded, carrying its origin and recurrence."""
        return cls._build(
            intake, origin_type=intake.origin_type, is_recurring=intake.is_recurring
        )

    @classmethod
    def from_outflow(cls, outflow) -> "FoodMovementListItemDomain":
        """Build from an outflow row with ``establishment`` and ``items`` (each
        with its ``food``) loaded; origin and recurrence are null."""
        return cls._build(outflow, origin_type=None, is_recurring=None)

    @classmethod
    def _build(
        cls,
        movement,
        origin_type: FoodIntakeOriginType | None,
        is_recurring: bool | None,
    ) -> "FoodMovementListItemDomain":
        return cls(
            id=movement.id,
            occurred_at=movement.occurred_at,
            comments=movement.comments,
            source=movement.source,
            origin_type=origin_type,
            is_recurring=is_recurring,
            establishment=EstablishmentRefDomain.from_db(movement.establishment),
            items=[FoodLineDomain.from_db(item) for item in movement.items],
        )
