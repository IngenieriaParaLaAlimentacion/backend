import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.domain.food_catalog import EntryMeasure, EquivalenceMatchType

from ..base import Base


class FoodMeasureWeight(Base):
    """The grams one household measure of a catalog food weighs, and its source.

    A food has at most one weight per measure. A missing row means the measure
    has no food-specific weight.
    """

    __tablename__ = "food_measure_weights"
    __table_args__ = (
        UniqueConstraint(
            "food_id", "measure", name="uq_food_measure_weights_food_id_measure"
        ),
        CheckConstraint("grams > 0", name="ck_food_measure_weights_grams_positive"),
        # Mirrors HOUSEHOLD_MEASURES; written out so it matches the migration text.
        CheckConstraint(
            "measure IN ('taza', 'vaso', 'cucharon', 'cucharada', "
            "'cuchara_postre', 'cucharadita')",
            name="ck_food_measure_weights_measure_household",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    food_id = Column(
        UUID(as_uuid=True), ForeignKey("foods.id", ondelete="CASCADE"), nullable=False
    )
    measure = Column(
        SAEnum(
            EntryMeasure,
            name="entrymeasure",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
    )
    grams = Column(Numeric(10, 4), nullable=False)
    source = Column(String, nullable=False)
    # The food's name in the source, which rarely matches the catalog's.
    source_ref = Column(String, nullable=False)
    match_type = Column(
        SAEnum(EquivalenceMatchType, values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    food = relationship("Food")
