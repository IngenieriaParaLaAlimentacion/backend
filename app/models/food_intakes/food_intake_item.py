import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.domain.food_catalog import EntryMeasure

from ..base import Base


class FoodIntakeItem(Base):
    """One food line of an intake: how much of a given catalog food arrived.

    ``quantity`` is in the referenced food's ``base_unit``. ``entered_quantity``
    and ``entered_measure`` are the amount as the user typed it, both null when
    the line was sent in the base unit.
    """

    __tablename__ = "food_intake_items"
    __table_args__ = (
        Index("ix_food_intake_items_food_intake_id", "food_intake_id"),
        Index("ix_food_intake_items_food_id", "food_id"),
        CheckConstraint("quantity > 0", name="ck_food_intake_items_quantity_positive"),
        CheckConstraint(
            "(entered_quantity IS NULL) = (entered_measure IS NULL)",
            name="ck_food_intake_items_entered_both_or_neither",
        ),
        CheckConstraint(
            "entered_quantity > 0",
            name="ck_food_intake_items_entered_quantity_positive",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    food_intake_id = Column(
        UUID(as_uuid=True),
        ForeignKey("food_intakes.id", ondelete="CASCADE"),
        nullable=False,
    )
    food_id = Column(
        UUID(as_uuid=True), ForeignKey("foods.id", ondelete="RESTRICT"), nullable=False
    )
    quantity = Column(Numeric(10, 3), nullable=False)
    entered_quantity = Column(Numeric(10, 3), nullable=True)
    entered_measure = Column(
        SAEnum(
            EntryMeasure,
            name="entrymeasure",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    intake = relationship("FoodIntake", back_populates="items")
    food = relationship("Food")
