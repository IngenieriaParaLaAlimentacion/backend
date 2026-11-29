from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AiSwitchRequest(BaseModel):
    """New state of an AI switch."""

    enabled: bool = Field(description="True turns AI on, false turns it off.")


class AiDisabledEstablishmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class AiStatusResponse(BaseModel):
    """State of the AI switches across the platform."""

    model_config = ConfigDict(from_attributes=True)

    enabled: bool = Field(description="Whether AI is on for the whole platform.")
    disabled_establishments: list[AiDisabledEstablishmentResponse] = Field(
        description="Establishments with AI turned off, ordered by name."
    )


class EstablishmentAiResponse(BaseModel):
    """State of the AI switch of one establishment."""

    establishment_id: UUID
    enabled: bool
