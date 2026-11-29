from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class AiSwitchScope(StrEnum):
    """Level at which AI was turned off."""

    GLOBAL = "global"
    ESTABLISHMENT = "establishment"


@dataclass(frozen=True)
class AiDisabledEstablishment:
    """An establishment with AI turned off."""

    id: UUID
    name: str


@dataclass(frozen=True)
class AiStatus:
    """State of the AI switches across the platform."""

    enabled: bool
    disabled_establishments: list[AiDisabledEstablishment]
