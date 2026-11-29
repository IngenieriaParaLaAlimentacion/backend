from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from uuid import UUID


class AiSwitchScope(StrEnum):
    """Level at which AI was turned off."""

    GLOBAL = "global"
    ESTABLISHMENT = "establishment"


class AiFeature(StrEnum):
    """Platform feature that calls the AI."""

    RECEIPT = "receipt"
    RECIPE = "recipe"
    REPORT = "report"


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


@dataclass(frozen=True)
class AiUsageContext:
    """Feature and establishment an AI call is made for."""

    feature: AiFeature
    establishment_id: UUID


@dataclass(frozen=True)
class LlmUsage:
    """Tokens and cost the provider reported for one billed call."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal


@dataclass(frozen=True)
class LlmKeyUsage:
    """Spending of the provider API key, in USD, as the provider reports it.

    ``limit`` and ``limit_remaining`` are None when the key has no limit.
    """

    usage: Decimal
    usage_daily: Decimal
    usage_weekly: Decimal
    usage_monthly: Decimal
    limit: Decimal | None
    limit_remaining: Decimal | None
    limit_reset: str | None


@dataclass(frozen=True)
class AiUsageTotals:
    """AI calls, tokens and cost added up over a group of calls."""

    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost: Decimal


@dataclass(frozen=True)
class AiFeatureUsage(AiUsageTotals):
    """AI usage of one feature."""

    feature: AiFeature


@dataclass(frozen=True)
class AiEstablishmentUsage(AiUsageTotals):
    """AI usage of one establishment; id and name are None once it is deleted."""

    establishment_id: UUID | None
    name: str | None


@dataclass(frozen=True)
class AiUsageReport:
    """AI usage over a period, in total and broken down."""

    date_from: date
    date_to: date
    totals: AiUsageTotals
    by_feature: list[AiFeatureUsage]
    by_establishment: list[AiEstablishmentUsage]
