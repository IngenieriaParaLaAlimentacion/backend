"""Assessments of measurements across the API."""

import asyncio
import csv
from io import StringIO
from uuid import UUID, uuid4

import pytest

from app.domain.subject_event import SubjectEventType
from app.domain.user import UserRole
from tests.integration.urls import MEASUREMENTS_URL, SUBJECTS_URL

_ESTABLISHMENTS = "/api/v1/establishments"
_ACTIVITY = "/api/v1/users/me/activity"


async def _subject(client, headers, dni=30000001, birth_date="2022-06-02"):
    response = await client.post(
        SUBJECTS_URL,
        headers=headers,
        json={
            "dni": dni,
            "name": "Test",
            "last_name": "Subject",
            "sex": "female",
            "birth_date": birth_date,
            "is_rural": False,
            "is_indigenous": False,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _measurement(client, headers, subject_id, establishment_id, **overrides):
    # A girl of 23 months, short and light for her age.
    return await client.post(
        MEASUREMENTS_URL,
        headers=headers,
        json={
            "id": str(uuid4()),
            "subject_id": subject_id,
            "establishment_id": str(establishment_id),
            "weight_kg": 8.5,
            "height_cm": 78,
            "measured_at": "2024-06-02T01:00:00Z",
            "stature_method": "recumbent",
            **overrides,
        },
    )


def _assessments(measurement):
    return {row["indicator"]: row for row in measurement["assessments"]}


def _alert_types(measurement):
    return [alert["alert_type"] for alert in measurement["alerts"]]


def _csv(response):
    assert response.status_code == 200, response.text
    reader = csv.DictReader(
        StringIO(response.content.decode("utf-8-sig")), delimiter=";"
    )
    return reader.fieldnames, list(reader)


async def test_create_replay_and_correct(client, db_establishment, make_user_with_role):
    admin, _ = await make_user_with_role(UserRole.ADMIN)
    analyst, _ = await make_user_with_role(UserRole.ANALYST)
    subject_id = await _subject(client, admin)

    created = await _measurement(client, admin, subject_id, db_establishment.id)
    assert created.status_code == 201, created.text
    initial = created.json()
    before = _assessments(initial)
    assert before["length_for_age"]["classification"] == "stunted"
    assert before["weight_for_age"]["classification_label"] == "Bajo peso"
    assert before["bmi_for_age"]["status"] == "not_applicable"
    assert _alert_types(initial) == ["low_weight_for_age", "stunted"]

    replayed = await _measurement(
        client,
        admin,
        subject_id,
        db_establishment.id,
        id=initial["id"],
        weight_kg=20,
    )
    assert replayed.status_code == 200, replayed.text
    assert replayed.json() == initial

    measurement_url = f"{MEASUREMENTS_URL}/{initial['id']}"
    denied = await client.patch(
        measurement_url, headers=analyst, json={"stature_method": None}
    )
    assert denied.status_code == 403
    invalid = await client.patch(
        measurement_url, headers=admin, json={"weight_kg": None}
    )
    assert invalid.status_code == 422

    corrected = await client.patch(
        measurement_url, headers=admin, json={"stature_method": None, "weight_kg": 11}
    )
    assert corrected.status_code == 200, corrected.text
    current = corrected.json()
    assert current["height_cm"] == initial["height_cm"]
    assert current["responsible_id"] == initial["responsible_id"]
    assert _assessments(current)["weight_for_age"]["classification"] == "normal"
    assert _alert_types(current) == ["stunted"]

    evolved = await client.get(
        f"{SUBJECTS_URL}/{subject_id}/measurements/evolution", headers=admin
    )
    assert evolved.status_code == 200, evolved.text
    assert evolved.json()["points"][0]["assessments"] == current["assessments"]
    detail = await client.get(f"{SUBJECTS_URL}/{subject_id}", headers=admin)
    assert detail.json()["latest_measurement"]["assessments"] == current["assessments"]
    listed = await client.get(SUBJECTS_URL, headers=admin)
    assert (
        listed.json()["items"][0]["latest_measurement"]["assessments"]
        == (current["assessments"])
    )
    activity = await client.get(f"{_ACTIVITY}?type=measurement", headers=admin)
    assert activity.status_code == 200, activity.text
    assert (
        activity.json()["items"][0]["measurement"]["assessments"]
        == current["assessments"]
    )


async def test_subject_adjustment_and_upload_agree_on_final_demographics(
    client, db_establishment, make_user_with_role
):
    headers, _ = await make_user_with_role(UserRole.ADMIN)
    subject_id = await _subject(client, headers)
    subject_url = f"{SUBJECTS_URL}/{subject_id}"
    original = await _measurement(client, headers, subject_id, db_establishment.id)
    assert original.status_code == 201, original.text

    changed, uploaded = await asyncio.gather(
        client.patch(
            subject_url,
            headers=headers,
            json={"birth_date": "2020-06-02", "sex": "male"},
        ),
        _measurement(
            client,
            headers,
            subject_id,
            db_establishment.id,
            measured_at="2024-05-02T12:00:00Z",
            stature_method="standing",
            weight_kg=16,
            height_cm=100,
        ),
    )
    assert changed.status_code == 200, changed.text
    assert uploaded.status_code == 201, uploaded.text
    evolution = await client.get(
        f"{subject_url}/measurements/evolution", headers=headers
    )
    assert evolution.status_code == 200, evolution.text
    points = evolution.json()["points"]
    assert len(points) == 2
    for point in points:
        assessments = _assessments(point)
        assert assessments["length_for_age"]["status"] == "not_applicable"
        assert assessments["bmi_for_age"]["status"] == "evaluated"


async def test_latest_scope_filter_distribution_and_export(
    client, db_establishment, make_user_with_role
):
    from app.db.database import AsyncSessionLocal
    from app.models.establishments.establishment import Establishment

    headers, _ = await make_user_with_role(UserRole.ADMIN)
    first = await _subject(client, headers)
    second = await _subject(client, headers, dni=30000002)
    local = await _measurement(client, headers, first, db_establishment.id)
    assert local.status_code == 201, local.text
    healthy = await _measurement(
        client, headers, second, db_establishment.id, weight_kg=11, height_cm=85
    )
    assert healthy.status_code == 201, healthy.text
    unevaluated = await _subject(client, headers, dni=30000003, birth_date="2025-06-02")
    before_birth = await _measurement(client, headers, unevaluated, db_establishment.id)
    assert before_birth.status_code == 201, before_birth.text

    async with AsyncSessionLocal() as session:
        other = Establishment(
            name="Other establishment",
            formatted_address="Other address",
            latitude=-30,
            longitude=-60,
            place_id="test-other",
            city="Other city",
            province="Other province",
        )
        session.add(other)
        await session.commit()
        other_id = other.id

    latest = await _measurement(
        client,
        headers,
        first,
        other_id,
        measured_at="2024-07-03T12:00:00Z",
        weight_kg=16,
        height_cm=100,
        stature_method="standing",
    )
    assert latest.status_code == 201, latest.text

    filters = {"indicator": "length_for_age", "classification": "stunted"}
    measurements = await client.get(MEASUREMENTS_URL, headers=headers, params=filters)
    assert measurements.status_code == 200, measurements.text
    assert [item["id"] for item in measurements.json()["items"]] == [local.json()["id"]]

    subjects = await client.get(SUBJECTS_URL, headers=headers, params=filters)
    assert subjects.status_code == 200, subjects.text
    assert subjects.json()["total"] == 0
    assert len(subjects.json()["assessment_filters"]["indicators"]) == 5

    dashboard = await client.get(
        f"{_ESTABLISHMENTS}/{db_establishment.id}/dashboard", headers=headers
    )
    assert dashboard.status_code == 200, dashboard.text
    summary = dashboard.json()["assessment_summary"]
    assert summary["total_evaluated"] == 2
    assert summary["at_risk_count"] == 1
    assert summary["at_risk_percentage"] == 50
    indicators = {entry["indicator"]: entry for entry in summary["indicators"]}
    assert indicators["length_for_age"]["evaluated_count"] == 2
    assert indicators["bmi_for_age"]["distribution"] == []
    assert [
        (entry["classification_label"], entry["count"], entry["percentage"])
        for entry in indicators["length_for_age"]["distribution"]
    ] == [("Normal", 1, 50), ("Baja talla", 1, 50)]
    # The same severity that ranks the alert colors its group.
    assert [
        entry["severity"] for entry in indicators["length_for_age"]["distribution"]
    ] == [None, "high"]
    # Two alerts on one measurement still count the subject once.
    status = dashboard.json()["alert_status"]
    assert {entry["status"]: entry["count"] for entry in status["distribution"]} == {
        "low_weight_for_age": 1,
        "normal": 2,
    }

    roster_url = f"{_ESTABLISHMENTS}/{db_establishment.id}/subjects"
    filtered_roster = await client.get(roster_url, headers=headers, params=filters)
    assert filtered_roster.status_code == 200, filtered_roster.text
    assert [item["id"] for item in filtered_roster.json()["items"]] == [first]
    roster_export = await client.get(
        f"{roster_url}/export",
        headers=headers,
        params={**filters, "assessment_fields": True},
    )
    _, roster_rows = _csv(roster_export)
    assert [row["Longitud para la edad · Clasificación"] for row in roster_rows] == [
        "Baja talla"
    ]

    baseline = await client.get(
        f"{MEASUREMENTS_URL}/export", headers=headers, params=filters
    )
    detailed = await client.get(
        f"{MEASUREMENTS_URL}/export",
        headers=headers,
        params={**filters, "assessment_fields": True},
    )
    baseline_columns, baseline_rows = _csv(baseline)
    detailed_columns, detailed_rows = _csv(detailed)
    assert detailed_columns[: len(baseline_columns)] == baseline_columns
    assert len(detailed_rows) == len(baseline_rows) == 1
    assert detailed_rows[0]["Longitud para la edad · Clasificación"] == "Baja talla"

    subject_export = await client.get(
        f"{SUBJECTS_URL}/export",
        headers=headers,
        params={"assessment_fields": True, "indicator": "bmi_for_age"},
    )
    _, subject_rows = _csv(subject_export)
    assert len(subject_rows) == 1
    assert subject_rows[0]["IMC para la edad · Clasificación"] == "Normal"


async def test_classification_of_another_indicator_is_rejected(
    client, make_user_with_role
):
    headers, _ = await make_user_with_role(UserRole.ADMIN)
    for params in (
        {"classification": "stunted"},
        {"indicator": "weight_for_age", "classification": "stunted"},
    ):
        response = await client.get(MEASUREMENTS_URL, headers=headers, params=params)
        assert response.status_code == 400
        assert response.json()["type"].endswith("/filter-not-applicable")


async def test_listing_keeps_raw_values_and_result_on_the_same_snapshot(
    client, db_establishment, make_user_with_role, monkeypatch
):
    from app.repositories.measurements.measurement_repository import (
        MeasurementRepository,
    )

    headers, _ = await make_user_with_role(UserRole.ADMIN)
    subject_id = await _subject(client, headers)
    created = await _measurement(client, headers, subject_id, db_establishment.id)
    assert created.status_code == 201, created.text
    measurement_url = f"{MEASUREMENTS_URL}/{created.json()['id']}"

    original = MeasurementRepository.get_measurement_listing
    corrections = []

    async def list_and_correct(repository, *args, **kwargs):
        rows, total = await original(repository, *args, **kwargs)
        if not corrections:
            corrections.append(
                await client.patch(
                    measurement_url, headers=headers, json={"weight_kg": 11}
                )
            )
        return rows, total

    monkeypatch.setattr(
        MeasurementRepository, "get_measurement_listing", list_and_correct
    )
    during = await client.get(MEASUREMENTS_URL, headers=headers)
    assert during.status_code == 200, during.text
    assert corrections[0].status_code == 200, corrections[0].text
    before = during.json()["items"][0]
    assert before["weight_kg"] == 8.5
    assert _assessments(before)["weight_for_age"]["classification"] == (
        "low_weight_for_age"
    )

    after = await client.get(MEASUREMENTS_URL, headers=headers)
    updated = after.json()["items"][0]
    assert updated["weight_kg"] == 11
    assert _assessments(updated)["weight_for_age"]["classification"] == "normal"


async def test_correction_rebuilds_alerts_and_records_clinical_audit(
    client, db_establishment, make_user_with_role
):
    from app.db.unit_of_work import UnitOfWork

    headers, actor = await make_user_with_role(UserRole.ADMIN)
    subject_id = await _subject(client, headers, birth_date="2000-06-10")
    created = await _measurement(
        client,
        headers,
        subject_id,
        db_establishment.id,
        # Still 228 completed months on the Argentine day, 229 on the UTC one.
        measured_at="2019-07-09T23:00:00-03:00",
        weight_kg=22,
        height_cm=100,
        stature_method="standing",
    )
    assert created.status_code == 201, created.text
    assert _alert_types(created.json()) == ["severely_stunted"]
    measurement_url = f"{MEASUREMENTS_URL}/{created.json()['id']}"
    corrected = await client.patch(
        measurement_url, headers=headers, json={"weight_kg": 31}
    )
    assert corrected.status_code == 200, corrected.text
    assert _alert_types(corrected.json()) == ["severely_stunted", "obese"]

    async with UnitOfWork() as uow:
        events, _ = await uow.subject_event_repo.get_history(UUID(subject_id))
    event = next(
        event
        for event in events
        if event.event_type == SubjectEventType.MEASUREMENT_CORRECTED
    )
    assert event.actor_id == actor
    assert event.payload["before"]["weight_kg"] == 22
    assert event.payload["after"]["weight_kg"] == 31
    assert event.payload["after"]["measurement_id"] == created.json()["id"]


async def test_field_worker_can_correct_only_own_measurement_with_access(
    client, db_establishment, make_user_with_role, make_field_worker_with_access
):
    admin, _ = await make_user_with_role(UserRole.ADMIN)
    owner, owner_id = await make_field_worker_with_access(db_establishment.id)
    other, _ = await make_field_worker_with_access(db_establishment.id)
    subject_id = await _subject(client, admin)
    created = await _measurement(client, owner, subject_id, db_establishment.id)
    assert created.status_code == 201, created.text
    url = f"{MEASUREMENTS_URL}/{created.json()['id']}"
    denied = await client.patch(url, headers=other, json={"weight_kg": 9})
    assert denied.status_code == 403
    assert denied.json()["type"].endswith("/not-resource-owner")
    corrected = await client.patch(url, headers=owner, json={"weight_kg": 9})
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["responsible_id"] == str(owner_id)


@pytest.mark.parametrize(
    ("measurement_id", "body", "status_code"),
    [
        (None, {}, 400),
        (None, {"measured_at": "2999-01-01T00:00:00"}, 422),
        (uuid4(), {"weight_kg": 9}, 404),
    ],
)
async def test_invalid_corrections_are_rejected(
    client, db_establishment, make_user_with_role, measurement_id, body, status_code
):
    headers, _ = await make_user_with_role(UserRole.ADMIN)
    subject_id = await _subject(client, headers)
    created = await _measurement(client, headers, subject_id, db_establishment.id)
    url = f"{MEASUREMENTS_URL}/{measurement_id or created.json()['id']}"

    response = await client.patch(url, headers=headers, json=body)

    assert response.status_code == status_code, response.text
