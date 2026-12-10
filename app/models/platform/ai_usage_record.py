import uuid

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID

from app.domain.ai import AiFeature

from ..base import Base


class AiUsageRecord(Base):
    """One billed AI call, with the tokens and cost the provider reported."""

    __tablename__ = "ai_usage_records"
    __table_args__ = (Index("ix_ai_usage_records_created_at", "created_at"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Kept when the establishment is deleted, so the totals still add up.
    establishment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("establishments.id", ondelete="SET NULL"),
        nullable=True,
    )
    feature = Column(
        SAEnum(
            AiFeature,
            values_callable=lambda x: [e.value for e in x],
            name="aifeature",
        ),
        nullable=False,
    )
    model = Column(String, nullable=False)
    prompt_tokens = Column(Integer, nullable=False)
    completion_tokens = Column(Integer, nullable=False)
    cost = Column(Numeric(12, 6), nullable=False)
