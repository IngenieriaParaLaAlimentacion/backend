import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domain.measurement import (
    ALERT_TO_STATUS,
    STATUS_TO_SEVERITY,
    AlertSeverity,
    AlertType,
    NutritionalStatus,
    status_from_alerts,
)
from app.domain.measurement_assessment import (
    AssessmentStatus,
    Indicator,
    StatureMethod,
)
from app.domain.subject import Sex
from app.reference_data.growth_reference import GrowthReference, load_growth_reference
from app.services.measurements.assessment_service import (
    AssessmentInput,
    alerts_from,
    evaluate_measurement,
)
from app.utils.dates import ARGENTINA_TZ
from scripts.export_anthropometry_reference import export_reference

_BIRTH = date(2000, 1, 15)


@pytest.fixture(scope="module")
def who():
    return load_growth_reference()


def reading(
    sex=Sex.FEMALE, months=12, *, weight_kg=20.0, height_cm=100.0, posture=None
):
    years, month = divmod(months, 12)
    measured_at = datetime(
        _BIRTH.year + years, _BIRTH.month + month, 20, 12, tzinfo=ARGENTINA_TZ
    )
    return AssessmentInput(sex, _BIRTH, measured_at, weight_kg, height_cm, posture)


def indexed(data, who):
    return {result.indicator: result for result in evaluate_measurement(data, who)}


def assess(who, indicator, sex, months, **values):
    return indexed(reading(sex, months, **values), who)[indicator]


# WHO "Computation of centiles and z-scores": three boys, one above +3 SD, one
# below -3 SD and one in between.
@pytest.mark.parametrize(
    ("months", "bmi", "z_score", "classification"),
    [
        (132, 30, 3.35, "obese"),
        (192, 14, -3.80, "severely_wasted"),
        (108, 19, 1.47, "overweight"),
    ],
)
def test_matches_the_worked_examples_published_by_who(
    who, months, bmi, z_score, classification
):
    result = assess(
        who, Indicator.BMI_FOR_AGE, Sex.MALE, months, weight_kg=bmi, height_cm=100
    )
    assert result.z_score == pytest.approx(z_score, abs=0.01)
    assert result.classification == classification


@pytest.mark.parametrize(
    ("score", "classification"),
    [
        (-3, "wasted"),
        (-2, "normal"),
        (1, "normal"),
        (2, "overweight_risk"),
        (3, "overweight"),
    ],
)
def test_a_score_on_a_line_takes_the_less_severe_category(who, score, classification):
    table = who.reference_for(Indicator.BMI_FOR_AGE, 24)
    assert [b.classification for b in table.bands if b.contains(score)] == [
        classification
    ]


@pytest.mark.parametrize(
    ("months", "bmi", "classification"),
    [
        # Boys aged 24 months: -2SD 13.8, +1SD 17.3, +2SD 18.9, +3SD 20.6.
        (24, 13.5, "wasted"),
        (24, 14.0, "normal"),
        (24, 18.0, "overweight_risk"),
        (24, 19.5, "overweight"),
        (24, 21.0, "obese"),
    ],
)
def test_bmi_categories_under_five(who, months, bmi, classification):
    result = assess(
        who, Indicator.BMI_FOR_AGE, Sex.MALE, months, weight_kg=bmi, height_cm=100
    )
    assert result.classification == classification


@pytest.mark.parametrize(
    ("sex", "months", "height_cm", "indicator", "classification"),
    [
        # Girls aged 12 months: -2SD 68.9 cm.
        (Sex.FEMALE, 12, 68.8, Indicator.LENGTH_FOR_AGE, "stunted"),
        (Sex.FEMALE, 12, 69.0, Indicator.LENGTH_FOR_AGE, "normal"),
        # Girls aged 144 months: -3SD 130.7 cm, -2SD 137.6 cm.
        (Sex.FEMALE, 144, 130.5, Indicator.HEIGHT_FOR_AGE, "severely_stunted"),
        (Sex.FEMALE, 144, 134.0, Indicator.HEIGHT_FOR_AGE, "stunted"),
        (Sex.FEMALE, 144, 138.0, Indicator.HEIGHT_FOR_AGE, "normal"),
    ],
)
def test_stature_categories(who, sex, months, height_cm, indicator, classification):
    result = assess(who, indicator, sex, months, height_cm=height_cm)
    assert result.classification == classification


@pytest.mark.parametrize(
    ("weight_kg", "classification"),
    # Boys aged 12 months: -3SD 6.9 kg, -2SD 7.7 kg.
    [
        (6.8, "severely_low_weight_for_age"),
        (7.6, "low_weight_for_age"),
        (7.8, "normal"),
        (14.0, "normal"),
    ],
)
def test_weight_for_age_categories(who, weight_kg, classification):
    result = assess(who, Indicator.WEIGHT_FOR_AGE, Sex.MALE, 12, weight_kg=weight_kg)
    assert result.classification == classification


def test_every_alerting_category_is_an_alert_type_with_the_same_severity(who):
    for reference in who.references:
        for band in reference.bands:
            if band.severity is not None:
                status = ALERT_TO_STATUS[AlertType(band.classification)]
                assert STATUS_TO_SEVERITY[status] == band.severity


@pytest.mark.parametrize(
    ("months", "applicable"),
    [
        (23, {Indicator.LENGTH_FOR_AGE, Indicator.WEIGHT_FOR_AGE}),
        (24, {Indicator.BMI_FOR_AGE, Indicator.HEIGHT_FOR_AGE}),
        (228, {Indicator.BMI_FOR_AGE, Indicator.HEIGHT_FOR_AGE}),
        (229, {Indicator.ADULT_BMI}),
    ],
)
def test_indicators_follow_the_age(who, months, applicable):
    results = indexed(reading(months=months), who)
    assert {
        indicator
        for indicator, result in results.items()
        if result.status != AssessmentStatus.NOT_APPLICABLE
    } == applicable


@pytest.mark.parametrize(
    ("indicator", "months", "posture", "equivalent_cm"),
    [
        (Indicator.LENGTH_FOR_AGE, 12, None, 75.0),
        (Indicator.LENGTH_FOR_AGE, 12, StatureMethod.STANDING, 75.7),
        (Indicator.HEIGHT_FOR_AGE, 36, None, 75.0),
        (Indicator.HEIGHT_FOR_AGE, 36, StatureMethod.RECUMBENT, 74.3),
        (Indicator.BMI_FOR_AGE, 36, StatureMethod.RECUMBENT, 74.3),
        (Indicator.BMI_FOR_AGE, 72, StatureMethod.RECUMBENT, 74.3),
    ],
)
def test_the_other_posture_is_corrected_by_07_cm(
    who, indicator, months, posture, equivalent_cm
):
    result = assess(who, indicator, Sex.FEMALE, months, height_cm=75, posture=posture)
    reference = assess(who, indicator, Sex.FEMALE, months, height_cm=equivalent_cm)
    assert result.z_score == pytest.approx(reference.z_score)


def test_age_uses_the_argentine_calendar_day(who):
    # 01:00 UTC on the second birthday is still the previous day in Argentina.
    data = AssessmentInput(
        Sex.FEMALE, date(2022, 6, 2), datetime(2024, 6, 2, 1, tzinfo=UTC), 11, 85, None
    )
    assert indexed(data, who)[Indicator.WEIGHT_FOR_AGE].status == (
        AssessmentStatus.EVALUATED
    )


def test_measurement_before_birth_cannot_be_evaluated(who):
    data = AssessmentInput(
        Sex.FEMALE, date(2025, 1, 1), datetime(2024, 1, 1, tzinfo=UTC), 11, 85, None
    )
    assert {result.status for result in evaluate_measurement(data, who)} == {
        AssessmentStatus.INSUFFICIENT_DATA
    }


@pytest.mark.parametrize(
    ("bmi", "classification", "severity"),
    [
        (15.9, "severe_underweight", AlertSeverity.CRITICAL),
        (16.0, "underweight", AlertSeverity.HIGH),
        (18.5, "normal", None),
        (25.0, "overweight", AlertSeverity.MEDIUM),
        (30.0, "obese", AlertSeverity.HIGH),
    ],
)
def test_adult_bmi_thresholds(who, bmi, classification, severity):
    result = assess(who, Indicator.ADULT_BMI, Sex.MALE, 360, weight_kg=bmi)
    assert result.classification == classification
    assert (result.alert.severity if result.alert else None) == severity


def test_each_indicator_that_alerts_produces_one_alert(who):
    results = evaluate_measurement(reading(weight_kg=5, height_cm=60), who)
    assert [alert_type for alert_type, _, _ in alerts_from(results)] == [
        AlertType.SEVERELY_STUNTED,
        AlertType.SEVERELY_LOW_WEIGHT_FOR_AGE,
    ]


@pytest.mark.parametrize(
    ("alerts", "status"),
    [
        ([], NutritionalStatus.NORMAL),
        (
            [(AlertType.OVERWEIGHT, "medium"), (AlertType.STUNTED, "high")],
            NutritionalStatus.STUNTED,
        ),
        (
            [(AlertType.STUNTED, "high"), (AlertType.WASTED, "high")],
            NutritionalStatus.WASTED,
        ),
    ],
)
def test_summary_status_is_the_most_severe_alert(alerts, status):
    rows = [
        SimpleNamespace(alert_type=kind, severity=AlertSeverity(severity))
        for kind, severity in alerts
    ]
    assert status_from_alerts(rows) == status


def _drop_a_month(table):
    del table["rows"][3]


def _leave_a_gap_between_categories(table):
    table["bands"][1]["lower"] = -2.5


def _include_a_line_in_two_categories(table):
    table["bands"][0]["include_upper"] = True


def _drop_the_lowest_category(table):
    del table["bands"][0]


def _alert_with_an_unknown_category(table):
    table["bands"][0]["classification"] = "very_short"


def _end_the_age_range_early(table):
    table["last_month"] = 22
    table["rows"] = [row for row in table["rows"] if row["age"] <= 22]


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_drop_a_month, "each sex and month"),
        (_leave_a_gap_between_categories, "unique inclusive boundary"),
        (_include_a_line_in_two_categories, "unique inclusive boundary"),
        (_drop_the_lowest_category, "unbounded tails"),
        (_alert_with_an_unknown_category, "AlertType"),
        (_end_the_age_range_early, "do not cover"),
    ],
)
def test_an_inconsistent_reference_is_rejected(who, edit, message):
    manifest = who.model_dump(mode="json", by_alias=True)
    edit(manifest["references"][0])
    with pytest.raises(ValidationError, match=message):
        GrowthReference.model_validate(manifest)


def test_export_bundles_the_reference_with_evaluated_cases(who, tmp_path):
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    export_reference(who, first, "commit")
    export_reference(who, second, "commit")
    assert first.read_bytes() == second.read_bytes()
    payload = json.loads(first.read_text())
    assert payload["reference"]["version"] == who.version
    assert payload["cases"]
