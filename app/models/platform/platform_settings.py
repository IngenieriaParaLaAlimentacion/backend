from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    SmallInteger,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import UUID

from ..base import Base

PLATFORM_SETTINGS_ID = 1


class PlatformSettings(Base):
    """Platform-wide switches that admins change at runtime.

    The table holds a single row, with id ``PLATFORM_SETTINGS_ID``.
    """

    __tablename__ = "platform_settings"
    __table_args__ = (
        CheckConstraint(
            f"id = {PLATFORM_SETTINGS_ID}", name="ck_platform_settings_singleton"
        ),
    )

    id = Column(SmallInteger, primary_key=True, default=PLATFORM_SETTINGS_ID)
    ai_enabled = Column(Boolean, nullable=False, server_default=true())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    updated_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
