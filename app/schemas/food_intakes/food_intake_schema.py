from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.domain.food_catalog import EntryMeasure, MeasurementUnit
from app.domain.food_intake import FoodIntakeOriginType, FoodIntakeSource
from app.schemas.common import IdentifierRefSchema
from app.schemas.types import ClientGeneratedId
from app.utils.dates import validate_not_future_datetime

# -- Request --


class FoodLineRequest(BaseModel):
    food_id: UUID
    quantity: Decimal = Field(
        gt=0,
        max_digits=10,
        decimal_places=3,
        description=(
            "How much moved, in `measure` when it is sent and otherwise in the "
            "food's own base unit."
        ),
    )
    measure: EntryMeasure | None = Field(
        default=None,
        description=(
            "Measure `quantity` was entered in, one of the food's `measures`. "
            "Omit it to send `quantity` in the food's base unit. The server "
            "converts the line to the base unit and keeps what was entered."
        ),
    )


class FoodIntakeRequest(BaseModel):
    id: ClientGeneratedId
    establishment_id: UUID
    occurred_at: datetime = Field(
        description=(
            "When the food arrived. May predate the load for retroactive entries."
        )
    )
    comments: str | None = Field(default=None, max_length=500)
    source: FoodIntakeSource = FoodIntakeSource.MANUAL
    origin_type: FoodIntakeOriginType = Field(
        description="Kind of source the food came from: a supplier, donor or event."
    )
    is_recurring: StrictBool = Field(
        description="Whether this is a recurring contribution."
    )
    items: list[FoodLineRequest] = Field(min_length=1)

    _check_occurred_at = field_validator("occurred_at")(validate_not_future_datetime)


# -- Response --


class EnteredQuantityResponse(BaseModel):
    """A line's quantity as the user typed it, in the measure they chose."""

    model_config = ConfigDict(from_attributes=True)

    quantity: Decimal
    measure: EntryMeasure


class FoodLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    food: IdentifierRefSchema
    unit: MeasurementUnit
    quantity: Decimal
    entered: EnteredQuantityResponse | None = Field(
        description=(
            "What was typed when the line was sent in a `measure`, else null. "
            "`unit` and `quantity` are always the converted base-unit amount."
        )
    )


class FoodIntakeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    items: list[FoodLineResponse]
