from collections import defaultdict
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from app.domain.measurement import AlertSeverity, AlertType
from app.domain.measurement_assessment import Indicator, StatureMethod
from app.domain.subject import Sex

REFERENCE_VERSION = "who-2006-2007"
LMS_TAIL_LIMIT = 3
FIRST_BMI_MONTH = 24

_REFERENCE_PATH = (
    Path(__file__).parent / "growth" / REFERENCE_VERSION / "reference.json"
)
ADULT_CLASSIFICATION_LABELS = {
    AlertType.SEVERE_UNDERWEIGHT.value: "Bajo peso severo",
    AlertType.UNDERWEIGHT.value: "Bajo peso",
    "normal": "Normal",
    AlertType.OVERWEIGHT.value: "Sobrepeso",
    AlertType.OBESE.value: "Obesidad",
}


class _ReferenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScoreBand(_ReferenceModel):
    """Classification and alert for an interval of Z-scores."""

    lower: FiniteFloat | None
    upper: FiniteFloat | None
    include_lower: bool
    include_upper: bool
    classification: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    severity: AlertSeverity | None
    label: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_band(self):
        """Require a positive width, meaningful bounds and a known alert type."""
        if self.lower is not None and self.upper is not None:
            if self.lower >= self.upper:
                raise ValueError("score band lower bound must precede upper bound")
        if (self.lower is None and self.include_lower) or (
            self.upper is None and self.include_upper
        ):
            raise ValueError("unbounded score limits cannot be inclusive")
        if self.severity is not None:
            AlertType(self.classification)
        return self

    def contains(self, score: float) -> bool:
        """Check both interval endpoints without rounding the score."""
        lower = self.lower
        upper = self.upper
        return (
            lower is None or score > lower or (self.include_lower and score == lower)
        ) and (
            upper is None or score < upper or (self.include_upper and score == upper)
        )


class ReferenceRow(_ReferenceModel):
    """LMS parameters for one sex and age in completed months."""

    sex: Sex
    age: int = Field(ge=0)
    lmbda: FiniteFloat = Field(alias="lambda")
    median: FiniteFloat = Field(gt=0)
    sigma: FiniteFloat = Field(gt=0)


class IndicatorReference(_ReferenceModel):
    """One sourced table and its categories for an age interval."""

    indicator: Indicator
    source: str = Field(min_length=1)
    first_month: int = Field(ge=0)
    last_month: int = Field(ge=0)
    formula: Literal["lms", "lms_extended"]
    stature_method: StatureMethod | None
    alternate_method_offset_cm: FiniteFloat | None
    bands: tuple[ScoreBand, ...] = Field(min_length=1)
    rows: tuple[ReferenceRow, ...] = Field(min_length=1)

    @cached_property
    def rows_by_age(self) -> dict[tuple[Sex, int], ReferenceRow]:
        """Index the rows by sex and month."""
        return {(row.sex, row.age): row for row in self.rows}

    @model_validator(mode="after")
    def verify_table(self):
        """Reject incomplete tables or ambiguous score intervals."""
        months = set(range(self.first_month, self.last_month + 1))
        expected = {(sex, month) for sex in Sex for month in months}
        if len(self.rows) != len(expected) or self.rows_by_age.keys() != expected:
            raise ValueError("reference rows must cover each sex and month once")
        if self.bands[0].lower is not None or self.bands[-1].upper is not None:
            raise ValueError("score bands must cover both unbounded tails")
        for left, right in zip(self.bands, self.bands[1:], strict=False):
            if (
                left.upper is None
                or right.lower != left.upper
                or left.include_upper == right.include_lower
            ):
                raise ValueError("score bands must meet at a unique inclusive boundary")
        return self


class GrowthReference(_ReferenceModel):
    """The tables and categories used to evaluate pediatric measurements."""

    schema_version: Literal[1]
    version: str = Field(min_length=1, max_length=128)
    pediatric_max_month: int = Field(ge=FIRST_BMI_MONTH)
    references: tuple[IndicatorReference, ...]

    @cached_property
    def references_by_indicator(self) -> dict[Indicator, list[IndicatorReference]]:
        """Group the tables by indicator, youngest first."""
        grouped = defaultdict(list)
        for reference in sorted(self.references, key=lambda item: item.first_month):
            grouped[reference.indicator].append(reference)
        return grouped

    @model_validator(mode="after")
    def verify_indicator_coverage(self):
        """Check that each indicator covers its whole age range."""
        last_infant = FIRST_BMI_MONTH - 1
        expected = {
            Indicator.LENGTH_FOR_AGE: (0, last_infant),
            Indicator.WEIGHT_FOR_AGE: (0, last_infant),
            Indicator.BMI_FOR_AGE: (FIRST_BMI_MONTH, self.pediatric_max_month),
            Indicator.HEIGHT_FOR_AGE: (FIRST_BMI_MONTH, self.pediatric_max_month),
        }
        if self.references_by_indicator.keys() != expected.keys():
            raise ValueError("reference must contain all four pediatric indicators")
        for indicator, (first, last) in expected.items():
            next_month = first
            for reference in self.references_by_indicator[indicator]:
                if reference.first_month != next_month:
                    break
                next_month = reference.last_month + 1
            if next_month != last + 1:
                raise ValueError(f"reference age ranges do not cover {indicator}")
        return self

    def reference_for(
        self, indicator: Indicator, months: int
    ) -> IndicatorReference | None:
        """Find the table applicable to the indicator and age."""
        for reference in self.references_by_indicator.get(indicator, ()):
            if reference.first_month <= months <= reference.last_month:
                return reference
        return None

    def classification_labels(self, indicator: Indicator) -> dict[str, str]:
        """Return each classification of the indicator with its Spanish label.

        A classification named differently across ages lists every name.
        """
        if indicator == Indicator.ADULT_BMI:
            return dict(ADULT_CLASSIFICATION_LABELS)
        names: dict[str, dict[str, None]] = defaultdict(dict)
        for reference in self.references_by_indicator[indicator]:
            for band in reference.bands:
                names[band.classification][band.label] = None
        return {code: " / ".join(labels) for code, labels in names.items()}


@lru_cache(maxsize=1)
def load_growth_reference() -> GrowthReference:
    """Read the packaged growth reference."""
    return GrowthReference.model_validate_json(_REFERENCE_PATH.read_bytes())
