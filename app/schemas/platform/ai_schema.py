from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.ai import AiFeature, AiUsageReport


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


class AiFeatureUsageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    feature: AiFeature
    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal = Field(description="Cost in USD, as the provider reported it.")


class AiEstablishmentUsageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    establishment_id: UUID | None = Field(
        description="None for calls of establishments that were deleted."
    )
    name: str | None
    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal = Field(description="Cost in USD, as the provider reported it.")


class AiUsageResponse(BaseModel):
    """AI usage over a period, in total and broken down, costliest first."""

    date_from: date
    date_to: date
    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal = Field(description="Cost in USD, as the provider reported it.")
    by_feature: list[AiFeatureUsageResponse]
    by_establishment: list[AiEstablishmentUsageResponse]

    @classmethod
    def from_report(cls, report: AiUsageReport) -> "AiUsageResponse":
        return cls(
            date_from=report.date_from,
            date_to=report.date_to,
            calls=report.totals.calls,
            prompt_tokens=report.totals.prompt_tokens,
            completion_tokens=report.totals.completion_tokens,
            cost=report.totals.cost,
            by_feature=[
                AiFeatureUsageResponse.model_validate(u) for u in report.by_feature
            ],
            by_establishment=[
                AiEstablishmentUsageResponse.model_validate(u)
                for u in report.by_establishment
            ],
        )


class AiKeyUsageResponse(BaseModel):
    """Spending of the OpenRouter API key, in USD, as OpenRouter reports it."""

    model_config = ConfigDict(from_attributes=True)

    usage: Decimal = Field(description="Total spent with the key.")
    usage_daily: Decimal = Field(description="Spent today (UTC).")
    usage_weekly: Decimal = Field(description="Spent this week (UTC).")
    usage_monthly: Decimal = Field(description="Spent this month (UTC).")
    limit: Decimal | None = Field(description="Spending limit; null when none is set.")
    limit_remaining: Decimal | None = Field(
        description="What is left of the limit; null when none is set."
    )
    limit_reset: str | None = Field(
        description="How often the limit resets, e.g. monthly; null if it never does."
    )
